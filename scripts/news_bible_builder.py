#!/usr/bin/env python3
"""
news_bible_builder.py — news-carousel-v1 팩트 추출 & 백지 재집필기
1) raw_sources.json에서 객관적 사실만 fact_sheet.verified_facts로 분리
2) 6대 카테고리별 문체 규칙으로 7~8장 카드뉴스 대본을 백지에서 새로 작성
3) 민감어 초성 검열 필터 + 5-gram 일치율 20% 초과 시 자동 재작성
4) ai_editorial의 영어 프롬프트(prompt_en / ai_prompt)에 실존 인물·얼굴 금지 강제
"""

import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path
from typing import Set, Tuple

from dotenv import load_dotenv
from profile_loader import load_local_profile

SKILL_DIR = Path(__file__).resolve().parent.parent
load_dotenv(SKILL_DIR / ".env")

TONE_RULES = {
    "politics": "건조한 관찰자 시점('-했다'), 양측 입장을 균형 있게 배치. 단정적 명예훼손 표현 금지.",
    "economy": "친절한 설명체('-했습니다'), 수치 중심(typo_data_card 적극 활용). 투자 권유 문구('매수 추천', '무조건 오른다') 절대 금지.",
    "society": "차분하고 객관적인 제3자 설명체('-했습니다'), 육하원칙·수치·공식 발언 중심.",
    "culture": "차분한 서정 평서체('-있다').",
    "entertainment": "담백한 관찰자 시점('-했다'), 확인된 공식 입장만 서술.",
    "variety": "경쾌한 요약 설명체('-했습니다').",
    "sports": "역동적 기록 전달체('-했다'), 경기 스코어·기록 중심(typo_data_card 적극 활용).",
}

VIRAL_TONE_RULES = {
    "animal": "귀엽고 따뜻한 관찰자 설명체('-했습니다'). 과하지 않은 포인트 이모지(🐾, 💛 등)를 카드당 0~1개 소량만 활용하세요.",
    "heartwarming": "담담하고 진정성 있는 서술체('-했습니다'). 마지막 장은 잔잔한 여운이 남도록 마무리하세요.",
    "trivia_humor": "흥미로운 질문으로 시작하는 친근하고 유쾌한 설명체('-했습니다').",
}

VIRAL_DISCLAIMER = "해외 온라인 커뮤니티에서 화제가 된 사연을 바탕으로 새롭게 재구성한 콘텐츠입니다."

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


def get_gemini_client():
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "여기에_키_입력":
        raise RuntimeError(
            f"GEMINI_API_KEY가 설정되지 않았습니다. '{SKILL_DIR / '.env'}' 파일을 확인해 주세요."
        )
    from google import genai
    return genai.Client(api_key=api_key)


def _generate_with_retry(client, prompt: str, models=("gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.5-flash")):
    import time
    last_err = None
    for model_name in models:
        for wait_s in (0, 2):
            if wait_s:
                print(f"  [재시도] {model_name} 일시 혼잡 -> {wait_s}초 후 다시 요청합니다...", flush=True)
                time.sleep(wait_s)
            try:
                print(f"  [AI 호출] {model_name} 요청 중...", flush=True)
                return client.models.generate_content(model=model_name, contents=prompt)
            except Exception as e:
                last_err = e
                msg = str(e).upper()
                print(f"  [AI 안내] {model_name} 오류: {str(e)[:90]}", flush=True)
                if "503" in msg or "UNAVAILABLE" in msg or "429" in msg or "RESOURCE_EXHAUSTED" in msg or "TIMEOUT" in msg:
                    continue
                break
    raise last_err


def _extract_json_block(text: str) -> dict:
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S)
    raw = m.group(1) if m else text[text.find("{"):text.rfind("}") + 1]
    return json.loads(raw)


def _ngrams(text: str, n: int = 5) -> Set[Tuple[str, ...]]:
    clean = re.sub(r"[^0-9A-Za-z가-힣\s]+", " ", text or "")
    toks = clean.split()
    return {tuple(toks[i:i + n]) for i in range(len(toks) - n + 1)} if len(toks) >= n else set()


def _overlap_pct(src: str, bible: dict) -> float:
    parts = [bible.get("title", ""), bible.get("caption", "")]
    for sl in bible.get("slides", []):
        for k in ("headline", "subtext", "quote_text"):
            if sl.get(k):
                parts.append(sl[k])
    card_txt = re.sub(r"\{(?:[rgb]:)?([^}]+)\}", r"\1", " ".join(parts))
    g_src = _ngrams(src, 5)
    g_card = _ngrams(card_txt, 5)
    if not g_src or not g_card:
        return 0.0
    return len(g_src & g_card) / len(g_card) * 100.0


