#!/usr/bin/env python3
"""
photo_auditor.py — news-carousel-v1 Gemini Vision 기반 사진 감별사
1) OpenCV 경계선 검출로 다단 합성이미지(검은 띠/구분선) 자동 분리 (분리 불가 시 탈락)
2) Gemini Vision API로 모든 후보 사진을 1장씩 판독:
   - is_relevant: 기사 주제/주인공과 실제 관련 여부 (타인·광고·관련기사 썸네일 탈락)
   - is_collage: 다단 합성이미지 여부
   - scene_desc: 인물 이름과 장면 한국어 1줄 묘사
   - cover_score (1~10): 표지 적합도 (주인공 얼굴 선명한 단일 컷만 8점 이상)
   - duplicate_group: 시각적 동일 장면 그룹화 -> 최고 화질 1장만 유지
3) 탈락 사진은 rejected_photos/로 격리하고, 통과 사진은 photo_manifest.json에 저장
"""

import argparse
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np
from dotenv import load_dotenv
from PIL import Image

SKILL_DIR = Path(__file__).resolve().parent.parent
load_dotenv(SKILL_DIR / ".env")


def _get_gemini_client():
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "여기에_키_입력":
        raise RuntimeError(
            f"GEMINI_API_KEY가 설정되지 않았습니다. '{SKILL_DIR / '.env'}' 파일을 확인해 주세요."
        )
    from google import genai
    return genai.Client(api_key=api_key)


def _extract_json_block(text: str) -> dict:
    raw = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, flags=re.S)
    if m:
        raw = m.group(1)
    else:
        s = raw.find("{")
        e = raw.rfind("}")
        if s != -1 and e != -1 and e > s:
            raw = raw[s : e + 1]
    return json.loads(raw)


def _imread_unicode(path: Path) -> np.ndarray | None:
    try:
        arr = np.fromfile(str(path), dtype=np.uint8)
        if arr.size == 0:
            return None
        return cv2.imdecode(arr, cv2.IMREAD_COLOR)
    except Exception:
        return None


def _imwrite_unicode(path: Path, bgr: np.ndarray, quality: int = 94) -> bool:
    try:
        ok, buf = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
        if not ok:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        buf.tofile(str(path))
        return True
    except Exception:
        return False


def _trim_solid_borders(bgr: np.ndarray) -> np.ndarray:
    """단색(검정/흰색) 외곽 레터박스 테두리를 제거한다."""
    if bgr is None or bgr.size == 0:
        return bgr
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    row_std = gray.std(axis=1)
    row_mean = gray.mean(axis=1)
    col_std = gray.std(axis=0)
    col_mean = gray.mean(axis=0)

    def _is_border(m, s):
        return (s < 10.0) and (m < 32.0 or m > 240.0)

    top = 0
    while top < h // 3 and _is_border(row_mean[top], row_std[top]):
        top += 1
    bot = h - 1
    while bot > (2 * h) // 3 and _is_border(row_mean[bot], row_std[bot]):
        bot -= 1
    left = 0
    while left < w // 3 and _is_border(col_mean[left], col_std[left]):
        left += 1
    right = w - 1
    while right > (2 * w) // 3 and _is_border(col_mean[right], col_std[right]):
        right -= 1

    if bot - top >= 180 and right - left >= 180:
        return bgr[top : bot + 1, left : right + 1]
    return bgr


def _find_divider_runs(means: np.ndarray, stds: np.ndarray, total_len: int, min_band: int = 4) -> List[Tuple[int, int]]:
    """검은 띠 또는 흰색 구분선 구간(start, end)을 찾는다."""
    is_div = (stds < 11.0) & ((means < 34.0) | (means > 240.0))
    runs: List[Tuple[int, int]] = []
    start = None
    margin = max(24, int(total_len * 0.08))
    for i, flag in enumerate(is_div):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            if (i - start) >= min_band and start > margin and i < (total_len - margin):
                runs.append((start, i))
            start = None
    if start is not None and (total_len - start) >= min_band and start > margin and start < (total_len - margin):
        runs.append((start, total_len))
    return runs


