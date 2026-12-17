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


def _person_matches(name_a: str, name_b: str) -> bool:
    a = re.sub(r"\s+", "", str(name_a or "")).lower()
    b = re.sub(r"\s+", "", str(name_b or "")).lower()
    if not a or not b:
        return False
    if a == b:
        return True
    if len(a) >= 2 and len(b) >= 2 and (a in b or b in a):
        return True
    return False


def _classify_people_role(
    featured_people: List[str],
    main_protagonists: List[str],
    supporting_people: List[str],
) -> Tuple[bool, bool]:
    """(has_main_protagonist, is_supporting_only) 반환."""
    has_main = any(_person_matches(fp, mp) for fp in featured_people for mp in main_protagonists)
    has_sup = any(_person_matches(fp, sp) for fp in featured_people for sp in supporting_people)
    is_supporting_only = (not has_main) and (has_sup or (bool(main_protagonists) and bool(featured_people)))
    return has_main, is_supporting_only


def _compute_upscale_metrics(w: int, h: int) -> dict:
    """1080x1350 단독 4:5, 1080x675 상하 2단, 540x1350 좌우 2분할의 확대 배율·크롭 원본폭 계산."""
    sw, sh = max(1, int(w)), max(1, int(h))
    scale_4x5 = max(1080.0 / sw, 1350.0 / sh)
    crop_w_4x5 = 1080.0 / scale_4x5
    scale_split_v = max(1080.0 / sw, 675.0 / sh)
    crop_w_split_v = 1080.0 / scale_split_v
    scale_split_h = max(540.0 / sw, 1350.0 / sh)
    can_fullbleed_4x5 = (sw >= 600) and (crop_w_4x5 >= 600.0) and (scale_4x5 <= 1.8)
    can_split_v = (sw >= 590) and (crop_w_split_v >= 590.0) and (scale_split_v <= 1.85)
    can_split_h = (sw >= 340) and (scale_split_h <= 1.85)
    return {
        "upscale_4x5": round(scale_4x5, 2),
        "crop_w_4x5": int(round(crop_w_4x5)),
        "can_fullbleed_4x5": can_fullbleed_4x5,
        "upscale_split_v": round(scale_split_v, 2),
        "can_split_v": can_split_v,
        "upscale_split_h": round(scale_split_h, 2),
        "can_split_h": can_split_h,
    }