def _censor_recursive(obj):
    if isinstance(obj, str):
        out = obj
        for k, v in SENSITIVE_MAP.items():
            if k in out:
                out = out.replace(k, v)
        return out
    if isinstance(obj, list):
        return [_censor_recursive(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _censor_recursive(v) for k, v in obj.items()}
    return obj


def _make_slug(text: str) -> str:
    ascii_only = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    if len(ascii_only) >= 3:
        return ascii_only[:32]
    return f"news-{datetime.datetime.now().strftime('%H%M%S')}"


def _compute_image_dhash(path_str: str) -> int:
    """로컬 이미지 파일의 64비트 dHash를 계산합니다. 실패 시 -1."""
    try:
        from PIL import Image
        with Image.open(path_str) as im:
            gray = im.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
            px = list(gray.getdata())
        bits = 0
        for row in range(8):
            base = row * 9
            for col in range(8):
                if px[base + col] > px[base + col + 1]:
                    bits |= 1 << (row * 8 + col)
        return bits
    except Exception:
        return -1


def _deduplicate_photo_items(items: list, max_dist: int = 8) -> list:
    """동일 경로·동일 장면(dHash 해밍 거리 <= 8) 중복 사진을 완전히 제외합니다."""
    unique = []
    seen_paths = set()
    seen_dhashes = []
    for item in items:
        lp = str(item.get("local_photo_path") or "").strip()
        if not lp or not Path(lp).exists():
            continue
        norm_p = str(Path(lp).resolve())
        if norm_p in seen_paths:
            continue
        dh = _compute_image_dhash(lp)
        if dh >= 0 and any(bin(dh ^ prev).count("1") <= max_dist for prev in seen_dhashes):
            continue
        seen_paths.add(norm_p)
        if dh >= 0:
            seen_dhashes.append(dh)
        unique.append(item)
    return unique


def _select_press_photos_diverse(sources: list, needed: int = 7) -> list:
    """
    [1카드 1고유 사진 원칙]
    슬라이드마다 서로 다른 고유 사진만 배정하며, 이미 사용한 사진을 절대 재사용하지 않습니다.
    1차: 언론사 중복 없이 1장씩 선택
    2차: 부족하면 나머지 미사용 고유 사진으로 보충 (순환 재사용 금지)
    """
    valid = _deduplicate_photo_items(sources)
    if not valid:
        return []
    picked = []
    used_paths = set()
    used_outlets = set()
    for s in valid:
        outlet = s.get("outlet") or "언론사"
        lp = s["local_photo_path"]
        if outlet not in used_outlets and lp not in used_paths:
            picked.append(s)
            used_outlets.add(outlet)
            used_paths.add(lp)
            if len(picked) >= needed:
                return picked
    for s in valid:
        lp = s["local_photo_path"]
        if lp not in used_paths:
            picked.append(s)
            used_paths.add(lp)
            if len(picked) >= needed:
                return picked
    return picked


def _load_default_theme() -> str:
    """channel_config.json의 default_theme을 읽으며 항상 magazine_fullbleed를 기본값으로 반환합니다."""
    cfg_path = Path(__file__).resolve().parent.parent / "channel_config.json"
    if cfg_path.exists():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            val = str(data.get("default_theme") or "").strip()
            if val == "magazine_fullbleed":
                return val
        except Exception:
            pass
    return "magazine_fullbleed"


def _enforce_magazine_structure(bible: dict, cards: int, default_handle: str = "", default_brand: str = "") -> None:
    """
    모든 장수(1~9장)와 모든 모드(URL/본문/보도사진/해외사연)에 대해
    단일 기본 테마 magazine_fullbleed 및 (표지 + 본문 + 엔딩) 구조를 강제합니다.
    """
    prof = load_local_profile()
    if not default_handle:
        default_handle = prof.get("channel_handle", "@your_instagram_id")
    if not default_brand:
        default_brand = prof.get("brand_label", "your_brand_name")
    theme_name = _load_default_theme()
    render_cfg = bible.setdefault("render", {})
    render_cfg["style_preset"] = theme_name
    render_cfg["show_page_badge"] = False
    render_cfg.setdefault("bottom_scrim", True)
    render_cfg.setdefault("output_root", r"E:\인스타 카드뉴스\완성본" if os.name == "nt" else str(Path(__file__).resolve().parent.parent / "완성본"))
    render_cfg["channel_handle"] = default_handle
    render_cfg["brand_label"] = default_brand

    slides = (bible.get("slides") or [])[:max(1, min(9, cards))]
    bible["slides"] = slides
    tot = len(slides)
    for idx_0, sl in enumerate(slides):
        sl["index"] = idx_0 + 1
        if idx_0 == 0:
            sl["layout"] = "magazine_cover"
            sl["is_ending"] = False
        elif tot >= 2 and idx_0 == tot - 1:
            sl["layout"] = "magazine_ending"
            sl["is_ending"] = True
        else:
            sl["layout"] = "magazine_body"
            sl["is_ending"] = False


ALT_TEXT_FORBIDDEN_PATTERNS = [
    "옆모습",
    "응시하",
    "바라보",
    "쪼그려",
    "턱에 괴",
    "턱을 괴",
    "웃고 있",
    "고개를 숙여",
    "미소 짓",
    "정면을 보",
    "어딘가를",
    "포즈를 취하",
    "재킷을 입은",
    "드레스를 입은",
]


def _extract_mandatory_facts(client, raw: dict, fact_sheet: dict) -> dict:
    """기사 원문 전체에서 독자가 반드시 알아야 할 4대 필수 팩트(원인, 물증, 직접 인용구, 시점/수치)를 추출한다."""
    excerpt = str(raw.get("source_excerpt") or "")[:3800]
    topic = str(raw.get("topic") or fact_sheet.get("topic") or "")
    prompt = f"""당신은 시사 매거진의 데스크(편집국장)입니다.
아래 기사 원문에서 카드뉴스 본문에 **반드시 빠짐없이 들어가야 할 핵심 팩트 4가지**를 추출해 JSON으로 출력하세요.

[주제]: {topic}
[팩트 시트]: {json.dumps(fact_sheet, ensure_ascii=False)}
[기사 원문 발췌]:
{excerpt}

[추출 항목]
1. cause_and_event: 핵심 사건과 구체적 원인 (Why & What, 1문장)
2. key_detail_evidence: 결정적 디테일·물증 (어디에 무엇이 있었는지, 1문장)
3. direct_quotes: 실제 인물·소속사·관계자가 직접 입으로 말하거나 공식 입장문으로 밝힌 직접 발언 1~2개 (원문 핵심 발언을 큰따옴표 없이 순수 문장 배열로). **주의: 기자의 서술 문장(예: "이세영은 3위를 차지했다"며, "~로 집계됐다" 등)은 절대 인용구로 넣지 말고, 실제 직접 발언이 기사에 없으면 빈 배열 []을 반환하세요.**
3-1. speaker_quotes: 기사 원문에 등장하는 실제 인물·소속사·관계자의 직접 발언 `발언자 + 원문 대사` 쌍 목록 (최대 5개, 기자 서술문 제외, 발언자가 뒤바뀌지 않도록 정확히 매칭)
4. key_dates_numbers: 핵심 시점·일정·수치 (예: 날짜, 연도, 경과 기간)
5. required_keywords: 본문 카드에 반드시 포함되어야 할 핵심 키워드 3~5개 (짧은 명사/어구)

아래 JSON만 출력하세요:
```json
{{
  "cause_and_event": "...",
  "key_detail_evidence": "...",
  "direct_quotes": ["..."],
  "speaker_quotes": [{{"speaker": "이서진", "quote": "..."}}],
  "key_dates_numbers": "...",
  "required_keywords": ["...", "...", "..."]
}}
```"""
    try:
        resp = _generate_with_retry(client, prompt)
        parsed = _extract_json_block(resp.text or "")
        sq_list = []
        for sq in (parsed.get("speaker_quotes") or []):
            if isinstance(sq, dict) and str(sq.get("speaker") or "").strip() and str(sq.get("quote") or "").strip():
                sq_list.append({"speaker": str(sq["speaker"]).strip(), "quote": str(sq["quote"]).strip()})
        return {
            "cause_and_event": str(parsed.get("cause_and_event") or "").strip(),
            "key_detail_evidence": str(parsed.get("key_detail_evidence") or "").strip(),
            "direct_quotes": [str(q).strip() for q in (parsed.get("direct_quotes") or []) if str(q).strip()][:2],
            "speaker_quotes": sq_list[:5],
            "key_dates_numbers": str(parsed.get("key_dates_numbers") or "").strip(),
            "required_keywords": [str(k).strip() for k in (parsed.get("required_keywords") or []) if str(k).strip()][:5],
        }
    except Exception:
        return {
            "cause_and_event": str(fact_sheet.get("core_event") or topic),
            "key_detail_evidence": "",
            "direct_quotes": [],
            "speaker_quotes": [],
            "key_dates_numbers": "",
            "required_keywords": [],
        }


def audit_editorial_quality(bible: dict) -> list[str]:
    """편집국장 최종 팩트 검수: (1) 필수 팩트/키워드 누락, (2) 2번 카드 떡밥 회수, (3) Alt-Text 사진 묘사 금지 검사."""
    issues: list[str] = []
    slides = sorted(bible.get("slides", []), key=lambda s: s.get("index", 0))
    if len(slides) < 3:
        return issues

    body_slides = slides[1:-1]
    body_text = " ".join(
        f"{sl.get('headline', '')} {sl.get('subtext', '')}" for sl in body_slides
    )
    slide2_text = f"{body_slides[0].get('headline', '')} {body_slides[0].get('subtext', '')}"

    # 1) 금지된 사진 묘사(Alt-Text) 검사
    alt_hits = []
    for sl in slides[:-1]:
        txt = f"{sl.get('headline', '')} {sl.get('subtext', '')}"
        for pat in ALT_TEXT_FORBIDDEN_PATTERNS:
            if pat in txt:
                alt_hits.append(f"카드 {sl.get('index')}('{pat}')")
    if alt_hits:
        issues.append(f"사진 묘사(Alt-Text) 금지 표현 발견: {', '.join(alt_hits)}")

    # 2) 필수 팩트 키워드 및 직접 인용구 포함 검사
    mf = bible.get("mandatory_facts") or {}
    req_kws = [str(k).strip() for k in (mf.get("required_keywords") or []) if len(str(k).strip()) >= 2]
    if req_kws:
        missing_kws = [kw for kw in req_kws if kw not in body_text]
        # 핵심 키워드 중 절반 이상 누락 시 실패
        if len(missing_kws) > max(1, len(req_kws) // 2):
            issues.append(f"필수 팩트 키워드 본문 누락: {', '.join(missing_kws)}")

    quotes = [str(q).strip() for q in (mf.get("direct_quotes") or []) if len(str(q).strip()) >= 4]
    if quotes and ('"' not in body_text and "“" not in body_text and "‘" not in body_text):
        issues.append("당사자·관계자 직접 인용구(\"...\")가 본문 카드에 포함되지 않음")

    # 3) 2번 카드 떡밥 회수(원인/핵심 디테일 포함) 검사
    cause_tokens = [
        t for t in re.findall(r"[가-힣A-Za-z0-9]{2,}", f"{mf.get('cause_and_event', '')} {mf.get('key_detail_evidence', '')}")
        if t not in ("있는", "했다", "했습니다", "대한", "위해", "통해", "것으로", "이유", "사건", "모습")
    ]
    if cause_tokens and not any(tok in slide2_text for tok in cause_tokens[:8]):
        issues.append("2번 카드에서 표지 질문에 대한 핵심 원인/정답(Hook-Payoff)이 즉시 회수되지 않음")

    # 4) 사족 감상 카드 금지 (새로운 팩트 없이 추상적 홍보/감상 문구로만 채운 카드 차단)
    filler_phrases = (
        "긴장감을 생생하게",
        "공감을 자아낼",
        "큰 웃음을 선사",
        "재미를 선사",
        "이목이 쏠립니다",
        "기대감을 높",
        "궁금증을 자아",
    )
    for sl in body_slides:
        txt = f"{sl.get('headline', '')} {sl.get('subtext', '')}"
        has_quote = ('"' in txt or "“" in txt)
        has_digit = bool(re.search(r"\d", txt))
        if any(fp in txt for fp in filler_phrases) and not has_quote and not has_digit:
            issues.append(f"카드 {sl.get('index')}번이 구체적 팩트/대사 없이 추상적 감상·홍보 문구(사족)로 채워짐")

    # 5) 인용구 발언자 100% 팩트체크 (발언자 뒤바뀜 차단)
    sp_quotes = mf.get("speaker_quotes") or []
    all_speakers = list({str(sq.get("speaker") or "").strip() for sq in sp_quotes if str(sq.get("speaker") or "").strip()})
    for sl in body_slides:
        txt = f"{sl.get('headline', '')} {sl.get('subtext', '')}"
        found_qs = re.findall(r'["“]([^"”]{4,})["”]', txt)
        for fq in found_qs:
            fq_clean = re.sub(r"\s+", "", fq)
            for sq in sp_quotes:
                sp_name = str(sq.get("speaker") or "").strip()
                sq_text = re.sub(r"\s+", "", str(sq.get("quote") or ""))
                if not sp_name or len(sq_text) < 4:
                    continue
                if fq_clean in sq_text or sq_text in fq_clean:
                    other_speakers = [o for o in all_speakers if o != sp_name and o in txt]
                    if other_speakers and sp_name not in txt:
                        issues.append(
                            f"카드 {sl.get('index')}번 인용구 발언자 오보: \"{fq}\"의 실제 발언자는 '{sp_name}'이나 본문에 '{', '.join(other_speakers)}'만 언급됨"
                        )

    # 5-1) 가짜 인용구 금지: 기자의 서술 문장을 큰따옴표로 묶는 어색한 표현 차단
    narrative_quote_pat = re.compile(
        r'(?:차지했다|기록했다|오르며|이름을\s*올렸다|집계됐다|밝혀졌다|선정됐다|매겨졌다|나타났다|전해졌다|알려졌다|랭킹\s*\d+위)'
    )
    for sl in body_slides:
        txt = f"{sl.get('headline', '')} {sl.get('subtext', '')}"
        for fq in re.findall(r'["“]([^"”]{6,})["”]', txt):
            if narrative_quote_pat.search(fq):
                issues.append(
                    f"카드 {sl.get('index')}번 가짜 인용구 금지: 기자의 서술 문장(\"{fq}\")을 큰따옴표로 묶지 마세요. 큰따옴표는 실제 인물·소속사·관계자의 직접 발언에만 사용하세요."
                )
                break

    # 6) 방송 일시·발매일 안내 1회 제한 (마지막 본문 카드에만 허용)
    sched_pat = re.compile(r"(?:\d{1,2}일\s*(?:금요일|토요일|일요일|월요일|화요일|수요일|목요일|밤|오후|오전)?\s*\d{0,2}시|\d{1,2}시\s*\d{1,2}분|금요일\s*밤|토요일\s*밤|일요일\s*밤|방송됩니다|공개됩니다|발매됩니다|개봉합니다)")
    sched_indices = [sl.get("index") for sl in body_slides if sched_pat.search(f"{sl.get('headline', '')} {sl.get('subtext', '')}")]
    if len(sched_indices) > 1:
        issues.append(f"방송·발매 일시 안내가 본문 여러 카드({sched_indices})에 중복됨 — 마지막 본문 카드에 딱 1번만 작성하세요")
    elif len(sched_indices) == 1 and len(body_slides) >= 2 and sched_indices[0] != body_slides[-1].get("index"):
        issues.append(f"방송·발매 일시 안내({sched_indices[0]}번)는 마지막 본문 카드({body_slides[-1].get('index')}번)에만 배치하세요")

    # 7) 표지 스포일러 금지 & 호기심 훅(Curiosity Gap) & 카피 길이 압축 검사 (3장 이상 캐러셀)
    cover_hl = str(slides[0].get("headline") or "")
    for sp_w in ("사실무근", "전면 부인", "단순 해프닝", "해프닝으로", "결혼설 부인", "열애설 부인", "결국 해프닝"):
        if sp_w in cover_hl:
            issues.append(
                f"1번 표지 제목에 결론 스포일러('{sp_w}')가 포함됨 — 사건 발단과 궁금증 훅(Curiosity Gap)으로 바꾸고 결론은 2번 카드에서 밝히세요"
            )
            break

    cover_lines = [ln.strip() for ln in cover_hl.splitlines() if ln.strip()]
    if len(cover_lines) > 3 or any(len(ln) > 16 for ln in cover_lines):
        issues.append(
            f"1번 표지 제목이 너무 깁니다({cover_lines}) — 수식어·직함을 덜어내고 한 줄당 공백 포함 10~12자 이내, 기본 2줄(불가피 시 최대 3줄)로 강하게 압축하세요"
        )

    return issues


def build_bible(
    raw_sources_path: Path,
    cards: int = 7,
    lang: str = "ko",
    theme: str = "magazine_fullbleed",
    viral_remake: bool = False,
    photo_mode: str = "press_photo",
) -> dict:
    raw = json.loads(raw_sources_path.read_text(encoding="utf-8"))
    effective_photo_mode = "press_photo" if (photo_mode == "press_photo" or raw.get("photo_mode") == "press_photo") else "ai_editorial"
    is_press = (effective_photo_mode == "press_photo")
    is_viral = (not is_press) and (viral_remake or (raw.get("ingest_mode") == "viral_remake") or bool(raw.get("story_concept")))
    cat = raw.get("category", "culture" if is_viral else "economy")
    tone = TONE_RULES.get(cat, TONE_RULES["economy"])
    client = get_gemini_client()

    # 단일 기본 테마 영구 고정: 항상 magazine_fullbleed 사용
    theme = _load_default_theme()
    is_split = False
    cat_ko_map = {
        "politics": "정치",
        "economy": "경제",
        "society": "사회",
        "culture": "문화",
        "entertainment": "연예",
        "variety": "예능",
        "sports": "스포츠",
    }
    cat_ko = "스토리" if is_viral else cat_ko_map.get(cat, "뉴스")
    n_numbered = max(1, cards - 3)

    if is_viral:
        story_concept = raw.get("story_concept") or {
            "story_type": "heartwarming",
            "core_plot": raw.get("source_excerpt") or raw.get("topic", ""),
            "mood": "따뜻하고 흥미로운 분위기",
            "subjects": [],
            "setting": "",
            "emotional_arc": "기-승-전-결",
            "art_direction": "warm 3D illustration",
            "key_beats": raw.get("facts") or [],
        }
        story_type = story_concept.get("story_type", "heartwarming")
        if story_type not in VIRAL_TONE_RULES:
            story_type = "heartwarming"
        tone = VIRAL_TONE_RULES[story_type]
        art_dir = story_concept.get("art_direction") or "warm 3D illustration"
        fact_sheet = {
            "verified_facts": story_concept.get("key_beats") or raw.get("facts") or [story_concept.get("core_plot", "")],
            "key_numbers": [],
        }
        badge_map = {"animal": "반려이야기", "heartwarming": "따뜻한 사연", "trivia_humor": "해외 화제"}
        viral_badge = badge_map.get(story_type, "해외 사연")

        _prof = load_local_profile()
        _prof_brand = _prof.get("brand_label", "your_brand_name")
        _prof_handle = _prof.get("channel_handle", "@your_instagram_id")
        bible = {}
        for attempt in range(1, 3):
            if is_split:
                write_prompt = f"""당신은 한국 인스타그램 감성에 특화된 해외 사연 스토리 카드뉴스 수석 에디터입니다.
아래 `story_concept`만을 재료로 원문 표현·사진을 전혀 베끼지 않고 **백지에서 완전히 새로운 한국어 스토리** {cards}장을 재창작하세요.

[사연 유형]: {story_type}
[문체 규칙]: {tone}
[스토리 컨셉]: {json.dumps(story_concept, ensure_ascii=False)}

[editorial_split {cards}장 구성 규칙]
- 1장 (index 1): `"layout": "cover_box_highlight"`, `"visual_mode": "ai_editorial"`, `"badge": "{viral_badge}"`, headline에 핵심 단어 1곳을 `[[핵심단어]]` 주황 박스 강조 (줄바꿈 `\n` 1회 포함), subtext 1줄.
- 2장 ~ {cards - 2}장 ({n_numbered}장): `"layout": "split_numbered"`, `"number": "01"`~`"{n_numbered:02d}"`, `"visual_mode": "ai_editorial"`, 이야기가 기-승-전-결로 자연스럽게 이어지도록 headline 2~3줄 작성 (필요시 `{{단어}}` 골드 강조 1곳).
- {cards - 1}장: `"layout": "issue_vertical_bar"`, `"visual_mode": "typo_data_card"`, `"kicker": "이야기의 여운"`, headline 1~2줄, subtext 4~5줄(따뜻한 시선과 질문으로 마무리).
- {cards}장: `"layout": "reaction_boxes"`, `"visual_mode": "typo_data_card"`, `"kicker": "공감 포인트"`, `"headline": "이런 점이 와닿았어요"`, `"reactions": ["공감 문구1", "공감 문구2", "공감 문구3", "공감 문구4"]`, `"is_ending": true`.

[필수 AI 일러스트·안전 규칙]
1. `ai_editorial` 카드의 `ai_prompt`(영어)는 원본 사진의 구도나 특정 인물 얼굴을 베끼지 말고, **`{art_dir}`** (또는 storybook watercolor / cinematic art) 스타일로 새롭게 작성하세요.
2. **`ai_prompt`에 절대 금지 단어**: `portrait`, `face`, `celebrity`, `photorealistic person`, `real person`, `politician`, `actor`, `actress`, `idol`, `athlete` — 이 단어들은 부정문(`no ...`) 형태로도 절대 쓰지 말고, 동물·사물·풍경·뒷모습·실루엣 중심으로 따뜻하게 묘사한 뒤 끝에 `no text, no watermark`만 붙이세요.
3. `render.style_preset`은 `"editorial_split"`, `render.show_page_badge`는 반드시 `false`로 두세요.
4. `slug`는 소문자 영문+숫자+하이픈(`a-z0-9-`)으로 작성하세요.
5. `caption` 하단에 반드시 다음 문장을 그대로 포함하세요:
   `{VIRAL_DISCLAIMER}`

아래 JSON만 출력하세요:
```json
{{
  "date": "{raw.get('date', datetime.date.today().strftime('%Y%m%d'))}",
  "category": "{cat}",
  "slug": "english-short-slug",
  "title": "카드뉴스 대표 제목",
  "caption": "인스타 본문 캡션\\n\\n{VIRAL_DISCLAIMER}",
  "pinned_comment": "고정 댓글 문구",
  "hashtags": ["해외사연", "반려동물", "카드뉴스", "따뜻한이야기", "공감"],
  "render": {{
    "style_preset": "editorial_split",
    "show_page_badge": false,
    "bottom_scrim": true,
    "output_root": "E:\\\\인스타 카드뉴스\\\\완성본",
    "brand_label": "{_prof_brand}",
    "channel_handle": "{_prof_handle}",
    "footer_source_label": "AI 일러스트 재구성"
  }},
  "slides": [
    {{
      "index": 1,
      "layout": "cover_box_highlight",
      "visual_mode": "ai_editorial",
      "badge": "{viral_badge}",
      "headline": "첫 줄 제목\\n[[핵심단어]] 이야기",
      "subtext": "부제 한 줄",
      "ai_prompt": "{art_dir}, cozy warm golden hour lighting, adorable golden retriever silhouette waiting by wooden station bench, storybook atmosphere, no text, no watermark"
    }}
  ]
}}
```"""
            else:
                write_prompt = f"""당신은 한국 인스타그램 감성에 특화된 해외 사연 스토리 카드뉴스 수석 에디터입니다.
아래 `story_concept`만을 재료로 원문 표현·사진을 전혀 베끼지 않고 **백지에서 완전히 새로운 한국어 스토리** {cards}장을 재창작하세요.

[사연 유형]: {story_type}
[문체 규칙]: {tone}
[스토리 컨셉]: {json.dumps(story_concept, ensure_ascii=False)}

[필수 AI 일러스트·안전 규칙]
1. 강조는 `{{단어}}`(골드), `{{r:단어}}`(레드), `{{b:단어}}`(블루) 중괄호만 사용하세요.
2. `ai_editorial` 카드의 `ai_prompt`(영어)는 **`{art_dir}`** 스타일로 작성하고, `portrait`, `face`, `celebrity`, `photorealistic person`, `real person`을 절대 넣지 마세요.
3. `render.show_page_badge`는 반드시 `false`, 마지막 {cards}번째 카드는 `"is_ending": true`.
4. `caption` 하단에 반드시 `{VIRAL_DISCLAIMER}` 문구를 포함하세요.

아래 JSON만 출력하세요:
```json
{{
  "date": "{raw.get('date', datetime.date.today().strftime('%Y%m%d'))}",
  "category": "{cat}",
  "slug": "english-short-slug",
  "title": "카드뉴스 대표 제목",
  "caption": "인스타 본문 캡션\\n\\n{VIRAL_DISCLAIMER}",
  "pinned_comment": "고정 댓글 문구",
  "hashtags": ["해외사연", "카드뉴스", "따뜻한이야기", "공감", "스토리"],
  "render": {{
    "show_page_badge": false,
    "bottom_scrim": true,
    "output_root": "E:\\\\인스타 카드뉴스\\\\완성본",
    "brand_label": "스토리 브리핑"
  }},
  "slides": [
    {{
      "index": 1,
      "visual_mode": "ai_editorial",
      "theme": "warm_paper",
      "kicker": "{viral_badge}",
      "headline": "제목 {{강조}}",
      "subtext": "부제 한 줄",
      "ai_prompt": "{art_dir}, cozy warm lighting, symbolic storybook scene, no text, no watermark"
    }}
  ]
}}
```"""
            w_resp = _generate_with_retry(client, write_prompt)
            bible = _extract_json_block(w_resp.text or "")
            bible["sources"] = raw.get("sources", [])
            bible["source_excerpt"] = raw.get("source_excerpt", "")
            bible["fact_sheet"] = fact_sheet
            bible["story_concept"] = story_concept
            bible["story_tone"] = story_type
            bible["slug"] = _make_slug(bible.get("slug", ""))

            # 필수 고지 문구 강제 보장
            cap = (bible.get("caption") or "").strip()
            if VIRAL_DISCLAIMER not in cap:
                bible["caption"] = f"{cap}\n\n{VIRAL_DISCLAIMER}".strip()

            _enforce_magazine_structure(bible, cards=cards)
            render_cfg = bible["render"]
            render_cfg["footer_source_label"] = "AI 일러스트 재구성"

            # 민감어 초성 자동 검열
            bible = _censor_recursive(bible)
            # Gate 04 오탐 방지: 부정문 형태("no real person" 등) 자동 정리
            for sl in bible.get("slides", []):
                if sl.get("ai_prompt"):
                    sl["ai_prompt"] = re.sub(
                        r",?\s*\bno\s+(?:real\s+person|photorealistic\s+person|portrait|face|celebrity|politician|actor|actress|idol|athlete)s?\b",
                        "",
                        sl["ai_prompt"],
                        flags=re.I,
                    ).strip(" ,")
            # 허용 테마 정규화
            allowed_themes = {"dark", "navy", "warm_paper", "crimson_accent"}
            for sl in bible.get("slides", []):
                if sl.get("theme") not in allowed_themes:
                    sl["theme"] = "warm_paper" if sl.get("index", 1) == 1 else "dark"

            ov = _overlap_pct(bible["source_excerpt"], bible)
            print(f"  [재창작 {attempt}차 | 톤: {story_type}] 컨셉 대비 5-gram 일치율: {ov:.1f}%")
            if ov <= 20.0:
                break
        return bible

    # 1단계: 객관적 fact_sheet 추출
    fact_prompt = f"""아래 수집 자료에서 기자의 논평·수식어·추측을 완전히 배제하고, 육하원칙·수치·공식 발언 인용구만 뽑아 JSON으로 정리하세요.

[자료]
{json.dumps(raw, ensure_ascii=False)[:14000]}

```json
{{
  "verified_facts": ["팩트1", "팩트2", "팩트3", "팩트4", "팩트5", "팩트6"],
  "key_numbers": ["수치1", "수치2"],
  "official_quotes": ["공식 발언 인용구1"]
}}
```"""
    f_resp = _generate_with_retry(client, fact_prompt)
    fact_sheet = _extract_json_block(f_resp.text or "")

    # 1.5단계: press_photo 전용 1~9장 가변 @news100.society 스타일 작성
    if is_press:
        cards = max(1, min(9, int(cards)))
        sources_list = raw.get("sources", [])
        unique_outlets = []
        for s in sources_list:
            ol = (s.get("outlet") or "").strip()
            if ol and ol not in unique_outlets:
                unique_outlets.append(ol)
        lead_outlet = unique_outlets[0] if unique_outlets else "언론사"
        other_cnt = max(0, len(unique_outlets) - 1)
        ref_line = f"참고: {lead_outlet} 외 {other_cnt}곳 보도" if other_cnt > 0 else f"참고: {lead_outlet} 보도"
        needed_photos = max(1, cards)
        manifest_path_str = str(raw.get("photo_manifest_path") or "").strip()
        manifest_path = Path(manifest_path_str) if manifest_path_str else (SKILL_DIR / "work" / "photo_manifest.json")
        manifest = None
        main_protagonists: List[str] = []
        supporting_people: List[str] = []
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            main_protagonists = manifest.get("main_protagonists") or []
            supporting_people = manifest.get("supporting_people") or []
            photo_slots = manifest.get("approved") or []
            cover_qualified = [
                p for p in photo_slots
                if p.get("cover_eligible", True)
                and not p.get("is_supporting_only", False)
                and p.get("can_fullbleed_4x5", True)
                and int(p.get("cover_score", 0)) >= 8
            ]
            if len(cover_qualified) == 0:
                raise RuntimeError(
                    "[제작 중단] 진짜 주인공이 선명하게 나온 표지 자격(cover_eligible=true, cover_score >= 8, 1.8배 이하 확대) 보도사진이 0장입니다. "
                    "조연 단독 컷·고개 숙인 정수리·저해상도 캡처로는 표지를 제작할 수 없으므로, 주인공이 선명한 고화질 기사를 추가해 주세요."
                )
            min_needed = 1 if cards <= 2 else 3
            if len(photo_slots) < min_needed:
                raise RuntimeError(
                    f"[제작 중단] 사진 감별사(photo_auditor)를 통과한 고유 사진이 {len(photo_slots)}장뿐입니다 (최소 {min_needed}장 필요). "
                    "불량·중복 카드를 억지로 만들지 않도록 제작을 중단합니다. 사진이 풍부한 기사를 추가해 주세요."
                )
        else:
            raw_press_photos = raw.get("press_photos") or []
            if raw_press_photos:
                photo_slots = _deduplicate_photo_items(raw_press_photos)[:max(1, needed_photos)]
            else:
                photo_slots = _select_press_photos_diverse(sources_list, needed=max(1, needed_photos))
            cover_qualified = photo_slots

        # [중복 사진 제외 & 1카드 1고유 사진 원칙]
        unique_cnt = len(photo_slots)
        if unique_cnt >= 1:
            max_cards_by_photos = 1 if (unique_cnt == 1 and cards == 1) else min(9, unique_cnt + 1)
            if cards > max_cards_by_photos:
                print(
                    f"[1카드 1고유 사진 원칙] 감별사 통과 고유 사진 {unique_cnt}장에 맞춰 "
                    f"카드 장수를 {cards}장 -> {max_cards_by_photos}장으로 자동 조정합니다."
                )
                cards = max_cards_by_photos

        photo_catalog = [
            {
                "photo_id": p.get("photo_id", f"P{i:02d}"),
                "outlet": p.get("outlet", lead_outlet),
                "cover_eligible": bool(p.get("cover_eligible", True)),
                "cover_score": int(p.get("cover_score", 5)),
                "evidence_score": int(p.get("evidence_score", 5)),
                "featured_people": p.get("featured_people", []),
                "has_main_protagonist": bool(p.get("has_main_protagonist", True)),
                "is_supporting_only": bool(p.get("is_supporting_only", False)),
                "can_fullbleed_4x5": bool(p.get("can_fullbleed_4x5", True)),
                "gaze_direction": p.get("gaze_direction", "front"),
                "identity_confidence": int(p.get("identity_confidence", 9)),
                "scene_desc": p.get("scene_desc", ""),
                "orientation": "landscape" if int(p.get("width", 0)) >= int(p.get("height", 0)) else "portrait",
            }
            for i, p in enumerate(photo_slots, 1)
        ]

        mandatory_facts = _extract_mandatory_facts(client, raw, fact_sheet)
        print(
            f"  [팩트 잠금] 원인: {mandatory_facts.get('cause_and_event', '')[:45]}... | "
            f"키워드 {len(mandatory_facts.get('required_keywords', []))}개 추출"
        )

        if cards == 1:
            role_desc = (
                f"- **1장 (index 1, 단독 1장 뉴스 카드)**: `\"layout\": \"single_card\"`, `\"badge\": \"{cat_ko}\"`, "
                f"`\"is_ending\": true`. headline 2줄(`\\n` 1회, 핵심 단어 1곳 `[[핵심단어]]` 강조), "
                f"subtext는 핵심 요약 **2~3줄**(줄바꿈 포함 가능, 제3자 설명체 `-했습니다`)."
            )
            sample_slides_json = (
                f'[{{"index": 1, "layout": "single_card", "visual_mode": "press_photo", "badge": "{cat_ko}", '
                f'"headline": "첫 줄 제목\\n[[핵심단어]] 요약", "subtext": "핵심 사실을 2~3줄로 간결하게 요약했습니다.", "is_ending": true}}]'
            )
        else:
            n_mid = max(0, cards - 2)
            mid_desc = (
                f"- **2~{cards - 1}장 ({n_mid}장, 본문 보도사진 카드)**: `\"layout\": \"magazine_body\"`, `\"number\": \"01\"`~`\"{n_mid:02d}\"`, "
                f"`\"editorial_label\"`(예: `\"01 · ISSUE\"`, `\"02 · CRISIS\"`, `\"03 · CHEMISTRY\"`, `\"04 · POINT\"`), "
                f"headline(18자 내외 뉴스 포인트 소제목) + subtext(**반드시 2~3줄 이내, 75~95자**, 구체적 팩트 + 직접 인용구 `\"...\"`, `-했습니다`). "
                f"사진 묘사(옷·자세·표정·옆모습·응시 등)는 절대 금지합니다.\n"
                if n_mid > 0 else ""
            )
            role_desc = (
                f"- **1장 (index 1, 표지)**: `\"layout\": \"magazine_cover\"`, `\"badge\": \"{cat_ko}\"`, "
                f"headline은 **한 줄당 공백 포함 10~12자 이내, 기본 2줄 구성(`\\n` 1회, 불가피할 경우 최대 3줄)**으로 핵심만 압축, "
                f"반드시 `cover_score >= 8`인 `photo_id` 중 하나를 선택하세요.\n"
                f"{mid_desc}"
                f"- **{cards}장 (index {cards}, 엔딩)**: `\"layout\": \"magazine_ending\"`, `\"is_ending\": true` (표지 사진과 동일한 최고 `cover_score` 단일 컷을 실루엣 배경으로 사용)."
            )
            sample_list = [
                f'{{"index": 1, "layout": "magazine_cover", "visual_mode": "press_photo", "photo_id": "P01", "badge": "{cat_ko}", "headline": "첫 줄 제목\\n핵심 요약"}}'
            ]
            for j in range(1, n_mid + 1):
                sample_list.append(
                    f'{{"index": {j + 1}, "layout": "magazine_body", "number": "{j:02d}", "visual_mode": "press_photo", "photo_id": "P{j+1:02d}", "headline": "사진 장면에 맞는 소제목", "subtext": "해당 사진의 인물과 장면에 정확히 일치하는 2~3줄 요약입니다."}}'
                )
            sample_list.append(
                f'{{"index": {cards}, "layout": "magazine_ending", "visual_mode": "press_photo", "photo_id": "P01", "headline": "새로운 소식", "is_ending": true}}'
            )
            sample_slides_json = "[\n    " + ",\n    ".join(sample_list) + "\n  ]"

        extra_warn = ""
        _prof = load_local_profile()
        _prof_brand = _prof.get("brand_label", "your_brand_name")
        _prof_handle = _prof.get("channel_handle", "@your_instagram_id")
        bible = {}
        for attempt in range(1, 4):
            press_prompt = f"""당신은 대한민국 1등 시사·엔터 매거진 `{_prof_handle}`의 수석 에디터입니다.
아래 `mandatory_facts`(필수 팩트)와 `fact_sheet`만을 재료로 **원문 문장을 베끼지 않고 완전히 새로운 제3자 설명체(`-했습니다`)**로 **정확히 {cards}장**짜리 카드뉴스를 작성하세요.
{extra_warn}

[카테고리]: {cat} ({cat_ko})
[관련 언론사 수]: {len(unique_outlets)}곳 ({', '.join(unique_outlets[:8])})
[필수 팩트 잠금 (mandatory_facts — 본문에 100% 반영 필수)]:
{json.dumps(mandatory_facts, ensure_ascii=False, indent=2)}
[검증 통과 보도사진 목록 (photo_manifest)]:
{json.dumps(photo_catalog, ensure_ascii=False, indent=2)}
[팩트 시트]: {json.dumps(fact_sheet, ensure_ascii=False)}

[프로 에디터 4대 절대 원칙]
1. **사진 묘사 절대 금지 (Zero Alt-Text Rule)**:
   - `scene_desc`는 적합한 사진을 고르기 위한 참고용일 뿐, **절대 본문이나 소제목에 옮겨 적지 마세요.**
   - 옷차림("짙은 재킷을 입은"), 자세("쪼그려 앉아", "턱에 괸 채", "고개를 숙여"), 표정·시선("어딘가를 응시하는 옆모습", "환하게 웃고 있습니다"), 머리 모양("묶음 머리를 한") 등 사진만 봐도 아는 시각 묘사를 쓰면 즉시 불합격 처리됩니다.
2. **표지 카피 길이 압축 & 스포일러 금지 → 2번 카드 즉시 회수 (Curiosity Gap -> Hook-Payoff)**:
   - **표지 제목 카피 압축 (매거진 스타일)**: 기사 원문 제목을 그대로 쓰지 말고, **한 줄당 공백 포함 10~12자 이내, 기본 2줄 구성(고유명사 등으로 불가피할 경우 최대 3줄)**으로 핵심만 강하게 압축하세요. 수식어나 직함은 과감히 덜어내고(예: `"브랜드 컨설턴트 노희영의 새로운 도전"` → `"노희영의 새로운 도전"`) 시선이 바로 꽂히게 작성하세요.
   - 1번 표지 제목에는 **"사실무근", "부인", "해프닝", "아니었다"** 같은 기사의 최종 결론을 미리 적지 마세요! 독자가 다음 장으로 넘기도록 **사건의 발단 + 궁금증** (예: `"정유미 왼손 약지 반지\\n결혼설에 대한 입장은?"`)을 던지세요.
   - 그리고 **2번 카드**에서 즉시 결론(`"사실무근"` 등)과 핵심 원인·공식 입장을 시원하게 밝히세요.
3. **필수 팩트 & 직접 인용구 100% 수록**:
   - `mandatory_facts`의 사건 원인(`cause_and_event`), 결정적 디테일(`key_detail_evidence`), 당사자 직접 인용구(`"..."`), 핵심 시점·수치를 본문(2~{cards-1}장)에 모두 담으세요.
   - 모든 소제목은 사진 묘사가 아닌 **기사의 핵심 뉴스 포인트**로만 뽑으세요. (예: "이마 위 반창고의 정체", "앞머리를 내릴 수밖에 없었던 이유")
4. **사족 감상 카드 금지 & 방송 일시 1회 제한 & 인용구 발언자 잠금**:
   - 새로운 팩트 없이 *"현장의 긴장감을 생생하게 담아냈습니다"*, *"공감을 자아낼 것으로 보입니다"*, *"큰 웃음을 선사할 예정입니다"* 같은 추상적 홍보·감상 문구로만 채운 **사족 카드는 절대 금지**합니다. (구체적 에피소드가 본문 3장으로 완결되면 5장으로 깔끔하게 마무리하세요.)
   - **인용구 발언자 100% 팩트체크 & 가짜 인용구 금지**: 아래 `speaker_quotes`를 확인해 `발언자 + 대사`가 절대 뒤바뀌지 않게 작성하세요. 큰따옴표("...", “...”)는 **실제 인물·소속사·관계자의 직접 발언에만 사용**하며, 기자의 서술 문장(예: `"이세영은 스타랭킹 여자 랭킹 3위를 차지했다"며`)을 마치 당사자 발언처럼 큰따옴표로 묶는 가짜 인용구는 절대 금지합니다. (직접 발언이 없으면 큰따옴표 없이 담백한 서술체로 작성하세요.)
   - **방송 일시·발매일 안내 1회 제한**: 방송 일시·채널/발매일 안내는 여러 카드에 반복하지 말고 **마지막 본문 카드({cards-1}번)에 딱 1번만** 넣으세요.
   - 표지 주제와 흐름이 동떨어진 과거 사생활·결혼 TMI 등으로 억지 장수를 채우지 마세요.
5. **1사진 1사용 & 진짜 주인공 잠금 & 매거진 3종 비주얼 리듬**:
   - 이 기사의 진짜 주인공(`main_protagonists`): {main_protagonists or ['기사 핵심 인물']} | 게스트/조연(`supporting_people`): {supporting_people or ['없음']}
   - **1번 표지·마지막 엔딩 절대 규칙**: 반드시 `is_supporting_only: false`이고 `cover_eligible: true` (`cover_score >= 8`, `can_fullbleed_4x5: true`)인 **진짜 주인공** 사진만 배정하세요. 게스트/조연 단독 사진은 표지·엔딩 사용 절대 금지입니다.
   - **조연 비중 제한 & 마지막 본문 규칙**: `is_supporting_only: true`인 게스트/조연 중심 사진은 전체 카드뉴스에서 **최대 1장(많아도 2장 이하)**으로 제한하며, **마지막 본문 카드({cards-1}번)는 절대 조연 단독 클로즈업으로 끝내지 말고 주인공 또는 전체 현장 컷으로 마무리**하세요.
   - 각 슬라이드(1~{cards-1}장)에는 서로 다른 미사용 `photo_id`만 배정하세요.
   - `featured_people`을 확인하여 특정 인물이 중심인 카드(예: 김광규, 장한나)에는 반드시 그 인물이 등장하는 `photo_id`를 매칭하세요.
   - `can_fullbleed_4x5: false`인 가로 16:9 스틸컷은 단독 4:5 풀블리드로 억지 확대하지 말고, 반드시 `"layout_mode": "split_v"`(상하 2단 시네마 컷) + `"photo_ids": ["P0X", "P0Y"]`로 2장을 조합해 선명하게 배치하세요. (`split_v` 아래 칸에는 하단 글씨가 얼굴을 가리지 않는 미디엄/와이드 컷만 배치하세요.)
   - 각 본문 카드에는 `"editorial_label"` (예: `"01 · ISSUE"`, `"02 · CRISIS"`, `"03 · CHEMISTRY"`, `"04 · POINT"`)을 반드시 포함하세요.

[필수 {cards}장 구성 규칙]
{role_desc}
- **인스타그램 캡션 (`caption`)**:
  (1) 사건 경과 2문장 → (2) 현재 상황 및 공식 입장 2문장 → (3) 핵심 쟁점 질문 1문장 → (4) `의견은 댓글로 남겨주세요. 이 소식 궁금해할 사람에게도 보내주고요.` → (5) `{ref_line}`
- `hashtags`: 관련 해시태그 6~8개 (순수 단어 배열).
- `slug`: 소문자 영문+숫자+하이픈(`a-z0-9-`).
- 광고·협찬·공동구매 문구 절대 금지, 민감어는 초성 순화(`사망→ㅅ망`, `폭행→ㅍ행` 등).

아래 JSON만 출력하세요:
```json
{{
  "date": "{raw.get('date', datetime.date.today().strftime('%Y%m%d'))}",
  "category": "{cat}",
  "slug": "english-short-slug",
  "title": "카드뉴스 대표 제목",
  "caption": "사건 경과\\n\\n현재 상황 및 공식 입장\\n\\n핵심 쟁점 질문?\\n\\n의견은 댓글로 남겨주세요. 이 소식 궁금해할 사람에게도 보내주고요.\\n\\n{ref_line}",
  "pinned_comment": "고정 댓글 질문",
  "hashtags": ["태그1", "태그2", "태그3", "태그4", "태그5", "태그6"],
  "render": {{
    "style_preset": "editorial_split",
    "photo_mode": "press_photo",
    "show_page_badge": false,
    "bottom_scrim": true,
    "output_root": "E:\\\\인스타 카드뉴스\\\\완성본",
    "brand_label": "{_prof_brand}",
    "channel_handle": "{_prof_handle}",
    "footer_source_label": "보도사진"
  }},
  "slides": {sample_slides_json}
}}
```"""
            w_resp = _generate_with_retry(client, press_prompt)
            bible = _extract_json_block(w_resp.text or "")
            bible["photo_mode"] = "press_photo"
            bible["sources"] = sources_list
            bible["source_excerpt"] = raw.get("source_excerpt", "")
            bible["fact_sheet"] = fact_sheet
            bible["mandatory_facts"] = mandatory_facts
            bible["slug"] = _make_slug(bible.get("slug", ""))

            # 필수 캡션 문구 강제 보장
            cap = (bible.get("caption") or "").strip()
            cta_line = "의견은 댓글로 남겨주세요. 이 소식 궁금해할 사람에게도 보내주고요."
            if cta_line not in cap:
                cap = f"{cap}\n\n{cta_line}".strip()
            if "참고:" not in cap:
                cap = f"{cap}\n\n{ref_line}".strip()
            bible["caption"] = cap

            render_cfg = bible.setdefault("render", {})
            render_cfg["photo_mode"] = "press_photo"
            render_cfg["footer_source_label"] = "보도사진"
            _enforce_magazine_structure(bible, cards=cards)
            slides = bible["slides"]
            tot = len(slides)
            photo_by_id = {p.get("photo_id", f"P{i:02d}"): p for i, p in enumerate(photo_slots, 1)}
            best_cover_ph = cover_qualified[0] if cover_qualified else (photo_slots[0] if photo_slots else None)
            if best_cover_ph:
                bible["ending_bg_path"] = best_cover_ph["local_photo_path"]
                bible["best_cover_photo_id"] = best_cover_ph.get("photo_id", "P01")

            def _apply_photo(sl_dict: dict, ph_dict: dict) -> None:
                outlet = ph_dict.get("outlet") or lead_outlet
                sl_dict["visual_mode"] = "press_photo"
                sl_dict["photo_id"] = ph_dict.get("photo_id", "")
                sl_dict["scene_desc"] = ph_dict.get("scene_desc", "")
                sl_dict["cover_score"] = int(ph_dict.get("cover_score", 0))
                sl_dict["image_path"] = ph_dict["local_photo_path"]
                sl_dict["photo_outlet"] = outlet
                sl_dict["photo_credit"] = f"사진 {outlet}"
                sl_dict["photo_url"] = ph_dict.get("image_url", "")
                sl_dict["photo_source_url"] = ph_dict.get("url", "")
                sl_dict["original_filename"] = ph_dict.get("original_filename", "")
                sl_dict["image_license"] = f"Press photo editorial use — credit: {outlet}"

            used_photo_ids = set()
            non_sup_cnt = sum(1 for p in photo_slots if not p.get("is_supporting_only", False))
            max_sup_only = 1 if non_sup_cnt >= 3 else 2
            sup_only_used = 0
            for idx_0, sl in enumerate(slides):
                sl["index"] = idx_0 + 1
                is_last = (idx_0 == tot - 1)
                if tot == 1:
                    sl["layout"] = "magazine_cover"
                    sl["is_ending"] = True
                    if best_cover_ph:
                        _apply_photo(sl, best_cover_ph)
                        used_photo_ids.add(sl["photo_id"])
                    else:
                        sl["visual_mode"] = "typo_data_card"
                elif is_last:
                    # 엔딩 카드는 cover_score 최고점 깨끗한 단일 컷의 45% 반투명 실루엣을 배경으로 사용
                    sl["layout"] = "magazine_ending"
                    sl["is_ending"] = True
                    if best_cover_ph:
                        _apply_photo(sl, best_cover_ph)
                    else:
                        sl["visual_mode"] = "typo_data_card"
                else:
                    if idx_0 == 0:
                        sl["layout"] = "magazine_cover"
                        sl.setdefault("badge", cat_ko)
                        req_pid = str(sl.get("photo_id") or "").strip()
                        chosen = photo_by_id.get(req_pid)
                        if (
                            not chosen
                            or not chosen.get("cover_eligible", True)
                            or chosen.get("is_supporting_only", False)
                            or not chosen.get("can_fullbleed_4x5", True)
                            or int(chosen.get("cover_score", 0)) < 8
                            or req_pid in used_photo_ids
                        ):
                            chosen = best_cover_ph
                        sl["is_ending"] = False
                        if chosen:
                            _apply_photo(sl, chosen)
                            used_photo_ids.add(sl["photo_id"])
                        else:
                            sl["visual_mode"] = "typo_data_card"
                    else:
                        sl["layout"] = "magazine_body"
                        sl["number"] = f"{idx_0:02d}"
                        sl["is_ending"] = False
                        if not sl.get("editorial_label"):
                            sl["editorial_label"] = f"{idx_0:02d} · STORY"
                        remaining_photos = sum(
                            1 for p in photo_slots
                            if p.get("photo_id", "") not in used_photo_ids
                            and not (p.get("is_supporting_only") and sup_only_used >= max_sup_only)
                        )
                        remaining_body_slides = max(1, (cards - 1) - idx_0)
                        can_use_split = remaining_photos > remaining_body_slides

                        req_pids = sl.get("photo_ids") if isinstance(sl.get("photo_ids"), list) else []
                        valid_pair = []
                        if can_use_split:
                            for rp in req_pids:
                                rp_s = str(rp).strip()
                                cand = photo_by_id.get(rp_s)
                                if not cand or rp_s in used_photo_ids or rp_s in [v.get("photo_id") for v in valid_pair]:
                                    continue
                                if cand.get("is_supporting_only") and sup_only_used >= max_sup_only:
                                    continue
                                valid_pair.append(cand)
                        if len(valid_pair) >= 2:
                            p1, p2 = valid_pair[0], valid_pair[1]
                            # 좌우 2분할(split_h) 안쪽 시선 법칙(Inward Gaze Rule): 왼쪽=right/front, 오른쪽=left/front (좌우 반전 금지, 위치만 스왑)
                            lm_norm = str(sl.get("layout_mode") or sl.get("split_mode") or "").lower()
                            if lm_norm in ("split_h", "lr", "vertical", "left_right"):
                                g1 = str(p1.get("gaze_direction") or "front").lower()
                                g2 = str(p2.get("gaze_direction") or "front").lower()
                                if (g1 == "left" or g2 == "right") and (g2 in ("right", "front") and g1 in ("left", "front")):
                                    p1, p2 = p2, p1
                            _apply_photo(sl, p1)
                            sl["photo_id"] = f"{p1['photo_id']}+{p2['photo_id']}"
                            sl["image_paths"] = [p1["local_photo_path"], p2["local_photo_path"]]
                            sl.pop("image_path", None)
                            o1 = p1.get("outlet") or lead_outlet
                            o2 = p2.get("outlet") or lead_outlet
                            sl["photo_outlet"] = f"{o1}·{o2}" if o1 != o2 else o1
                            sl["photo_credit"] = f"사진 {o1}·{o2}" if o1 != o2 else f"사진 {o1}"
                            used_photo_ids.add(p1["photo_id"])
                            used_photo_ids.add(p2["photo_id"])
                            if p1.get("is_supporting_only"):
                                sup_only_used += 1
                            if p2.get("is_supporting_only"):
                                sup_only_used += 1
                        else:
                            req_pid = str(sl.get("photo_id") or "").strip()
                            chosen = photo_by_id.get(req_pid)
                            if (
                                not chosen
                                or chosen.get("photo_id", "") in used_photo_ids
                                or (chosen.get("is_supporting_only") and sup_only_used >= max_sup_only)
                            ):
                                chosen = next(
                                    (
                                        p for p in photo_slots
                                        if p.get("photo_id", "") not in used_photo_ids
                                        and not (p.get("is_supporting_only") and sup_only_used >= max_sup_only)
                                    ),
                                    None,
                                )
                            if chosen and can_use_split and not chosen.get("can_fullbleed_4x5", True):
                                # 여유 사진이 충분할 때만 1.8x 초과 확대가 필요한 가로 컷을 다른 미사용 가로 컷과 split_v로 페어링
                                partner = next(
                                    (
                                        p for p in photo_slots
                                        if p.get("photo_id", "") not in used_photo_ids
                                        and p.get("photo_id", "") != chosen.get("photo_id", "")
                                        and not (p.get("is_supporting_only") and sup_only_used >= max_sup_only)
                                    ),
                                    None,
                                )
                                if partner:
                                    _apply_photo(sl, chosen)
                                    sl["layout_mode"] = "split_v"
                                    sl["split_mode"] = "split_v"
                                    sl["photo_id"] = f"{chosen['photo_id']}+{partner['photo_id']}"
                                    sl["photo_ids"] = [chosen["photo_id"], partner["photo_id"]]
                                    sl["image_paths"] = [chosen["local_photo_path"], partner["local_photo_path"]]
                                    sl.pop("image_path", None)
                                    o1 = chosen.get("outlet") or lead_outlet
                                    o2 = partner.get("outlet") or lead_outlet
                                    sl["photo_outlet"] = f"{o1}·{o2}" if o1 != o2 else o1
                                    sl["photo_credit"] = f"사진 {o1}·{o2}" if o1 != o2 else f"사진 {o1}"
                                    used_photo_ids.add(chosen["photo_id"])
                                    used_photo_ids.add(partner["photo_id"])
                                    if chosen.get("is_supporting_only"):
                                        sup_only_used += 1
                                    if partner.get("is_supporting_only"):
                                        sup_only_used += 1
                                    continue
                            if chosen:
                                _apply_photo(sl, chosen)
                                used_photo_ids.add(sl["photo_id"])
                                if chosen.get("is_supporting_only"):
                                    sup_only_used += 1
                            else:
                                sl["visual_mode"] = "typo_data_card"

            # press_photo 모드에서 사진이 없는 빈 단색 본문 카드(typo_data_card) 자동 제거 및 총 장수 조정
            filtered_slides = []
            for sl in bible.get("slides", []):
                is_end = bool(sl.get("is_ending")) or sl.get("layout") == "magazine_ending"
                if not is_end and (sl.get("visual_mode") == "typo_data_card" or (not sl.get("image_path") and not sl.get("image_paths"))):
                    continue
                filtered_slides.append(sl)
            if len(filtered_slides) != len(bible.get("slides", [])):
                body_num = 1
                for new_idx, sl in enumerate(filtered_slides, 1):
                    sl["index"] = new_idx
                    if sl.get("layout") == "magazine_body":
                        sl["number"] = f"{body_num:02d}"
                        lbl = str(sl.get("editorial_label") or "")
                        if "·" in lbl:
                            sl["editorial_label"] = f"{body_num:02d} · {lbl.split('·', 1)[1].strip()}"
                        body_num += 1
                bible["slides"] = filtered_slides
                cards = len(filtered_slides)

            # press_photo 모드도 최종적으로 단일 기본 테마(magazine_fullbleed) + 표지/본문/엔딩 구조 강제
            _enforce_magazine_structure(bible, cards=cards)

            # 민감어 초성 검열
            bible = _censor_recursive(bible)
            allowed_themes = {"dark", "navy", "warm_paper", "crimson_accent"}
            for sl in bible.get("slides", []):
                if sl.get("theme") not in allowed_themes:
                    sl["theme"] = "dark"

            ov = _overlap_pct(bible["source_excerpt"], bible)
            ed_issues = audit_editorial_quality(bible)
            print(f"  [press_photo 재집필 {attempt}차] 원문 5-gram 일치율: {ov:.1f}% | 편집 검수 이슈: {len(ed_issues)}건")
            if ov <= 20.0 and not ed_issues:
                break
            warns = []
            if ov > 20.0:
                warns.append(f"원문 5-gram 일치율이 {ov:.1f}%였습니다. 완전히 다른 어휘로 새로 쓰세요.")
            if ed_issues:
                warns.append("편집국장 검수 실패 사유를 반드시 해결하세요: " + " / ".join(ed_issues))
            extra_warn = "주의:\n- " + "\n- ".join(warns)
        return bible

    # 2단계: 백지 재집필 (최대 2회 — 5-gram 일치율 20% 초과 시 자동 재작성)
    extra_warn = ""
    bible = {}

    for attempt in range(1, 3):
        if is_split:
            write_prompt = f"""당신은 인스타그램 매거진형 상하 분할(editorial_split) 뉴스 카드뉴스 수석 편집자입니다.
아래 `fact_sheet`만을 재료로 원문 문장을 베끼지 않고 **백지에서 완전히 새로운 표현**으로 정확히 {cards}장짜리 카드뉴스를 작성하세요.
{extra_warn}

[카테고리]: {cat} ({cat_ko})
[문체 규칙]: {tone}
[팩트 시트]: {json.dumps(fact_sheet, ensure_ascii=False)}
[출처 목록]: {json.dumps(raw.get("sources", []), ensure_ascii=False)}

[editorial_split {cards}장 구성 규칙]
- 1장 (index 1): `"layout": "cover_box_highlight"`, `"visual_mode": "ai_editorial"`, `"badge": "{cat_ko}"`, headline에 핵심 단어 1곳을 `[[핵심단어]]` 주황 박스 강조 (줄바꿈 `\n` 1회 포함), subtext 1줄.
- 2장 ~ {cards - 2}장 ({n_numbered}장): `"layout": "split_numbered"`, `"number": "01"`~`"{n_numbered:02d}"`, `"visual_mode": "ai_editorial"`, headline 2~3줄 요약 (필요시 `{{단어}}` 골드 강조 1곳).
- {cards - 1}장: `"layout": "issue_vertical_bar"`, `"visual_mode": "typo_data_card"`, `"kicker": "쟁점"`, headline 1~2줄 질문형 소제목, subtext 4~6줄 깊이 있는 쟁점 정리.
- {cards}장: `"layout": "reaction_boxes"`, `"visual_mode": "typo_data_card"`, `"kicker": "여론 반응"`, `"headline": "주요 반응은"`, `"reactions": ["시각1", "시각2", "시각3", "시각4"]`, `"is_ending": true`.

[필수 디자인·안전 규칙]
1. `ai_editorial` 카드의 `ai_prompt`(영어)에는 **절대 실존 인물(정치인/연예인/선수) 이름이나 portrait, face, celebrity, person을 넣지 말고**, 사건을 상징하는 개념적 3D/에디토리얼 일러스트만 묘사하세요.
2. `render.style_preset`은 `"editorial_split"`, `render.show_page_badge`는 반드시 `false`로 두세요.
3. slug는 소문자 영문+숫자+하이픈(`a-z0-9-`)으로 작성하세요.

아래 JSON만 출력하세요:
```json
{{
  "date": "{raw.get('date', datetime.date.today().strftime('%Y%m%d'))}",
  "category": "{cat}",
  "slug": "english-short-slug",
  "title": "카드뉴스 대표 제목",
  "caption": "인스타 본문 캡션",
  "pinned_comment": "고정 댓글 문구",
  "hashtags": ["태그1", "태그2", "태그3", "태그4", "태그5"],
  "render": {{
    "style_preset": "editorial_split",
    "show_page_badge": false,
    "bottom_scrim": true,
    "output_root": "E:\\\\인스타 카드뉴스\\\\완성본",
    "brand_label": "{_prof_brand}",
    "channel_handle": "{_prof_handle}",
    "footer_source_label": "그래픽 AI 재구성"
  }},
  "slides": [
    {{
      "index": 1,
      "layout": "cover_box_highlight",
      "visual_mode": "ai_editorial",
      "badge": "{cat_ko}",
      "headline": "첫 줄 제목\\n[[핵심단어]] 요약",
      "subtext": "부제 한 줄",
      "ai_prompt": "conceptual minimalist 3D editorial illustration, warm dark espresso and amber palette, no text, no people"
    }}
  ]
}}
```"""
        else:
            write_prompt = f"""당신은 인스타그램 뉴스 카드뉴스 수석 편집자입니다.
아래 `fact_sheet`만을 재료로 원문 문장을 베끼지 않고 **백지에서 완전히 새로운 표현**으로 {cards}장짜리 카드뉴스를 작성하세요.
{extra_warn}

[카테고리]: {cat}
[문체 규칙]: {tone}
[팩트 시트]: {json.dumps(fact_sheet, ensure_ascii=False)}
[출처 목록]: {json.dumps(raw.get("sources", []), ensure_ascii=False)}

[필수 디자인·안전 규칙]
1. 강조는 `{{단어}}`(골드), `{{r:단어}}`(레드), `{{b:단어}}`(블루) 중괄호만 사용하세요.
2. `visual_mode`는 `ai_editorial` 또는 `typo_data_card`만 사용하세요. (경제/스포츠는 `typo_data_card` 적극 활용)
3. `ai_editorial` 카드의 `ai_prompt`(영어 `prompt_en`)에는 **절대 실존 인물(정치인/연예인/선수) 이름이나 portrait, face, celebrity, person을 넣지 말고**, 사건을 상징하는 개념적 3D/에디토리얼 일러스트만 묘사하세요.
4. `render.show_page_badge`는 반드시 `false`로 두세요.
5. 마지막 {cards}번째 카드는 `"is_ending": true`로 설정하세요.
6. slug는 소문자 영문+숫자+하이픈(`a-z0-9-`)으로 작성하세요.

아래 JSON만 출력하세요:
```json
{{
  "date": "{raw.get('date', datetime.date.today().strftime('%Y%m%d'))}",
  "category": "{cat}",
  "slug": "english-short-slug",
  "title": "카드뉴스 대표 제목",
  "caption": "인스타 본문 캡션",
  "pinned_comment": "고정 댓글 문구",
  "hashtags": ["태그1", "태그2", "태그3", "태그4", "태그5"],
  "render": {{
    "show_page_badge": false,
    "bottom_scrim": true,
    "output_root": "E:\\\\인스타 카드뉴스\\\\완성본",
    "brand_label": "뉴스 브리핑"
  }},
  "slides": [
    {{
      "index": 1,
      "visual_mode": "ai_editorial",
      "theme": "navy",
      "kicker": "핵심 요약",
      "headline": "제목 {{강조}}",
      "subtext": "부제 한 줄",
      "ai_prompt": "conceptual minimalist 3D editorial illustration, dark navy palette, no text, no people"
    }}
  ]
}}
```"""
        w_resp = _generate_with_retry(client, write_prompt)
        bible = _extract_json_block(w_resp.text or "")
        bible["sources"] = raw.get("sources", [])
        bible["source_excerpt"] = raw.get("source_excerpt", "")
        bible["fact_sheet"] = fact_sheet
        bible["slug"] = _make_slug(bible.get("slug", ""))
        _enforce_magazine_structure(bible, cards=cards)
        render_cfg = bible["render"]
        render_cfg.setdefault("footer_source_label", "그래픽 AI 재구성")

        # 민감어 초성 자동 검열
        bible = _censor_recursive(bible)

        # 허용 테마 밖의 이름 자동 정규화
        allowed_themes = {"dark", "navy", "warm_paper", "crimson_accent"}
        for sl in bible.get("slides", []):
            if sl.get("theme") not in allowed_themes:
                sl["theme"] = "navy" if sl.get("index", 1) == 1 else "dark"

        ov = _overlap_pct(bible["source_excerpt"], bible)
        print(f"  [재집필 {attempt}차] 원문 5-gram 일치율: {ov:.1f}%")
        if ov <= 20.0:
            break
        extra_warn = f"주의: 직전 작성본의 원문 5-gram 일치율이 {ov:.1f}%로 높았습니다. 모든 문장을 완전히 다른 어휘와 구조로 새로 쓰세요."

    return bible


def main():
    ap = argparse.ArgumentParser(description="news-carousel-v1 팩트 추출 및 백지 재집필기")
    ap.add_argument("raw_sources_json")
    ap.add_argument("--cards", type=int, default=7)
    ap.add_argument("--lang", default="ko")
    ap.add_argument("--theme", choices=["magazine_fullbleed", "editorial_split", "default"], default=_load_default_theme())
    ap.add_argument("--photo-mode", choices=["press_photo", "ai_editorial"], default="press_photo")
    ap.add_argument("--viral-remake", action="store_true", help="해외 사연 재창작 모드")
    ap.add_argument("--out", default="news_bible.json")
    args = ap.parse_args()

    try:
        bible = build_bible(
            Path(args.raw_sources_json).resolve(),
            cards=max(1, min(9, args.cards)),
            lang=args.lang,
            theme=args.theme,
            viral_remake=args.viral_remake,
            photo_mode=args.photo_mode,
        )
    except Exception as e:
        print(f"[대본 생성 오류] {e}", file=sys.stderr)
        sys.exit(2)

    out_p = Path(args.out).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(bible, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[대본 생성 완료] 카드 {len(bible.get('slides', []))}장 -> {out_p}")


if __name__ == "__main__":
    main()