def _detect_and_split_collage(img_path: Path, out_dir: Path) -> List[Path]:
    """
    OpenCV로 검은 띠/흰 선 구분선을 검출해 다단 합성이미지이면 깨끗한 단일 컷들로 분리한다.
    분리가 일어나지 않으면 빈 리스트를 반환한다.
    """
    bgr = _imread_unicode(img_path)
    if bgr is None:
        return []
    bgr = _trim_solid_borders(bgr)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape

    h_runs = _find_divider_runs(gray.mean(axis=1), gray.std(axis=1), h, min_band=4)
    v_runs = _find_divider_runs(gray.mean(axis=0), gray.std(axis=0), w, min_band=4)

    segments_y: List[Tuple[int, int]] = []
    if h_runs:
        prev = 0
        for s, e in h_runs:
            if s - prev >= 180:
                segments_y.append((prev, s))
            prev = e
        if h - prev >= 180:
            segments_y.append((prev, h))
    if len(segments_y) < 2:
        segments_y = [(0, h)]

    segments_x: List[Tuple[int, int]] = []
    if v_runs:
        prev = 0
        for s, e in v_runs:
            if s - prev >= 180:
                segments_x.append((prev, s))
            prev = e
        if w - prev >= 180:
            segments_x.append((prev, w))
    if len(segments_x) < 2:
        segments_x = [(0, w)]

    if len(segments_y) == 1 and len(segments_x) == 1:
        return []

    saved_cuts: List[Path] = []
    cut_idx = 1
    for y0, y1 in segments_y:
        for x0, x1 in segments_x:
            crop = _trim_solid_borders(bgr[y0:y1, x0:x1])
            ch, cw = crop.shape[:2]
            if cw < 300 or ch < 220:
                continue
            out_file = out_dir / f"split_{img_path.stem}_{cut_idx:02d}.jpg"
            if _imwrite_unicode(out_file, crop):
                saved_cuts.append(out_file)
                cut_idx += 1
    return saved_cuts


def _split_two_panel_center_seam(img_path: Path, out_dir: Path) -> List[Path]:
    """Gemini가 2분할 합성이미지로 판정한 가로 사진에서 중앙 경계선(0.40~0.60)을 찾아 좌/우 단일 컷으로 분리한다."""
    bgr = _imread_unicode(img_path)
    if bgr is None:
        return []
    bgr = _trim_solid_borders(bgr)
    h, w = bgr.shape[:2]
    if w < 640 or h < 220 or (w / max(1, h)) < 1.25:
        return []
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    x_start = int(w * 0.42)
    x_end = int(w * 0.58)
    # 인접 열 간 평균 절대 차이(경계선에서 급격한 불연속 발생)
    col_diff = np.abs(gray[:, x_start:x_end] - gray[:, x_start - 1 : x_end - 1]).mean(axis=0)
    seam_x = x_start + int(np.argmax(col_diff))
    if seam_x < 300 or (w - seam_x) < 300:
        return []
    left_crop = _trim_solid_borders(bgr[:, : max(1, seam_x - 2)])
    right_crop = _trim_solid_borders(bgr[:, min(w - 1, seam_x + 2) :])
    cuts: List[Path] = []
    for idx, crop in enumerate((left_crop, right_crop), 1):
        ch, cw = crop.shape[:2]
        if cw < 280 or ch < 220:
            continue
        out_file = out_dir / f"split2_{img_path.stem}_{idx:02d}.jpg"
        if _imwrite_unicode(out_file, crop):
            cuts.append(out_file)
    return cuts if len(cuts) == 2 else []