def _measure_laplacian_sharpness(path: Path) -> float:
    bgr = _imread_unicode(path)
    if bgr is None or bgr.size == 0:
        return 0.0
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _extract_protagonists_and_supporting(client, topic: str, summary_facts: str) -> Tuple[List[str], List[str], str]:
    """기사의 진짜 주인공(main_protagonists), 게스트/조연(supporting_people), 기사 성격(article_type)을 분리 추출."""
    prompt = f"""아래 기사의 제목과 핵심 내용을 보고 JSON으로만 답하세요.
1. main_protagonists: 기사의 '진짜 주인공/공동 주연' 이름 목록 (예: 커플 기사면 ["정유미", "강타"], 예능이면 ["이서진", "김광규"])
2. supporting_people: 게스트/조연/부차 인물 이름 목록 (예: ["장한나"], 없으면 [])
3. article_type:
   - "scene_report": 방송 회차 예고·방영 리뷰·사건 현장 르포처럼 특정 회차/현장 스틸컷이 핵심인 기사
   - "person_issue": 열애설·결혼설·공식 입장·컴백·근황·인터뷰처럼 인물의 공식석상/보도 프로필 사진도 정상 활용해야 하는 인물 이슈 기사

[기사 제목]
{topic}

[기사 핵심 내용]
{summary_facts[:1200]}

JSON만 출력:
{{"main_protagonists": ["이름1"], "supporting_people": ["이름2"], "article_type": "person_issue"}}"""
    for model_name in ("gemini-3.1-flash-lite", "gemini-2.5-flash", "gemini-3.5-flash"):
        try:
            resp = client.models.generate_content(model=model_name, contents=prompt)
            parsed = _extract_json_block(resp.text or "")
            mains = [str(x).strip() for x in (parsed.get("main_protagonists") or []) if str(x).strip()]
            sups = [str(x).strip() for x in (parsed.get("supporting_people") or []) if str(x).strip()]
            atype = str(parsed.get("article_type") or "scene_report").strip()
            if atype not in ("scene_report", "person_issue"):
                atype = "scene_report"
            if mains or sups:
                return mains, sups, atype
        except Exception:
            continue
    return [], [], "scene_report"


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
    if len(segments_y) < 2 and (h / max(1, w)) >= 1.55 and w >= 600:
        # 구분선 띠 없이 16:9 패널이 위아래로 밀착 적층된 세로 합성이미지 경계선 검출
        gf = gray.astype(np.float32)
        row_diff = np.abs(gf[1:, :] - gf[:-1, :]).mean(axis=1)
        med_diff = float(np.median(row_diff))
        thresh = max(25.0, med_diff * 3.2)
        min_gap = max(240, int(w * 0.35))
        margin_y = max(220, int(h * 0.12))
        seams: List[int] = []
        # 내림차순 피크 탐지 (인접 40px 억제)
        order = np.argsort(row_diff)[::-1]
        for idx_r in order:
            y_pos = int(idx_r) + 1
            if row_diff[idx_r] < thresh:
                break
            if y_pos < margin_y or y_pos > (h - margin_y):
                continue
            if any(abs(y_pos - s) < min_gap for s in seams):
                continue
            seams.append(y_pos)
        seams.sort()
        if seams:
            cand_y = []
            prev = 0
            for sy in seams:
                if sy - prev >= min_gap:
                    cand_y.append((prev, sy))
                prev = sy
            if h - prev >= min_gap:
                cand_y.append((prev, h))
            if len(cand_y) >= 2:
                segments_y = cand_y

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
    """Gemini가 2분할 합성이미지로 판정한 사진에서 중앙 경계선(0.40~0.60)을 찾아 좌/우 또는 상/하 단일 컷으로 분리한다."""
    bgr = _imread_unicode(img_path)
    if bgr is None:
        return []
    bgr = _trim_solid_borders(bgr)
    h, w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)

    # 1) 상하 2분할 (세로형 또는 정사각 합성이미지)
    if h >= 440 and w >= 600 and (h / max(1, w)) >= 0.95:
        y_start = int(h * 0.42)
        y_end = int(h * 0.58)
        row_diff = np.abs(gray[y_start:y_end, :] - gray[y_start - 1 : y_end - 1, :]).mean(axis=1)
        seam_y = y_start + int(np.argmax(row_diff))
        if seam_y >= 220 and (h - seam_y) >= 220:
            top_crop = _trim_solid_borders(bgr[: max(1, seam_y - 2), :])
            bot_crop = _trim_solid_borders(bgr[min(h - 1, seam_y + 2) :, :])
            v_cuts: List[Path] = []
            for idx, crop in enumerate((top_crop, bot_crop), 1):
                ch, cw = crop.shape[:2]
                if cw < 600 or ch < 220:
                    continue
                out_file = out_dir / f"split2v_{img_path.stem}_{idx:02d}.jpg"
                if _imwrite_unicode(out_file, crop):
                    v_cuts.append(out_file)
            if len(v_cuts) == 2:
                return v_cuts

    # 2) 좌우 2분할 (가로형 합성이미지)
    if w < 640 or h < 220 or (w / max(1, h)) < 1.25:
        return []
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
    article_type: str = "scene_report",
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
4. cover_eligible (boolean) & cover_score (integer 1~10):
   - cover_eligible은 주인공의 눈과 표정이 정면 또는 반측면으로 선명하게 살아 있는 단일 컷일 때만 true.
   - **고개를 푹 숙여 눈이 안 보이고 정수리만 보이는 사진, 뒷모습, 초점 나간 캡처, 합성이미지, 구석 인물**은 무조건 cover_eligible: false, cover_score: 1~3으로 판정(표지·엔딩 사용 영구 금지).
   - 8~10점: 눈과 표정이 선명하고 구도가 뛰어난 단일 히어로 컷. 4~7점: 본문용 스틸컷.
