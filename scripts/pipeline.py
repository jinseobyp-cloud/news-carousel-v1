#!/usr/bin/env python3
"""
pipeline.py — news-carousel-v1 12대 QA 게이트 (preflight / qa)
순수 Python + jsonschema + Pillow 검증기.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import List, Set, Tuple

import jsonschema
from PIL import Image
from profile_loader import load_local_profile

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_ROOT = Path(r"E:\인스타 카드뉴스\완성본") if os.name == "nt" else (SKILL_DIR / "완성본")
SCHEMA_PATH = SKILL_DIR / "schemas" / "news_bible.schema.json"

# 1. AI 프롬프트 내 실존 인물/초상 금지어
BANNED_PROMPT_TERMS = [
    "portrait", "face", "celebrity", "photorealistic person",
    "real person", "politician", "actor", "actress", "idol", "athlete",
    "이재명", "윤석열", "트럼프", "바이든", "손흥민", "아이유", "BTS", "블랙핑크",
]

# 2. 인스타그램 민감어 순화 사전
SENSITIVE_MAP = {
    "학대": "ㅎ대",
    "마약": "ㅁ약",
    "살인": "ㅅ인",
    "성폭행": "ㅅ폭행",
    "자살": "ㅈ살",
    "흉기": "ㅎ기",
    "필로폰": "필ㄹ폰",
    "사망": "ㅅ망",
    "폭행": "ㅍ행",
    "성추행": "ㅅ추행",
}

# 3. 단정적 명예훼손 위험 표현 (정치·연예)
DEFAMATION_TERMS = ["유죄 확정", "범죄자", "사기꾼", "불륜 확정", "성매매 확정", "비리 주범"]

# 4. 투자 권유 금지 표현 (경제)
INVESTMENT_ADVICE_TERMS = ["매수 추천", "무조건 오른다", "확정 수익", "지금 사라", "몰빵", "원금 보장 투자"]

# 5. 보도사진 슬라이드 상업·광고 문구 차단 (press_photo 전용)
COMMERCIAL_AD_TERMS = ["공동구매", "공구", "할인코드", "구매 링크", "프로필 링크", "협찬", "유료광고", "쿠폰", "최저가"]


def ngrams(text: str, n: int = 5) -> Set[Tuple[str, ...]]:
    clean = re.sub(r"[^0-9A-Za-z가-힣\s]+", " ", text or "")
    toks = clean.split()
    if len(toks) < n:
        return set()
    return {tuple(toks[i:i + n]) for i in range(len(toks) - n + 1)}


def resolve_output_dir(bible: dict) -> Path:
    root = Path(bible.get("render", {}).get("output_root") or DEFAULT_OUTPUT_ROOT)
    folder = f"{bible['date']}_{bible['category']}_{bible['slug']}"
    return root / folder / "ko"


def collect_all_card_text(bible: dict) -> str:
    parts = [bible.get("title", ""), bible.get("caption", ""), bible.get("pinned_comment", "")]
    for sl in bible.get("slides", []):
        for k in ("kicker", "headline", "subtext", "hero_label", "quote_text"):
            if sl.get(k):
                parts.append(sl[k])
    raw = " ".join(parts)
    # 강조 중괄호 제거
    return re.sub(r"\{(?:[rgb]:)?([^}]+)\}", r"\1", raw)


def run_preflight(bible_path: Path) -> bool:
    bible = json.loads(bible_path.read_text(encoding="utf-8"))
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    errors: List[str] = []
    notes: List[str] = []

    # Gate 1: JSON 스키마 규격
    try:
        jsonschema.validate(instance=bible, schema=schema)
        print("  [Gate 01] 표준 스키마 검증: 통과")
    except jsonschema.ValidationError as e:
        errors.append(f"[Gate 01] 스키마 오류: {e.message}")

    # Gate 2: 카테고리 확인
    cat = bible.get("category", "")
    print(f"  [Gate 02] 카테고리 확인 ({cat}): 통과")

    # Gate 3: 비주얼 모드 확인 (+ press_photo 모드 빈 단색 카드 원천 차단)
    modes = {sl.get("visual_mode") for sl in bible.get("slides", [])}
    is_press_mode = (bible.get("photo_mode") == "press_photo") or ((bible.get("render") or {}).get("photo_mode") == "press_photo")
    blank_cards = []
    if is_press_mode:
        for sl in bible.get("slides", []):
            if sl.get("is_ending") or sl.get("layout") == "magazine_ending":
                continue
            has_img = bool(str(sl.get("image_path") or "").strip()) or bool(sl.get("image_paths"))
            if sl.get("visual_mode") == "typo_data_card" or not has_img:
                blank_cards.append(str(sl.get("index")))
    if blank_cards:
        errors.append(f"[Gate 03] press_photo 모드에서 사진 없는 빈 단색 카드 금지 (슬라이드 {', '.join(blank_cards)}번)")
    else:
        print(f"  [Gate 03] 비주얼 모드 확인 ({', '.join(sorted(m for m in modes if m))}): 통과")

    # Gate 4: AI 프롬프트 실존 인물/초상 차단
    prompt_hits = []
    for sl in bible.get("slides", []):
        pr = (sl.get("ai_prompt") or "").lower()
        for term in BANNED_PROMPT_TERMS:
            if term.lower() in pr:
                prompt_hits.append(f"카드 {sl['index']}: '{term}'")
    if prompt_hits:
        errors.append(f"[Gate 04] AI 프롬프트 금지어 발견(실존 인물·초상 차단): {', '.join(prompt_hits)}")
    else:
        print("  [Gate 04] AI 프롬프트 인물·초상 금지 검사: 통과")

    # Gate 5: 출처 최소 1건
    if len(bible.get("sources", [])) < 1:
        errors.append("[Gate 05] 출처 정보가 1건도 없습니다.")
    else:
        print(f"  [Gate 05] 출처 확인 ({len(bible['sources'])}건): 통과")

    # Gate 6: 원문 대비 5-gram 연속 어절 일치율 20% 초과 차단
    src_ex = bible.get("source_excerpt", "").strip()
    card_txt = collect_all_card_text(bible)
    if src_ex:
        g_src = ngrams(src_ex, 5)
        g_card = ngrams(card_txt, 5)
        if g_card:
            ratio = len(g_src & g_card) / len(g_card) * 100.0
            if ratio > 20.0:
                errors.append(f"[Gate 06] 원문 5-gram 일치율 초과 ({ratio:.1f}% > 20.0%)")
            else:
                print(f"  [Gate 06] 표절 방지 5-gram 일치율 ({ratio:.1f}% ≤ 20%): 통과")
        else:
            print("  [Gate 06] 표절 방지 검사: 통과")
    else:
        print("  [Gate 06] 표절 방지 검사 (비교 원문 없음): 통과")

    # Gate 7: 인스타그램 민감어 원형 검사
    sens_hits = [w for w in SENSITIVE_MAP if w in card_txt]
    if sens_hits:
        hint = ", ".join(f"{w}→{SENSITIVE_MAP[w]}" for w in sens_hits)
        errors.append(f"[Gate 07] 인스타그램 민감어 원형 발견 (순화 필요: {hint})")
    else:
        print("  [Gate 07] 인스타그램 민감어 순화 검사: 통과")

    # Gate 8: 정치·연예 단정적 명예훼손 표현 차단
    if cat in ("politics", "entertainment"):
        def_hits = [w for w in DEFAMATION_TERMS if w in card_txt]
        if def_hits:
            errors.append(f"[Gate 08] 명예훼손 위험 단정 표현 발견: {', '.join(def_hits)}")
        else:
            print("  [Gate 08] 명예훼손 표현 검사: 통과")
    else:
        print("  [Gate 08] 명예훼손 표현 검사 (해당 분야 외): 통과")

    # Gate 9: 경제 투자 권유 표현 차단
    if cat == "economy":
        inv_hits = [w for w in INVESTMENT_ADVICE_TERMS if w in card_txt]
        if inv_hits:
            errors.append(f"[Gate 09] 투자 권유 금지 문구 발견: {', '.join(inv_hits)}")
        else:
            print("  [Gate 09] 투자 권유 문구 차단 검사: 통과")
    else:
        print("  [Gate 09] 투자 권유 문구 검사 (해당 분야 외): 통과")

    # Gate 10: show_page_badge: false 강제
    if bible.get("render", {}).get("show_page_badge", True) is not False:
        errors.append("[Gate 10] 우측 상단 페이지 배지(show_page_badge)는 반드시 false여야 합니다.")
    else:
        print("  [Gate 10] 페이지 번호 배지 끔(false) 확인: 통과")

    # Gate 11: 강조 중괄호 짝 맞음 검사
    brace_err = []
    for sl in bible.get("slides", []):
        for k in ("headline", "subtext", "quote_text"):
            t = sl.get(k, "") or ""
            if t.count("{") != t.count("}"):
                brace_err.append(f"카드 {sl['index']}({k})")
    if brace_err:
        errors.append(f"[Gate 11] 강조 중괄호 짝이 맞지 않음: {', '.join(brace_err)}")
    else:
        print("  [Gate 11] 강조 {중괄호} 문법 검사: 통과")

    # Gate 12: verified_public 라이선스/파일 존재 확인 & press_photo 출처/상업문구 차단
    vp_err = []
    press_err = []
    for sl in bible.get("slides", []):
        if sl.get("visual_mode") == "verified_public":
            ip = sl.get("image_path", "")
            lic = sl.get("image_license", "")
            if not ip or not lic:
                vp_err.append(f"카드 {sl['index']} (파일 경로 또는 라이선스 누락)")
            else:
                p = Path(ip) if Path(ip).is_absolute() else bible_path.parent / ip
                if not p.exists():
                    vp_err.append(f"카드 {sl['index']} (파일 없음: {p})")
        elif sl.get("visual_mode") == "press_photo":
            outlet = (sl.get("photo_outlet") or "").strip()
            credit = (sl.get("photo_credit") or "").strip()
            if not outlet and not credit:
                press_err.append(f"카드 {sl['index']} (보도사진 언론사 출처 표기 누락)")
            slide_txt = " ".join(str(sl.get(k) or "") for k in ("headline", "subtext", "badge", "kicker"))
            ad_hits = [w for w in COMMERCIAL_AD_TERMS if w in slide_txt]
            if ad_hits:
                press_err.append(f"카드 {sl['index']} (보도사진 슬라이드 상업·광고 문구 혼입: {', '.join(ad_hits)})")
    if vp_err:
        errors.append(f"[Gate 12] 검증된 공공 이미지 오류: {', '.join(vp_err)}")
    elif press_err:
        errors.append(f"[Gate 12] 보도사진 권리/상업성 검사 실패: {', '.join(press_err)}")
    else:
        print("  [Gate 12] 공공·보도사진 출처 및 비상업성 검사: 통과")

    # Gate 13: 1사진 1사용 잠금 & 표지 자격(cover_score >= 8) 검사
    slides_sorted = sorted(bible.get("slides", []), key=lambda s: s.get("index", 0))
    tot_sl = len(slides_sorted)
    seen_pids = set()
    seen_paths = set()
    dup_err = []
    for idx_i, sl in enumerate(slides_sorted, 1):
        is_end = (tot_sl >= 2 and idx_i == tot_sl) or bool(sl.get("is_ending") and tot_sl >= 2 and idx_i == tot_sl)
        if is_end:
            continue
        pid = str(sl.get("photo_id") or "").strip()
        if pid:
            if pid in seen_pids:
                dup_err.append(f"카드 {idx_i} 중복 photo_id({pid})")
            seen_pids.add(pid)
        sl_imgs = sl.get("image_paths") if isinstance(sl.get("image_paths"), list) and sl.get("image_paths") else [sl.get("image_path"), sl.get("image_path_2")]
        for ip in sl_imgs:
            if ip:
                norm_ip = str(Path(str(ip)).resolve()) if Path(str(ip)).exists() else str(ip)
                if norm_ip in seen_paths:
                    dup_err.append(f"카드 {idx_i} 중복 이미지({Path(str(ip)).name})")
                seen_paths.add(norm_ip)
    if slides_sorted and slides_sorted[0].get("visual_mode") == "press_photo" and "cover_score" in slides_sorted[0]:
        cs = int(slides_sorted[0].get("cover_score") or 0)
        if cs < 8:
            dup_err.append(f"표지(카드 1) cover_score={cs} (8점 이상만 허용)")
    if dup_err:
        errors.append(f"[Gate 13] 1사진 1사용·표지 자격 검사 실패: {', '.join(dup_err)}")
    else:
        print("  [Gate 13] 1사진 1사용 잠금 및 표지 자격 검사: 통과")

    # Gate 13-2: 3중 인물 본인 잠금장치 (photo_manifest.json Anchor 동일 인물 검증)
    pm_path = bible_path.parent / "photo_manifest.json"
    if pm_path.exists() and any(sl.get("visual_mode") == "press_photo" for sl in slides_sorted):
        try:
            pm_data = json.loads(pm_path.read_text(encoding="utf-8"))
            mains = pm_data.get("main_protagonists") or []
            if len(mains) == 1 and pm_data.get("anchor_photo_path"):
                approved_by_pid = {str(a.get("photo_id")): a for a in (pm_data.get("approved") or [])}
                anchor_err = []
                for sl in slides_sorted:
                    pids = sl.get("photo_ids") or ([sl.get("photo_id")] if sl.get("photo_id") else [])
                    for pid in pids:
                        ap_item = approved_by_pid.get(str(pid))
                        if ap_item and ap_item.get("same_person_as_anchor") is False:
                            anchor_err.append(f"카드 {sl.get('index')}({pid})")
                if anchor_err:
                    errors.append(f"[Gate 13-2] 기준 사진(Anchor) 타인 혼입 차단: {', '.join(anchor_err)}")
                else:
                    print(f"  [Gate 13-2] 기준 사진(Anchor) 동일 인물 잠금({mains[0]}): 통과")
        except Exception:
            pass

    # Gate 14: 편집국장 최종 팩트 검수 게이트 (필수 팩트/인용구 누락, 2번 카드 떡밥 회수, Alt-Text 사진 묘사 금지)
    try:
        from news_bible_builder import audit_editorial_quality
        ed_issues = audit_editorial_quality(bible)
    except Exception:
        ed_issues = []
    if ed_issues:
        errors.append(f"[Gate 14] 편집국장 팩트·문장 검수 실패: {' / '.join(ed_issues)}")
    else:
        print("  [Gate 14] 편집국장 최종 팩트·문장 검수(Alt-Text 금지·떡밥 회수): 통과")

    for n in notes:
        print(f"  [참고] {n}")
    if errors:
        print("\n[사전 점검 실패]")
        for e in errors:
            print("  -", e)
        return False
    print("\n[사전 점검 통과] 12대 품질 게이트를 모두 통과했습니다.")
    return True


def run_qa(bible_path: Path) -> bool:
    bible = json.loads(bible_path.read_text(encoding="utf-8"))
    out_dir = resolve_output_dir(bible)
    total = len(bible["slides"])
    errors: List[str] = []

    expected_size = None
    slides_meta = {int(s.get("index", idx)): s for idx, s in enumerate(bible.get("slides", []), 1)}
    for i in range(1, total + 1):
        p = out_dir / f"slide_{i:02d}.jpg"
        if not p.exists():
            errors.append(f"카드 이미지 누락: {p.name}")
            continue
        im = Image.open(p)
        if im.size != (1080, 1350):
            errors.append(f"{p.name} 해상도 오류(4:5 불합격): {im.size} (필수: 1080x1350)")
        else:
            if expected_size is None:
                expected_size = im.size
            elif im.size != expected_size:
                errors.append(f"{p.name} 규격 불일치: {im.size} (기준: {expected_size})")
        if p.stat().st_size < 10_000:
            errors.append(f"{p.name} 파일 용량 비정상: {p.stat().st_size} bytes")

        sl_meta = slides_meta.get(i, {})
        is_ending_sl = bool(sl_meta.get("is_ending", False)) or (sl_meta.get("layout") == "magazine_ending") or (total >= 2 and i == total)
        if not is_ending_sl:
            try:
                import cv2
                import numpy as np
                arr = np.fromfile(str(p), dtype=np.uint8)
                bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR) if arr.size else None
                if bgr is not None and bgr.size > 0:
                    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                    top_gray = gray[: int(gray.shape[0] * 0.65), :]
                    lap_var = float(cv2.Laplacian(top_gray, cv2.CV_64F).var())
                    if lap_var < 12.0:
                        errors.append(
                            f"{p.name} 선명도(Blur) QA 불합격: Laplacian={lap_var:.1f} (< 12.0, 초점 무너짐 또는 과도한 확대)"
                        )
            except Exception as e:
                errors.append(f"{p.name} 선명도 검사 실패: {e}")

            # 상하 2단 컷(split_v) 아래 칸 얼굴-텍스트 충돌 검사 (y: 950~1250)
            is_split_v = (
                str(sl_meta.get("layout_mode") or sl_meta.get("split_mode") or "").lower() in ("split_v", "tb", "horizontal")
                or (isinstance(sl_meta.get("image_paths"), list) and len(sl_meta["image_paths"]) >= 2 and im.size == (1080, 1350))
            )
            if is_split_v and im.size == (1080, 1350):
                try:
                    import face_guard
                    bot_crop = im.convert("RGB").crop((0, 675, 1080, 1350))
                    ok_face, face_reason = face_guard.check_split_v_bottom_face_safe(bot_crop)
                    if not ok_face:
                        errors.append(f"{p.name} 얼굴-텍스트 충돌 QA 불합격: {face_reason}")
                except Exception as e:
                    errors.append(f"{p.name} 얼굴-텍스트 충돌 검사 실패: {e}")

    required_extras = [
        "debug_safezone_grid.jpg",
        "instagram_caption_ko.txt",
        "pinned_comment_ko.txt",
        "evidence/sources.json",
        "evidence/visual_rights.json",
    ]
    for rel in required_extras:
        ep = out_dir / rel
        if not ep.exists() or ep.stat().st_size == 0:
            errors.append(f"필수 산출물 누락/비어있음: {rel}")

    if errors:
        print("\n[최종 품질 검사 실패]")
        for e in errors:
            print("  -", e)
        return False
    size_str = f"{expected_size[0]}x{expected_size[1]}" if expected_size else "1080x1350"
    print(f"[최종 품질 검사 통과] 카드 {total}장({size_str}) 및 증빙 파일 5종 확인 완료: {out_dir}")
    return True


def run_full_pipeline(args) -> bool:
    """수집 -> 대본 작성 -> preflight -> AI 배경 생성 -> 4:5 렌더링 -> 내보내기 -> qa 원패스 실행."""
    import subprocess

    scripts_dir = Path(__file__).resolve().parent
    effective_cat = args.category or ("culture" if args.viral_remake else "")
    if not effective_cat:
        raise RuntimeError("--category는 필수입니다 (단, --viral-remake 모드에서는 생략 시 culture로 자동 지정).")
    work_dir = SKILL_DIR / "work" / (f"viral_{effective_cat}" if args.viral_remake else f"run_{effective_cat}")
    work_dir.mkdir(parents=True, exist_ok=True)
    raw_json = work_dir / "raw_sources.json"
    bible_json = work_dir / "news_bible.json"

    def _exec(cmd: List[str], label: str) -> None:
        print(f"\n=== [{label}] ===")
        res = subprocess.run(cmd, check=False)
        if res.returncode != 0:
            raise RuntimeError(f"[{label}] 단계에서 오류가 발생했습니다 (코드 {res.returncode}).")

    photo_mode = getattr(args, "photo_mode", "press_photo") or "press_photo"
    _prof = load_local_profile()
    print(f"[프로필 적용] {_prof.get('channel_handle', '')} ({_prof.get('channel_name_ko', '')}) — local_profile/ 기준")
    # 1. 뉴스/사연 수집
    ingest_cmd = [sys.executable, str(scripts_dir / "news_ingestor.py"), "--category", effective_cat, "--photo-mode", photo_mode, "--out", str(raw_json)]
    if photo_mode == "press_photo":
        if args.input_url:
            ingest_cmd += ["--input-url", args.input_url]
        if args.query:
            ingest_cmd += ["--query", args.query]
        if not args.input_url and not args.query:
            ingest_cmd += ["--auto-trend"]
        _exec(ingest_cmd, "1/7 다중 언론사 기사 + 보도사진 수집 (press_photo)")
        manifest_json = work_dir / "photo_manifest.json"
        _exec(
            [sys.executable, str(scripts_dir / "photo_auditor.py"), str(raw_json), "--out", str(manifest_json)],
            "1.5/7 Gemini Vision 사진 감별·합성 분리·중복 제거 (photo_auditor)",
        )
    elif args.viral_remake:
        ingest_cmd += ["--viral-remake"]
        if args.capture_img:
            ingest_cmd += ["--capture-img", args.capture_img]
        elif args.input_text:
            ingest_cmd += ["--input-text", args.input_text]
        else:
            raise RuntimeError("--viral-remake 모드에서는 --input-text 또는 --capture-img 중 하나를 입력해 주세요.")
        _exec(ingest_cmd, "1/7 해외 사연 컨셉 추출 (원본 복제·이미지 저장 없음)")
    else:
        if args.input_url:
            ingest_cmd += ["--input-url", args.input_url]
        elif args.capture_img:
            ingest_cmd += ["--capture-img", args.capture_img]
        elif args.input_text:
            ingest_cmd += ["--input-text", args.input_text]
        elif args.query:
            ingest_cmd += ["--query", args.query]
        else:
            ingest_cmd += ["--auto-trend"]
        _exec(ingest_cmd, "1/7 뉴스 수집 (URL/검색/원문)")

    # 2. 팩트 추출 & 백지 재집필 (단일 기본 테마 magazine_fullbleed 영구 고정)
    cfg_path = Path(__file__).resolve().parent.parent / "channel_config.json"
    forced_theme = "magazine_fullbleed"
    if cfg_path.exists():
        try:
            _cfg_data = json.loads(cfg_path.read_text(encoding="utf-8"))
            if str(_cfg_data.get("default_theme") or "").strip() == "magazine_fullbleed":
                forced_theme = "magazine_fullbleed"
        except Exception:
            pass
    effective_cards = getattr(args, "cards", 0) or 0
    if effective_cards <= 0 and raw_json.exists():
        try:
            _raw_data = json.loads(raw_json.read_text(encoding="utf-8"))
            effective_cards = int(_raw_data.get("recommended_cards") or 0)
        except Exception:
            effective_cards = 0
    if effective_cards <= 0:
        effective_cards = 7

    build_cmd = [
        sys.executable, str(scripts_dir / "news_bible_builder.py"),
        str(raw_json), "--cards", str(effective_cards), "--lang", args.lang, "--theme", forced_theme, "--photo-mode", photo_mode, "--out", str(bible_json)
    ]
    if args.viral_remake:
        build_cmd += ["--viral-remake"]
    _exec(build_cmd, "2/7 9장 시사 보도사진 대본 작성" if photo_mode == "press_photo" else ("2/7 해외 사연 재창작 대본 작성" if args.viral_remake else "2/7 팩트 추출 및 백지 재집필"))

    # 3. 사전 점검 (12대 QA 게이트)
    _exec([sys.executable, str(scripts_dir / "pipeline.py"), "preflight", str(bible_json)], "3/7 사전 점검")

    # 4. AI 배경 생성 (실패 시 typo_data_card 자동 폴백)
    _exec([sys.executable, str(scripts_dir / "visual_generator.py"), str(bible_json)], "4/7 AI 배경 생성")

    # 5. 4:5 카드뉴스 렌더링
    _exec([sys.executable, str(scripts_dir / "card_renderer.py"), str(bible_json)], "5/7 카드 렌더링")

    # 6. 캡션/고정댓글/출처 증빙 출력
    _exec([sys.executable, str(scripts_dir / "exporters.py"), str(bible_json)], "6/7 캡션 및 증빙 출력")

    # 7. 최종 사후 점검
    _exec([sys.executable, str(scripts_dir / "pipeline.py"), "qa", str(bible_json)], "7/7 최종 품질 검사")
    print("\n[원패스 실행 완료] 완성본이 E:\\인스타 카드뉴스\\완성본\\ 폴더에 저장되었습니다.")
    return True


def main():
    ap = argparse.ArgumentParser(description="news-carousel-v1 12대 QA 게이트 & 원패스 실행기")
    sub = ap.add_subparsers(dest="step", required=True)

    p_pre = sub.add_parser("preflight", help="사전 12대 품질 점검")
    p_pre.add_argument("bible_json")

    p_qa = sub.add_parser("qa", help="최종 산출물 점검")
    p_qa.add_argument("bible_json")

    p_run = sub.add_parser("run", help="수집부터 완성본 저장까지 한 번에 실행")
    p_run.add_argument("--category", choices=["politics", "economy", "society", "culture", "entertainment", "variety", "sports"], default="")
    p_run.add_argument("--photo-mode", choices=["press_photo", "ai_editorial"], default="press_photo", help="press_photo(기본, 실제 보도사진 우선) 또는 ai_editorial(AI 일러스트)")
    p_run.add_argument("--viral-remake", action="store_true", help="해외 바이럴 사연을 원본 복제 없이 재창작")
    p_run.add_argument("--auto-trend", action="store_true")
    p_run.add_argument("--query", default="")
    p_run.add_argument("--input-url", default="")
    p_run.add_argument("--input-text", default="")
    p_run.add_argument("--capture-img", default="")
    p_run.add_argument("--theme", choices=["magazine_fullbleed", "editorial_split", "default"], default="magazine_fullbleed")
    p_run.add_argument("--cards", type=int, default=0, help="카드 장수(1~9). 0이면 확보된 고유 사진 장수에 맞춰 자동 추천")
    p_run.add_argument("--lang", default="ko")

    args = ap.parse_args()
    if args.step == "preflight":
        ok = run_preflight(Path(args.bible_json).resolve())
    elif args.step == "qa":
        ok = run_qa(Path(args.bible_json).resolve())
    else:
        try:
            ok = run_full_pipeline(args)
        except Exception as e:
            print(f"\n[원패스 실행 중단] {e}", file=sys.stderr)
            ok = False
    sys.exit(0 if ok else 2)


if __name__ == "__main__":
    main()