def _audit_single_image_with_gemini(
    client,
    img_path: Path,
    topic: str,
    summary_facts: str,
) -> dict:
    from google.genai import types

    img_bytes = img_path.read_bytes()
    ext = img_path.suffix.lower()
    mime = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")

    prompt = f"""당신은 뉴스 카드뉴스 제작팀의 엄격한 '수석 사진 감별사'입니다.
아래 기사 주제/요약과 첨부된 이미지를 실제 눈으로 보고 JSON으로만 정확히 판정하세요.

[기사 주제]
{topic}

[기사 핵심 내용]
{summary_facts[:1200]}

[판정 기준 — 엄격 적용]
1. is_relevant (boolean):
   - 이 사진이 위 기사의 핵심 주제 및 주인공과 실제로 직접 관련된 보도사진/스틸컷인가?
   - 다른 연예인 사진, 마스크팩/화장품 셀카, 관련기사 썸네일, 배너 광고, 기사와 무관한 인물 사진이면 무조건 false.
2. is_collage (boolean):
   - 언론사가 여러 장면을 검은 띠·흰 선·경계선으로 이어 붙여 한 파일로 만든 2단/3단 합성이미지 또는 분할 캡처인가?
   - 여러 컷이 한 이미지 안에 붙어 있으면 무조건 true (단일 장면이면 false).
3. scene_desc (string):
   - 사진에 등장하는 인물 이름(알 수 없으면 외형)과 실제 행동을 한국어 1줄로 구체적 묘사.
   - 예: "아이유와 배우 허남준이 발코니에서 마주 보는 티저 장면", "빨간 안경을 쓴 이동진 평론가가 놀란 표정으로 바라보는 클로즈업"
4. cover_score (integer 1~10):
   - 8~10점: 기사 주인공의 얼굴이 크고 선명하며 구도가 깔끔한 단일 인물/핵심 컷 (자막·워터마크·검은 여백 거의 없음)
   - 4~7점: 본문용으로는 괜찮으나 인물 얼굴이 작거나 어둡거나 자막/로고가 다소 있는 컷
   - 1~3점: 합성이미지, 구석 인물, 자막 떡칠, 뒷모습, 심한 화질 저하, 무관한 사진 (표지 사용 영구 금지)
5. evidence_score (integer 1~10):
   - 8~10점: 기사의 핵심 사건·물증(예: 이마 반창고·상처, 부상 현장, 결정적 소품/화면 등 기사 내용을 직접 증명하는 결정적 증거 사진)
   - 4~7점: 기사와 관련된 일반 인물/근황/현장 사진
   - 1~3점: 무관하거나 사건 물증 가치가 거의 없는 사진
6. has_bottom_text (boolean):
   - 사진의 하단 35% 영역(우리 카드뉴스 제목·본문이 들어갈 자리)에 인스타 스토리 원문 글씨, 방송 자막, 큰 워터마크 텍스트가 박혀 있으면 무조건 true (깨끗하면 false).
7. duplicate_group (string):
   - 시각적으로 같은 영상 장면/구도를 나타내는 짧은 영문 snake_case 키 (예: "balcony_kiss", "dongjin_surprised", "iu_solo_dress", "iu_honamjun_embrace").
   - 다른 사진과 겹치지 않는 고유 장면이면 "unique_<특징>" 형태로 작성.
8. rejection_reason (string):
   - 탈락 사유가 있으면 한국어로 1줄 작성, 정상이면 "".

[출력 JSON 형식]
{{
  "is_relevant": true,
  "is_collage": false,
  "has_bottom_text": false,
  "scene_desc": "...",
  "cover_score": 8,
  "evidence_score": 9,
  "duplicate_group": "...",
  "rejection_reason": ""
}}"""

    models = ("gemini-2.5-flash", "gemini-3.1-flash-lite", "gemini-3.5-flash")
    last_err = None
    for model_name in models:
        for wait_s in (0, 2):
            if wait_s:
                time.sleep(wait_s)
            try:
                resp = client.models.generate_content(
                    model=model_name,
                    contents=[
                        types.Part.from_bytes(data=img_bytes, mime_type=mime),
                        prompt,
                    ],
                )
                parsed = _extract_json_block(resp.text or "")
                return {
                    "is_relevant": bool(parsed.get("is_relevant", False)),
                    "is_collage": bool(parsed.get("is_collage", False)),
                    "has_bottom_text": bool(parsed.get("has_bottom_text", False)),
                    "scene_desc": str(parsed.get("scene_desc") or "").strip(),
                    "cover_score": int(parsed.get("cover_score") or 1),
                    "evidence_score": int(parsed.get("evidence_score") or 5),
                    "duplicate_group": re.sub(r"[^a-z0-9_]", "_", str(parsed.get("duplicate_group") or "unique").lower()).strip("_") or "unique",
                    "rejection_reason": str(parsed.get("rejection_reason") or "").strip(),
                }
            except Exception as e:
                last_err = e
                continue
    raise RuntimeError(f"Gemini Vision 판독 실패 ({img_path.name}): {last_err}")