4-1. is_head_down_or_crown (boolean):
   - 사진 속 주요 인물이 고개를 완전히 숙여 눈·코·입 등 얼굴 앞면이 전혀 보이지 않고 정수리/머리카락 위쪽만 보이거나, 완전한 뒷모습이거나, 초점이 심하게 무너져 얼굴 이목구비가 뭉개져 있으면 무조건 true (표지뿐만 아니라 본문·상하2단 카드에서도 전면 탈락).
   - 시선이 약간 아래를 향하더라도 눈·코·입 등 얼굴 표정이 선명하게 식별 가능하면 false.
   - **중요**: 사진에 사람이 아예 등장하지 않는 **매장 전경·제품·음식·자료 화면 등 사물/풍경 컷(`featured_people: []`)**은 정수리 사진이 아니므로 반드시 `is_head_down_or_crown: false`로 판정하세요.
5. is_archive_mismatch (boolean):
   - {"현재 기사는 열애설·결혼설·공식 입장·근황 등 '인물 이슈(person_issue)' 기사입니다. 기사의 주인공뿐만 아니라 관련 상대방(예: 커플·열애설 상대)이 선명하게 나온 깨끗한 공식석상·포토월·보도 프로필 사진 및 기사와 직접 관련된 매장·제품·브랜드 공간 사진(`featured_people: []`)도 관련 있음(`is_relevant: true`, `is_archive_mismatch: false`)으로 정상 허용하세요. 단, 기사 주인공이 아닌 다른 사람(셰프·게스트·제3자) 단독 컷이나 무관한 다인 그룹 사진은 무조건 `is_relevant: false`로 탈락시키세요." if article_type == "person_issue" else "방송 장면·사건 현장 기사인데 해당 방송/현장(의상·배경)과 무관한 **과거 행사 포토월·기자회견·인터뷰 스튜디오 등에서 다른 옷차림으로 웃거나 포즈를 취한 자료사진(예: 마이데일리 포토월)**이면 무조건 true (현장 스틸컷이면 false)."}
6. featured_people (array of strings):
   - 사진에 실제로 얼굴/모습이 등장하는 인물 이름 배열 (예: ["이서진"], ["이서진", "김광규"], ["장한나"]).
7. evidence_score (integer 1~10):
   - 8~10점: 기사의 핵심 사건·현장 상황·물증(예: 회의실 실수, 반창고, 탕비실·출근 현장 등)을 직접 보여주는 결정적 현장 사진
   - 4~7점: 기사와 관련된 일반 인물/근황 사진
   - 1~3점: 무관하거나 사건 가치가 없는 사진
8. has_bottom_text (boolean):
   - 사진의 하단 35% 영역(우리 카드뉴스 제목·본문이 들어갈 자리)에 인스타 스토리 원문 글씨, 방송 자막, 큰 워터마크 텍스트가 박혀 있으면 무조건 true (깨끗하면 false).
9. duplicate_group (string):
   - 시각적으로 같은 영상 장면/구도를 나타내는 짧은 영문 snake_case 키. 같은 의상·같은 배경의 연속 프레임도 동일 그룹으로 작성.
   - 다른 사진과 겹치지 않는 고유 장면이면 "unique_<특징>" 형태로 작성.
10. gaze_direction (string):
   - 사진 속 주요 인물의 얼굴/시선 방향을 판독해 `"left"`, `"right"`, `"front"` 중 하나로만 작성.
   - 인물이 화면 왼쪽을 향하거나 왼쪽을 바라보면 `"left"`, 화면 오른쪽을 향하거나 오른쪽을 바라보면 `"right"`, 정면/거의 정면을 바라보면 `"front"`.
11. identity_confidence (integer 1~10):
   - 사진 속 인물이 기사 속 해당 인물 본인(예: 정유미, 강타)임이 정면 또는 반측면에서 누구나 한눈에 알아볼 수 있을 만큼 확실하면 **8~10점**.
   - 다른 인물 의심, 극단적 측면, 조명 왜곡, 과도한 탈색/분장으로 본인 식별이 불명확하면 **1~7점** (즉시 탈락 대상).
   - 사진에 인물이 전혀 없는 매장 전경·제품·음식·자료 화면(`featured_people: []`)은 인물 식별 대상이 아니므로 **10점**을 부여하세요.