def _quarantine_photo(src_path: Path, rejected_dir: Path) -> str:
    rejected_dir.mkdir(parents=True, exist_ok=True)
    dst = rejected_dir / src_path.name
    if dst.exists():
        dst = rejected_dir / f"{src_path.stem}_{int(time.time() * 1000) % 10000}{src_path.suffix}"
    if src_path.exists():
        shutil.copy2(src_path, dst)
    return str(dst)


def audit_photos(raw_path: Path, out_path: Path | None = None) -> dict:
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    work_dir = raw_path.parent
    temp_dir = work_dir / "temp_press_photos"
    rejected_dir = work_dir / "rejected_photos"
    if rejected_dir.exists():
        shutil.rmtree(rejected_dir, ignore_errors=True)
    rejected_dir.mkdir(parents=True, exist_ok=True)

    press_photos = raw.get("press_photos") or []
    topic = str(raw.get("topic") or raw.get("search_keywords") or "").strip()
    facts_list = raw.get("facts") or []
    summary_facts = "\n".join(str(x) for x in facts_list[:6]) + "\n" + str(raw.get("source_excerpt") or "")[:900]

    client = _get_gemini_client()

    # 1단계: OpenCV 경계선 검출로 다단 합성이미지 자동 분리
    expanded_candidates: List[dict] = []
    rejected_records: List[dict] = []

    print(f"  [감별 1/3] 후보 사진 {len(press_photos)}장 합성 여부 검사 및 분리 중...")
    for item in press_photos:
        p = Path(str(item.get("local_photo_path") or ""))
        if not p.exists():
            continue
        split_cuts = _detect_and_split_collage(p, temp_dir)
        if split_cuts:
            q_path = _quarantine_photo(p, rejected_dir)
            rejected_records.append({
                "original_filename": p.name,
                "outlet": item.get("outlet", ""),
                "reason": f"다단 합성이미지 -> 단일 컷 {len(split_cuts)}장으로 자동 분리",
                "quarantine_path": q_path,
                "scene_desc": "",
            })
            print(f"    -> [분리] {p.name} ({item.get('outlet', '')}) => 단일 컷 {len(split_cuts)}장 추출")
            for cut_p in split_cuts:
                with Image.open(cut_p) as im:
                    cw, ch = im.size
                new_item = dict(item)
                new_item["local_photo_path"] = str(cut_p)
                new_item["original_filename"] = cut_p.name
                new_item["width"] = cw
                new_item["height"] = ch
                new_item["split_from"] = p.name
                expanded_candidates.append(new_item)
        else:
            expanded_candidates.append(dict(item))

    # 2단계: Gemini Vision API로 1장씩 판독
    print(f"  [감별 2/3] Gemini Vision으로 총 {len(expanded_candidates)}장 정밀 판독 중...")
    passed_pool: List[dict] = []
    for idx, item in enumerate(expanded_candidates, 1):
        p = Path(str(item.get("local_photo_path") or ""))
        if not p.exists():
            continue
        verdict = _audit_single_image_with_gemini(client, p, topic, summary_facts)
        item_out = dict(item)
        item_out.update(verdict)

        if not verdict["is_relevant"]:
            q_path = _quarantine_photo(p, rejected_dir)
            reason = verdict["rejection_reason"] or "기사 주제·주인공과 무관한 이미지"
            rejected_records.append({
                "original_filename": p.name,
                "outlet": item.get("outlet", ""),
                "reason": reason,
                "quarantine_path": q_path,
                "scene_desc": verdict["scene_desc"],
            })
            print(f"    -> [탈락] {p.name} | 무관함: {reason} ({verdict['scene_desc']})")
            continue

        if verdict["is_collage"]:
            # 2분할 비교 합성 사진이면 중앙 경계선 기준으로 좌/우 단일 컷으로 자동 분리 후 재판독 시도
            split2_cuts = _split_two_panel_center_seam(p, temp_dir)
            if split2_cuts:
                q_path = _quarantine_photo(p, rejected_dir)
                rejected_records.append({
                    "original_filename": p.name,
                    "outlet": item.get("outlet", ""),
                    "reason": f"2분할 합성이미지 -> 단일 컷 {len(split2_cuts)}장으로 자동 분리",
                    "quarantine_path": q_path,
                    "scene_desc": verdict["scene_desc"],
                })
                print(f"    -> [2분할 분리] {p.name} => 단일 컷 {len(split2_cuts)}장 재판독")
                for cut_p in split2_cuts:
                    sub_v = _audit_single_image_with_gemini(client, cut_p, topic, summary_facts)
                    if sub_v["is_relevant"] and not sub_v["is_collage"]:
                        with Image.open(cut_p) as im:
                            cw, ch = im.size
                        sub_item = dict(item)
                        sub_item.update(sub_v)
                        sub_item["local_photo_path"] = str(cut_p)
                        sub_item["original_filename"] = cut_p.name
                        sub_item["width"] = cw
                        sub_item["height"] = ch
                        sub_item["split_from"] = p.name
                        passed_pool.append(sub_item)
                        print(f"      -> [분리 통과] {cut_p.name} | 표지={sub_v['cover_score']} | 물증={sub_v['evidence_score']} | {sub_v['scene_desc']}")
                    else:
                        sq_path = _quarantine_photo(cut_p, rejected_dir)
                        rejected_records.append({
                            "original_filename": cut_p.name,
                            "outlet": item.get("outlet", ""),
                            "reason": sub_v["rejection_reason"] or "분리 컷 부적합",
                            "quarantine_path": sq_path,
                            "scene_desc": sub_v["scene_desc"],
                        })
                continue
            q_path = _quarantine_photo(p, rejected_dir)
            reason = verdict["rejection_reason"] or "다단 합성이미지(분리 불가)"
            rejected_records.append({
                "original_filename": p.name,
                "outlet": item.get("outlet", ""),
                "reason": reason,
                "quarantine_path": q_path,
                "scene_desc": verdict["scene_desc"],
            })
            print(f"    -> [탈락] {p.name} | 합성이미지: {verdict['scene_desc']}")
            continue

        passed_pool.append(item_out)
        bt_flag = " | 하단글씨O" if verdict["has_bottom_text"] else ""
        print(f"    -> [판독] {p.name} | 표지={verdict['cover_score']} | 물증={verdict['evidence_score']}{bt_flag} | 그룹={verdict['duplicate_group']} | {verdict['scene_desc']}")

    def _winner_sort_key(x: dict):
        # 하단 원문 글씨가 없는 깨끗한 컷 최우선 -> 해상도 -> 표지점수
        return (
            0 if x.get("has_bottom_text") else 1,
            int(x.get("width", 0)) * int(x.get("height", 0)),
            int(x.get("cover_score", 0)),
        )

    # 3단계: duplicate_group 기준 시각적 중복 제거 (최고 화질 1장만 유지)
    print("  [감별 3/3] 시각적 동일 장면 중복 제거 중...")
    group_map: Dict[str, List[dict]] = {}
    unique_items: List[dict] = []
    for it in passed_pool:
        grp = str(it.get("duplicate_group") or "unique").strip()
        if not grp or grp == "unique" or grp.startswith("unique_"):
            unique_items.append(it)
        else:
            group_map.setdefault(grp, []).append(it)

    approved_raw: List[dict] = list(unique_items)
    for grp, members in group_map.items():
        if len(members) == 1:
            approved_raw.append(members[0])
            continue
        members_sorted = sorted(members, key=_winner_sort_key, reverse=True)
        winner = members_sorted[0]
        approved_raw.append(winner)
        for loser in members_sorted[1:]:
            lp = Path(str(loser.get("local_photo_path") or ""))
            q_path = _quarantine_photo(lp, rejected_dir)
            rejected_records.append({
                "original_filename": lp.name,
                "outlet": loser.get("outlet", ""),
                "reason": f"시각적 중복 장면('{grp}', {Path(winner['local_photo_path']).name} 대비 저화질)",
                "quarantine_path": q_path,
                "scene_desc": loser.get("scene_desc", ""),
            })
            print(f"    -> [중복 탈락] {lp.name} (그룹 '{grp}' -> {Path(winner['local_photo_path']).name} 유지)")

    # 3-2단계: 분리된 컷 포함 전체 통과 풀에 대해 지각적 해시(dHash) 2차 시각 중복 제거
    def _dhash64(img_p: Path) -> int:
        try:
            with Image.open(img_p) as im:
                g = im.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
                px = list(g.get_flattened_data()) if hasattr(g, "get_flattened_data") else list(g.getdata())
            bits = 0
            for row in range(8):
                for col in range(8):
                    if px[row * 9 + col] > px[row * 9 + col + 1]:
                        bits |= 1 << (row * 8 + col)
            return bits
        except Exception:
            return 0

    approved_raw.sort(key=_winner_sort_key, reverse=True)
    dhash_kept: List[Tuple[int, dict]] = []
    final_approved_raw: List[dict] = []
    for it in approved_raw:
        lp = Path(str(it.get("local_photo_path") or ""))
        dh = _dhash64(lp)
        dup_winner = None
        if dh:
            for kh, k_it in dhash_kept:
                if (dh ^ kh).bit_count() <= 10:
                    dup_winner = k_it
                    break
        if dup_winner is not None:
            q_path = _quarantine_photo(lp, rejected_dir)
            rejected_records.append({
                "original_filename": lp.name,
                "outlet": it.get("outlet", ""),
                "reason": f"분리 후 시각 해시(dHash) 중복 ({Path(dup_winner['local_photo_path']).name} 유지)",
                "quarantine_path": q_path,
                "scene_desc": it.get("scene_desc", ""),
            })
            print(f"    -> [해시 중복 탈락] {lp.name} (유사 컷 -> {Path(dup_winner['local_photo_path']).name} 유지)")
        else:
            if dh:
                dhash_kept.append((dh, it))
            final_approved_raw.append(it)
    approved_raw = final_approved_raw

    # 3-3단계: Contact Sheet(썸네일 모음판) 기반 배치 시각 중복 제거 — 동일 원본 컷 1장 절대 제한
    if len(approved_raw) >= 2:
        from PIL import ImageDraw, ImageFont
        from google.genai import types

        print(f"  [감별 3-3] {len(approved_raw)}장 모음판(Contact Sheet) 배치 시각 중복 검수 중...")
        cell_w, cell_h = 300, 320
        cols = min(4, len(approved_raw))
        rows = (len(approved_raw) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), (24, 24, 28))
        sd = ImageDraw.Draw(sheet)
        for idx_c, it in enumerate(approved_raw):
            r_i, c_i = divmod(idx_c, cols)
            x0, y0 = c_i * cell_w, r_i * cell_h
            try:
                with Image.open(it["local_photo_path"]) as cim:
                    thumb = cim.convert("RGB")
                    thumb.thumbnail((cell_w - 16, cell_h - 42), Image.Resampling.LANCZOS)
                    tx = x0 + (cell_w - thumb.width) // 2
                    ty = y0 + 30 + ((cell_h - 40) - thumb.height) // 2
                    sheet.paste(thumb, (tx, ty))
            except Exception:
                pass
            tag = f"[{idx_c + 1:02d}] {'TEXT!' if it.get('has_bottom_text') else 'CLEAN'}"
            sd.rectangle([x0 + 6, y0 + 4, x0 + 140, y0 + 26], fill=(0, 0, 0))
            sd.text((x0 + 10, y0 + 8), tag, fill=(255, 220, 80) if it.get("has_bottom_text") else (140, 255, 160))

        sheet_path = work_dir / "contact_sheet.jpg"
        sheet.save(sheet_path, quality=90)
        sheet_bytes = sheet_path.read_bytes()
        cs_prompt = f"""당신은 수석 사진 편집장입니다.
첨부된 모음판에는 [01]부터 [{len(approved_raw):02d}]까지 총 {len(approved_raw)}장의 사진이 나열되어 있습니다.
서로 다른 언론사에서 가져왔더라도 **같은 SNS 셀카, 같은 인물 사진의 확대/축소·크롭 변형, 같은 방송 장면**이라면 반드시 하나의 중복 그룹으로 묶으세요.
(주의: 같은 인물이라도 완전히 다른 날/다른 장소/다른 포즈·표정의 사진이면 별도 사진이므로 묶지 마세요.)

JSON으로만 출력하세요:
{{
  "duplicate_groups": [
    {{"reason": "동일 이마 반창고 셀카 크롭 변형", "indices": [2, 4, 7]}}
  ]
}}
중복이 전혀 없으면 "duplicate_groups": [] 로 출력하세요."""
        try:
            cs_resp = None
            for m_name in ("gemini-2.5-flash", "gemini-3.1-flash-lite", "gemini-3.5-flash"):
                try:
                    cs_resp = client.models.generate_content(
                        model=m_name,
                        contents=[types.Part.from_bytes(data=sheet_bytes, mime_type="image/jpeg"), cs_prompt],
                    )
                    break
                except Exception:
                    continue
            if cs_resp:
                cs_parsed = _extract_json_block(cs_resp.text or "")
                drop_indices = set()
                for grp in (cs_parsed.get("duplicate_groups") or []):
                    idxs = [int(i) - 1 for i in (grp.get("indices") or []) if 1 <= int(i) <= len(approved_raw)]
                    idxs = [i for i in idxs if i not in drop_indices]
                    if len(idxs) < 2:
                        continue
                    grp_members = [(i, approved_raw[i]) for i in idxs]
                    grp_members.sort(key=lambda pair: _winner_sort_key(pair[1]), reverse=True)
                    win_i, win_it = grp_members[0]
                    for lose_i, lose_it in grp_members[1:]:
                        drop_indices.add(lose_i)
                        lp = Path(str(lose_it.get("local_photo_path") or ""))
                        q_path = _quarantine_photo(lp, rejected_dir)
                        rejected_records.append({
                            "original_filename": lp.name,
                            "outlet": lose_it.get("outlet", ""),
                            "reason": f"모음판 배치 중복('{grp.get('reason', '동일 원본 컷')}', {Path(win_it['local_photo_path']).name} 유지)",
                            "quarantine_path": q_path,
                            "scene_desc": lose_it.get("scene_desc", ""),
                        })
                        print(f"    -> [배치 중복 탈락] [{lose_i+1:02d}] {lp.name} => [{win_i+1:02d}] {Path(win_it['local_photo_path']).name} 유지")
                if drop_indices:
                    approved_raw = [it for i, it in enumerate(approved_raw) if i not in drop_indices]
        except Exception as e:
            print(f"  [안내] 모음판 배치 검수 생략: {str(e)[:80]}")

    # 3-4단계: 하단 원문 글씨 오염 사진이 남은 경우 상단 67% 클린 크롭 (불가 시 탈락)
    cleaned_raw: List[dict] = []
    for it in approved_raw:
        if not it.get("has_bottom_text"):
            cleaned_raw.append(it)
            continue
        lp = Path(str(it.get("local_photo_path") or ""))
        try:
            with Image.open(lp) as im:
                w, h = im.size
                new_h = int(h * 0.67)
                if new_h >= 340 and w >= 340:
                    clean_p = temp_dir / f"clean_{lp.stem}.jpg"
                    im.convert("RGB").crop((0, 0, w, new_h)).save(clean_p, quality=94)
                    it["local_photo_path"] = str(clean_p)
                    it["original_filename"] = clean_p.name
                    it["height"] = new_h
                    it["has_bottom_text"] = False
                    cleaned_raw.append(it)
                    print(f"    -> [클린 크롭] {lp.name} 하단 원문 글씨 제거 -> {clean_p.name}")
                else:
                    q_path = _quarantine_photo(lp, rejected_dir)
                    rejected_records.append({
                        "original_filename": lp.name,
                        "outlet": it.get("outlet", ""),
                        "reason": "하단 원문 글씨·자막 오염 (크롭 불가)",
                        "quarantine_path": q_path,
                        "scene_desc": it.get("scene_desc", ""),
                    })
                    print(f"    -> [글씨 오염 탈락] {lp.name}")
        except Exception:
            cleaned_raw.append(it)
    approved_raw = cleaned_raw

    # evidence_score / cover_score 균형 정렬 후 photo_id 부여
    approved_raw.sort(
        key=lambda x: (
            1 if int(x.get("evidence_score", 0)) >= 8 else 0,
            int(x.get("cover_score", 0)),
            int(x.get("evidence_score", 0)),
            int(x.get("width", 0)) * int(x.get("height", 0)),
        ),
        reverse=True,
    )
    approved: List[dict] = []
    for i, it in enumerate(approved_raw, 1):
        pid = f"P{i:02d}"
        it["photo_id"] = pid
        approved.append(it)

    cover_qualified = sorted(
        [x for x in approved if int(x.get("cover_score", 0)) >= 8],
        key=lambda x: (int(x.get("cover_score", 0)), int(x.get("width", 0)) * int(x.get("height", 0))),
        reverse=True,
    )
    evidence_priority = [x["photo_id"] for x in approved if int(x.get("evidence_score", 0)) >= 8]
    best_cover_id = cover_qualified[0]["photo_id"] if cover_qualified else ""

    manifest = {
        "topic": topic,
        "category": raw.get("category", ""),
        "approved_count": len(approved),
        "rejected_count": len(rejected_records),
        "cover_qualified_count": len(cover_qualified),
        "evidence_priority_ids": evidence_priority,
        "best_cover_photo_id": best_cover_id,
        "approved": approved,
        "rejected": rejected_records,
    }

    target_out = out_path or (work_dir / "photo_manifest.json")
    target_out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # raw_sources.json에도 검증된 사진 목록 반영 (하위 호환)
    raw["press_photos"] = approved
    raw["unique_photo_count"] = len(approved)
    # 단일 이슈 황금 5~6장 압축 원칙: 고유 사진 4장 이상이면 기본 추천을 6장(표지1+본문4+엔딩1)으로 밀도 있게 유지
    if len(approved) >= 4:
        raw["recommended_cards"] = min(6, len(approved) + 1)
    else:
        raw["recommended_cards"] = min(9, len(approved) + 1) if approved else 0
    raw["photo_manifest_path"] = str(target_out)
    raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"[감별 완료] 통과 {len(approved)}장 (표지 자격 8점↑: {len(cover_qualified)}장) / "
        f"탈락 {len(rejected_records)}장 -> {target_out}"
    )
    return manifest


def main():
    ap = argparse.ArgumentParser(description="Gemini Vision 기반 보도사진 감별사")
    ap.add_argument("raw_json", help="raw_sources.json 경로")
    ap.add_argument("--out", default="", help="photo_manifest.json 출력 경로")
    args = ap.parse_args()

    raw_p = Path(args.raw_json).resolve()
    out_p = Path(args.out).resolve() if args.out else None
    audit_photos(raw_p, out_p)


if __name__ == "__main__":
    main()