12. rejection_reason (string):
   - 탈락 사유가 있으면 한국어로 1줄 작성, 정상이면 "".

[출력 JSON 형식]
{{
  "is_relevant": true,
  "is_collage": false,
  "cover_eligible": true,
  "is_head_down_or_crown": false,
  "is_archive_mismatch": false,
  "featured_people": ["이서진"],
  "has_bottom_text": false,
  "scene_desc": "...",
  "cover_score": 8,
  "evidence_score": 9,
  "gaze_direction": "front",
  "identity_confidence": 9,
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
                cov_elig = bool(parsed.get("cover_eligible", True))
                head_down = bool(parsed.get("is_head_down_or_crown", False))
                cov_sc = int(parsed.get("cover_score") or 1)
                if not cov_elig or head_down:
                    cov_elig = False
                    cov_sc = min(3, cov_sc)
                gaze_raw = str(parsed.get("gaze_direction") or "front").strip().lower()
                if gaze_raw not in ("left", "right", "front"):
                    gaze_raw = "front"
                id_conf = int(parsed.get("identity_confidence") or 8)
                return {
                    "is_relevant": bool(parsed.get("is_relevant", False)),
                    "is_collage": bool(parsed.get("is_collage", False)),
                    "cover_eligible": cov_elig,
                    "is_head_down_or_crown": head_down,
                    "is_archive_mismatch": bool(parsed.get("is_archive_mismatch", False)),
                    "featured_people": [str(x).strip() for x in (parsed.get("featured_people") or []) if str(x).strip()],
                    "has_bottom_text": bool(parsed.get("has_bottom_text", False)),
                    "scene_desc": str(parsed.get("scene_desc") or "").strip(),
                    "cover_score": cov_sc,
                    "evidence_score": int(parsed.get("evidence_score") or 5),
                    "gaze_direction": gaze_raw,
                    "identity_confidence": id_conf,
                    "duplicate_group": re.sub(r"[^a-z0-9_]", "_", str(parsed.get("duplicate_group") or "unique").lower()).strip("_") or "unique",
                    "rejection_reason": str(parsed.get("rejection_reason") or "").strip(),
                }
            except Exception as e:
                last_err = e
                continue
    raise RuntimeError(f"Gemini Vision 판독 실패 ({img_path.name}): {last_err}")


def _verify_same_person_as_anchor(
    client,
    anchor_path: Path,
    candidate_path: Path,
    protagonist_name: str,
) -> Tuple[bool, int, str]:
    """단독 주인공 기사에서 후보 사진 속 인물이 기준 사진(Anchor)과 동일 인물인지 Gemini Vision으로 교차 검증합니다."""
    from google.genai import types

    def _mime(p: Path) -> str:
        ext = p.suffix.lower()
        return "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")

    a_bytes = anchor_path.read_bytes()
    c_bytes = candidate_path.read_bytes()
    prompt = f"""당신은 뉴스 사진 인물 동일성 감별사입니다.
첫 번째 이미지는 기사 주인공 '{protagonist_name}'의 기준 사진(Anchor Photo)입니다.
두 번째 이미지에 등장하는 사람이 첫 번째 이미지의 '{protagonist_name}' 본인과 동일 인물인지 얼굴 이목구비·연령대·외형을 엄격하게 비교하세요.

[판정 규칙]
- 두 번째 이미지에 다른 사람(예: 셰프, 게스트, 전혀 다른 연령/얼굴의 인물)이 단독으로 나오면 무조건 `same_person_as_anchor: false`, `anchor_confidence: 1~3`으로 판정하세요.
- 두 번째 이미지에 주인공 본인이 분명히 등장하면 `same_person_as_anchor: true`, `anchor_confidence: 8~10`으로 판정하세요.

JSON으로만 응답하세요:
{{"same_person_as_anchor": true, "anchor_confidence": 9, "reason": "이유 1줄"}}"""

    for model_name in ("gemini-2.5-flash", "gemini-3.1-flash-lite"):
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=[
                    types.Part.from_bytes(data=a_bytes, mime_type=_mime(anchor_path)),
                    types.Part.from_bytes(data=c_bytes, mime_type=_mime(candidate_path)),
                    prompt,
                ],
            )
            parsed = _extract_json_block(resp.text or "")
            same = bool(parsed.get("same_person_as_anchor", False))
            conf = int(parsed.get("anchor_confidence") or 1)
            reason = str(parsed.get("reason") or "").strip()
            return same, conf, reason
        except Exception:
            continue
    return True, 8, ""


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
    main_protagonists, supporting_people, article_type = _extract_protagonists_and_supporting(client, topic, summary_facts)
    print(f"  [인물/유형 잠금] 유형={article_type} | 진짜 주인공: {main_protagonists or ['(미지정)']} | 게스트/조연: {supporting_people or ['(없음)']}")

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
        verdict = _audit_single_image_with_gemini(client, p, topic, summary_facts, article_type=article_type)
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

        if verdict.get("is_head_down_or_crown"):
            q_path = _quarantine_photo(p, rejected_dir)
            reason = verdict["rejection_reason"] or "고개 숙임·정수리·눈 안 보임/초점 불량 (표지 및 본문 사용 금지)"
            rejected_records.append({
                "original_filename": p.name,
                "outlet": item.get("outlet", ""),
                "reason": reason,
                "quarantine_path": q_path,
                "scene_desc": verdict["scene_desc"],
            })
            print(f"    -> [정수리/고개숙임 탈락] {p.name} | {reason} ({verdict['scene_desc']})")
            continue

        if int(verdict.get("identity_confidence", 8)) < 8:
            q_path = _quarantine_photo(p, rejected_dir)
            reason = f"인물 본인 식별 불확실(identity_confidence={verdict.get('identity_confidence')}/10 < 8)"
            rejected_records.append({
                "original_filename": p.name,
                "outlet": item.get("outlet", ""),
                "reason": reason,
                "quarantine_path": q_path,
                "scene_desc": verdict["scene_desc"],
            })
            print(f"    -> [본인 식별 탈락] {p.name} | {reason} ({verdict['scene_desc']})")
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
                    sub_v = _audit_single_image_with_gemini(client, cut_p, topic, summary_facts, article_type=article_type)
                    if sub_v["is_relevant"] and not sub_v["is_collage"] and not sub_v.get("is_head_down_or_crown") and int(sub_v.get("identity_confidence", 8)) >= 8:
                        with Image.open(cut_p) as im:
                            cw, ch = im.size
                        up_m = _compute_upscale_metrics(cw, ch)
                        if not (up_m["can_split_v"] or up_m["can_split_h"]):
                            sq_path = _quarantine_photo(cut_p, rejected_dir)
                            rejected_records.append({
                                "original_filename": cut_p.name,
                                "outlet": item.get("outlet", ""),
                                "reason": f"분리 컷 저해상도 탈락 ({cw}x{ch}, 상하2단 확대배율 {up_m['upscale_split_v']}x > 1.8x)",
                                "quarantine_path": sq_path,
                                "scene_desc": sub_v["scene_desc"],
                            })
                            print(f"      -> [저해상도 탈락] {cut_p.name} ({cw}x{ch}, split_v {up_m['upscale_split_v']}x)")
                            continue
                        sub_item = dict(item)
                        sub_item.update(sub_v)
                        sub_item.update(up_m)
                        sub_item["local_photo_path"] = str(cut_p)
                        sub_item["original_filename"] = cut_p.name
                        sub_item["width"] = cw
                        sub_item["height"] = ch
                        sub_item["split_from"] = p.name
                        passed_pool.append(sub_item)
                        print(f"      -> [분리 통과] {cut_p.name} | {cw}x{ch} | 표지={sub_v['cover_score']} | 물증={sub_v['evidence_score']} | {sub_v['scene_desc']}")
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

    # 2-2단계: 단독 주인공 기사일 때 기준 사진(Anchor) 대비 타인 인물 사진 원천 차단
    if len(main_protagonists) == 1 and passed_pool:
        solo_name = main_protagonists[0]
        anchor_cands = [
            it for it in passed_pool
            if it.get("cover_eligible")
            and not it.get("is_head_down_or_crown")
            and any(_person_matches(fp, solo_name) for fp in (it.get("featured_people") or []))
        ]
        if anchor_cands:
            anchor_cands.sort(
                key=lambda x: (
                    1 if len(x.get("featured_people") or []) == 1 else 0,
                    int(x.get("cover_score", 0)),
                    int(x.get("width", 0)) * int(x.get("height", 0)),
                ),
                reverse=True,
            )
            anchor_item = anchor_cands[0]
            anchor_path = Path(str(anchor_item.get("local_photo_path") or ""))
            verified_pool: List[dict] = []
            for it in passed_pool:
                ip = Path(str(it.get("local_photo_path") or ""))
                f_people = [fp for fp in (it.get("featured_people") or []) if fp]
                if not f_people:
                    # 사람 얼굴이 없는 매장 전경·제품·음식·자료 화면은 허용
                    it["same_person_as_anchor"] = True
                    it["anchor_confidence"] = 10
                    verified_pool.append(it)
                    continue
                if ip == anchor_path:
                    it["same_person_as_anchor"] = True
                    it["anchor_confidence"] = 10
                    verified_pool.append(it)
                    continue
                # 주인공 외 타인 단독 컷은 즉시 탈락
                if not any(_person_matches(fp, solo_name) for fp in f_people):
                    q_path = _quarantine_photo(ip, rejected_dir)
                    reason = f"단독 주인공('{solo_name}') 외 타인 인물 사진 원천 차단 ({', '.join(f_people)})"
                    rejected_records.append({
                        "original_filename": ip.name,
                        "outlet": it.get("outlet", ""),
                        "reason": reason,
                        "quarantine_path": q_path,
                        "scene_desc": it.get("scene_desc", ""),
                    })
                    print(f"    -> [타인 인물 탈락] {ip.name} | {reason}")
                    continue
                same, a_conf, a_reason = _verify_same_person_as_anchor(client, anchor_path, ip, solo_name)
                it["same_person_as_anchor"] = same
                it["anchor_confidence"] = a_conf
                if (not same) or a_conf < 8:
                    q_path = _quarantine_photo(ip, rejected_dir)
                    reason = f"기준 사진(Anchor)과 동일 인물 불일치(same={same}, conf={a_conf}/10): {a_reason}"
                    rejected_records.append({
                        "original_filename": ip.name,
                        "outlet": it.get("outlet", ""),
                        "reason": reason,
                        "quarantine_path": q_path,
                        "scene_desc": it.get("scene_desc", ""),
                    })
                    print(f"    -> [Anchor 불일치 탈락] {ip.name} | {reason}")
                    continue
                verified_pool.append(it)
            passed_pool = verified_pool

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
서로 다른 언론사에서 가져왔더라도 **완전히 동일한 원본 사진(크롭·확대/축소·화질만 다른 변형)이거나, 배경·구도·인물 자세가 거의 똑같은 연속 프레임**이라면 하나의 중복 그룹으로 묶으세요.
(주의: 같은 회차 방송이라 의상과 장소가 같더라도, 행동·소품·구도·등장인물 조합이 서로 다른 장면(예: 전화 통화 vs 거울 샷 vs 책상 업무 vs 2인 대화)은 반드시 별도 사진으로 유지하고 절대 묶지 마세요.)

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

    # 3-5단계: 방송 현장 르포(scene_report)일 때만 과거 기자회견/포토월 자료사진(is_archive_mismatch) 차단 (인물 이슈는 정상 허용)
    on_scene_pool = [x for x in approved_raw if not x.get("is_archive_mismatch")]
    if article_type == "scene_report" and len(on_scene_pool) >= 2:
        for arch in [x for x in approved_raw if x.get("is_archive_mismatch")]:
            lp = Path(str(arch.get("local_photo_path") or ""))
            q_path = _quarantine_photo(lp, rejected_dir)
            rejected_records.append({
                "original_filename": lp.name,
                "outlet": arch.get("outlet", ""),
                "reason": "과거 행사·기자회견 자료사진 (현장 스틸컷 충분으로 차단)",
                "quarantine_path": q_path,
                "scene_desc": arch.get("scene_desc", ""),
            })
            print(f"    -> [자료사진 탈락] {lp.name} (현장 무관 과거 포토월/기자회견 컷)")
        approved_raw = on_scene_pool

    # 3-6단계: 해상도·확대 배율(1.8x) & 진짜 주인공 잠금 & 선명도 검사
    quality_checked: List[dict] = []
    for it in approved_raw:
        lp = Path(str(it.get("local_photo_path") or ""))
        try:
            with Image.open(lp) as im:
                iw, ih = im.size
        except Exception:
            iw, ih = int(it.get("width", 0)), int(it.get("height", 0))
        it["width"] = iw
        it["height"] = ih
        up_m = _compute_upscale_metrics(iw, ih)
        it.update(up_m)
        lap_var = round(_measure_laplacian_sharpness(lp), 1)
        it["laplacian_var"] = lap_var

        if not (up_m["can_split_v"] or up_m["can_split_h"]):
            q_path = _quarantine_photo(lp, rejected_dir)
            rejected_records.append({
                "original_filename": lp.name,
                "outlet": it.get("outlet", ""),
                "reason": f"저해상도 탈락 ({iw}x{ih}, 1.8x 이하 기준 미달)",
                "quarantine_path": q_path,
                "scene_desc": it.get("scene_desc", ""),
            })
            print(f"    -> [저해상도 탈락] {lp.name} ({iw}x{ih}, split_v {up_m['upscale_split_v']}x)")
            continue

        if lap_var < 4.0:
            q_path = _quarantine_photo(lp, rejected_dir)
            rejected_records.append({
                "original_filename": lp.name,
                "outlet": it.get("outlet", ""),
                "reason": f"초점 불량·심한 블러 탈락 (Laplacian={lap_var})",
                "quarantine_path": q_path,
                "scene_desc": it.get("scene_desc", ""),
            })
            print(f"    -> [블러 탈락] {lp.name} (Laplacian={lap_var})")
            continue

        f_people = it.get("featured_people") or []
        has_main, is_sup_only = _classify_people_role(f_people, main_protagonists, supporting_people)
        it["has_main_protagonist"] = has_main
        it["is_supporting_only"] = is_sup_only
        if is_sup_only:
            it["cover_eligible"] = False
            it["cover_score"] = min(3, int(it.get("cover_score", 3)))
            print(f"    -> [표지 금지: 조연 단독] {lp.name} ({f_people}) -> 본문 최대 1~2장 한정")
        if not up_m["can_fullbleed_4x5"]:
            # 단독 4:5 시 1.8배 초과 확대 또는 크롭폭 600px 미만이면 상하 2단(split_v) 전용으로 제한
            it["prefer_split_v"] = True
            it["cover_eligible"] = False
            it["cover_score"] = min(6, int(it.get("cover_score", 6)))
        quality_checked.append(it)
    approved_raw = quality_checked

    # evidence_score / cover_score 균형 정렬 후 photo_id 부여 (진짜 주인공 사진 우선)
    approved_raw.sort(
        key=lambda x: (
            0 if x.get("is_supporting_only") else 1,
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
        [
            x for x in approved
            if x.get("cover_eligible", True)
            and not x.get("is_supporting_only", False)
            and x.get("can_fullbleed_4x5", True)
            and int(x.get("cover_score", 0)) >= 8
        ],
        key=lambda x: (
            1 if x.get("has_main_protagonist") else 0,
            int(x.get("cover_score", 0)),
            int(x.get("width", 0)) * int(x.get("height", 0)),
        ),
        reverse=True,
    )
    evidence_priority = [x["photo_id"] for x in approved if int(x.get("evidence_score", 0)) >= 8]
    best_cover_id = cover_qualified[0]["photo_id"] if cover_qualified else ""

    manifest = {
        "topic": topic,
        "category": raw.get("category", ""),
        "article_type": article_type,
        "main_protagonists": main_protagonists,
        "supporting_people": supporting_people,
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
    # 탄력적 5~6장 완결 원칙: 고유 사진 4장 이상이면 5~6장 추천
    if len(approved) >= 5:
        raw["recommended_cards"] = min(6, len(approved) + 1)
    elif len(approved) >= 4:
        raw["recommended_cards"] = 5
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
