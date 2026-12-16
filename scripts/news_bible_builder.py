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


def _select_press_photos_diverse(sources: list, needed: int = 7) -> list:
    """
    슬라이드마다 가급적 서로 다른 언론사 사진을 배정한다.
    1차: 언론사 중복 없이 1장씩 선택
    2차: 부족하면 나머지 유효 사진으로 보충
    3차: 그래도 부족하면 기존 유효 사진을 순환 재사용
    """
    valid = [s for s in sources if s.get("local_photo_path") and Path(s["local_photo_path"]).exists()]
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
    idx = 0
    while len(picked) < needed:
        picked.append(valid[idx % len(valid)])
        idx += 1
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
    render_cfg.setdefault("output_root", r"E:\인스타 카드뉴스\완성본")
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
        raw_press_photos = raw.get("press_photos") or []
        if raw_press_photos:
            # 단일 기사의 다중 본문 사진(press_01, press_02, press_03...)을 겹치지 않게 순서대로 우선 배정
            photo_slots = [p for p in raw_press_photos if p.get("local_photo_path")][:max(1, needed_photos)]
        else:
            photo_slots = _select_press_photos_diverse(sources_list, needed=max(1, needed_photos))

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
        elif cards <= 3:
            n_mid = cards - 1
            role_desc = (
                f"- **1장 (index 1, 표지)**: `\"layout\": \"cover_box_highlight\"`, `\"badge\": \"{cat_ko}\"`, headline 2줄(`[[핵심단어]]`), subtext 1줄.\n"
                f"- **2~{cards}장 ({n_mid}장, 상하 분할 본문)**: `\"layout\": \"split_numbered\"`, `\"number\": \"01\"`~`\"{n_mid:02d}\"`, "
                f"headline 2~3줄 요약(`-했습니다`). 마지막 {cards}장은 `\"is_ending\": true`."
            )
            sample_list = [
                f'{{"index": 1, "layout": "cover_box_highlight", "visual_mode": "press_photo", "badge": "{cat_ko}", "headline": "첫 줄 제목\\n[[핵심단어]] 요약", "subtext": "부제 한 줄"}}'
            ]
            for j in range(1, n_mid + 1):
                end_flag = ', "is_ending": true' if j == n_mid else ""
                sample_list.append(
                    f'{{"index": {j + 1}, "layout": "split_numbered", "number": "{j:02d}", "visual_mode": "press_photo", "headline": "본문 2~3줄 요약입니다."{end_flag}}}'
                )
            sample_slides_json = "[\n    " + ",\n    ".join(sample_list) + "\n  ]"
        elif cards <= 6:
            n_mid = cards - 2
            role_desc = (
                f"- **1장 (index 1, 표지)**: `\"layout\": \"cover_box_highlight\"`, `\"badge\": \"{cat_ko}\"`, headline 2줄(`[[핵심단어]]`), subtext 1줄.\n"
                f"- **2~{cards - 1}장 ({n_mid}장, 상하 분할 본문)**: `\"layout\": \"split_numbered\"`, `\"number\": \"01\"`~`\"{n_mid:02d}\"`, headline 2~3줄 요약(`-했습니다`).\n"
                f"- **{cards}장 (index {cards}, `쟁점` 정리 카드)**: `\"layout\": \"issue_vertical_bar\"`, `\"kicker\": \"쟁점\"`, headline 1~2줄, subtext 5~6줄(마지막은 질문형), `\"is_ending\": true`."
            )
            sample_list = [
                f'{{"index": 1, "layout": "cover_box_highlight", "visual_mode": "press_photo", "badge": "{cat_ko}", "headline": "첫 줄 제목\\n[[핵심단어]] 요약", "subtext": "부제 한 줄"}}'
            ]
            for j in range(1, n_mid + 1):
                sample_list.append(
                    f'{{"index": {j + 1}, "layout": "split_numbered", "number": "{j:02d}", "visual_mode": "press_photo", "headline": "본문 2~3줄 요약입니다."}}'
                )
            sample_list.append(
                f'{{"index": {cards}, "layout": "issue_vertical_bar", "visual_mode": "typo_data_card", "kicker": "쟁점", "headline": "핵심 쟁점 소제목", "subtext": "심층 요약 5~6줄... 여러분의 생각은 어떠신가요?", "is_ending": true}}'
            )
            sample_slides_json = "[\n    " + ",\n    ".join(sample_list) + "\n  ]"
        else:
            n_mid = cards - 3
            role_desc = (
                f"- **1장 (index 1, 표지)**: `\"layout\": \"cover_box_highlight\"`, `\"badge\": \"{cat_ko}\"`, headline 2줄(`[[핵심단어]]`), subtext 1줄.\n"
                f"- **2~{cards - 2}장 ({n_mid}장, 상하 분할 본문)**: `\"layout\": \"split_numbered\"`, `\"number\": \"01\"`~`\"{n_mid:02d}\"`, headline 2~3줄 요약(`-했습니다`).\n"
                f"- **{cards - 1}장 (index {cards - 1}, `쟁점` 정리 카드)**: `\"layout\": \"issue_vertical_bar\"`, `\"kicker\": \"쟁점\"`, headline 1~2줄, subtext 5~6줄(마지막은 질문형).\n"
                f"- **{cards}장 (index {cards}, `댓글 반응` 요약 카드)**: `\"layout\": \"reaction_boxes\"`, `\"kicker\": \"댓글 반응\"`, `\"headline\": \"네티즌 반응은\"`, `\"reaction_meta\": \"관련 보도 {len(unique_outlets)}곳 · 주요 여론 요약\"`, `\"reactions\"`: 5~6개 익명 여론, `\"is_ending\": true`."
            )
            sample_list = [
                f'{{"index": 1, "layout": "cover_box_highlight", "visual_mode": "press_photo", "badge": "{cat_ko}", "headline": "첫 줄 제목\\n[[핵심단어]] 요약", "subtext": "부제 한 줄"}}'
            ]
            for j in range(1, n_mid + 1):
                sample_list.append(
                    f'{{"index": {j + 1}, "layout": "split_numbered", "number": "{j:02d}", "visual_mode": "press_photo", "headline": "본문 2~3줄 요약입니다."}}'
                )
            sample_list.append(
                f'{{"index": {cards - 1}, "layout": "issue_vertical_bar", "visual_mode": "typo_data_card", "kicker": "쟁점", "headline": "핵심 쟁점 소제목", "subtext": "심층 요약 5~6줄... 여러분의 생각은 어떠신가요?"}}'
            )
            sample_list.append(
                f'{{"index": {cards}, "layout": "reaction_boxes", "visual_mode": "typo_data_card", "kicker": "댓글 반응", "reaction_meta": "관련 보도 {len(unique_outlets)}곳 · 주요 여론 요약", "headline": "네티즌 반응은", "reactions": ["반응1", "반응2", "반응3", "반응4", "반응5"], "is_ending": true}}'
            )
            sample_slides_json = "[\n    " + ",\n    ".join(sample_list) + "\n  ]"

        extra_warn = ""
        _prof = load_local_profile()
        _prof_brand = _prof.get("brand_label", "your_brand_name")
        _prof_handle = _prof.get("channel_handle", "@your_instagram_id")
        bible = {}
        for attempt in range(1, 3):
            press_prompt = f"""당신은 인스타그램 시사 매거진 `@news100.society` 스타일의 수석 뉴스 에디터입니다.
아래 `fact_sheet`만을 재료로 **원문 문장을 절대 베끼지 않고 완전히 새로운 제3자 설명체(`-했습니다`)**로 **정확히 {cards}장**짜리 카드뉴스를 작성하세요.
{extra_warn}

[카테고리]: {cat} ({cat_ko})
[관련 언론사 수]: {len(unique_outlets)}곳 ({', '.join(unique_outlets[:8])})
[팩트 시트]: {json.dumps(fact_sheet, ensure_ascii=False)}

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
    "brand_label": "@news100.society",
    "channel_handle": "@news100.society",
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
            for idx_0, sl in enumerate(slides):
                sl["index"] = idx_0 + 1
                is_last = (idx_0 == tot - 1)
                if tot == 1:
                    sl["layout"] = "magazine_cover"
                    sl["is_ending"] = True
                    if photo_slots:
                        ph = photo_slots[0]
                        outlet = ph.get("outlet") or lead_outlet
                        sl["visual_mode"] = "press_photo"
                        sl["image_path"] = ph["local_photo_path"]
                        sl["photo_outlet"] = outlet
                        sl["photo_credit"] = f"사진 {outlet}"
                        sl["photo_url"] = ph.get("image_url", "")
                        sl["photo_source_url"] = ph.get("url", "")
                        sl["original_filename"] = ph.get("original_filename", "")
                        sl["image_license"] = f"Press photo editorial use — credit: {outlet}"
                    else:
                        sl["visual_mode"] = "typo_data_card"
                elif tot <= 3:
                    if idx_0 == 0:
                        sl["layout"] = "cover_box_highlight"
                        sl.setdefault("badge", cat_ko)
                    else:
                        sl["layout"] = "split_numbered"
                        sl["number"] = f"{idx_0:02d}"
                    sl["is_ending"] = is_last
                    if photo_slots:
                        ph = photo_slots[idx_0 % len(photo_slots)]
                        outlet = ph.get("outlet") or lead_outlet
                        sl["visual_mode"] = "press_photo"
                        sl["image_path"] = ph["local_photo_path"]
                        sl["photo_outlet"] = outlet
                        sl["photo_credit"] = f"사진 {outlet}"
                        sl["photo_url"] = ph.get("image_url", "")
                        sl["photo_source_url"] = ph.get("url", "")
                        sl["original_filename"] = ph.get("original_filename", "")
                        sl["image_license"] = f"Press photo editorial use — credit: {outlet}"
                    else:
                        sl["visual_mode"] = "typo_data_card"
                elif tot <= 6:
                    if idx_0 == 0:
                        sl["layout"] = "cover_box_highlight"
                        sl.setdefault("badge", cat_ko)
                        if photo_slots:
                            ph = photo_slots[0]
                            outlet = ph.get("outlet") or lead_outlet
                            sl["visual_mode"] = "press_photo"
                            sl["image_path"] = ph["local_photo_path"]
                            sl["photo_outlet"] = outlet
                            sl["photo_credit"] = f"사진 {outlet}"
                            sl["photo_url"] = ph.get("image_url", "")
                            sl["photo_source_url"] = ph.get("url", "")
                            sl["original_filename"] = ph.get("original_filename", "")
                            sl["image_license"] = f"Press photo editorial use — credit: {outlet}"
                    elif is_last:
                        sl["layout"] = "issue_vertical_bar" if sl.get("layout") != "reaction_boxes" else "reaction_boxes"
                        sl["visual_mode"] = "typo_data_card"
                        sl.setdefault("kicker", "쟁점" if sl["layout"] == "issue_vertical_bar" else "댓글 반응")
                        sl["is_ending"] = True
                    else:
                        sl["layout"] = "split_numbered"
                        sl["number"] = f"{idx_0:02d}"
                        if photo_slots:
                            ph = photo_slots[idx_0 % len(photo_slots)]
                            outlet = ph.get("outlet") or lead_outlet
                            sl["visual_mode"] = "press_photo"
                            sl["image_path"] = ph["local_photo_path"]
                            sl["photo_outlet"] = outlet
                            sl["photo_credit"] = f"사진 {outlet}"
                            sl["photo_url"] = ph.get("image_url", "")
                            sl["photo_source_url"] = ph.get("url", "")
                            sl["original_filename"] = ph.get("original_filename", "")
                            sl["image_license"] = f"Press photo editorial use — credit: {outlet}"
                else:
                    if idx_0 == 0:
                        sl["layout"] = "cover_box_highlight"
                        sl.setdefault("badge", cat_ko)
                        if photo_slots:
                            ph = photo_slots[0]
                            outlet = ph.get("outlet") or lead_outlet
                            sl["visual_mode"] = "press_photo"
                            sl["image_path"] = ph["local_photo_path"]
                            sl["photo_outlet"] = outlet
                            sl["photo_credit"] = f"사진 {outlet}"
                            sl["photo_url"] = ph.get("image_url", "")
                            sl["photo_source_url"] = ph.get("url", "")
                            sl["original_filename"] = ph.get("original_filename", "")
                            sl["image_license"] = f"Press photo editorial use — credit: {outlet}"
                    elif idx_0 == tot - 2:
                        sl["layout"] = "issue_vertical_bar"
                        sl["visual_mode"] = "typo_data_card"
                        sl["kicker"] = "쟁점"
                    elif is_last:
                        sl["layout"] = "reaction_boxes"
                        sl["visual_mode"] = "typo_data_card"
                        sl["kicker"] = "댓글 반응"
                        sl.setdefault("reaction_meta", f"관련 보도 {len(unique_outlets)}곳 · 주요 여론 요약")
                        sl.setdefault("headline", "네티즌 반응은")
                        sl["is_ending"] = True
                    else:
                        sl["layout"] = "split_numbered"
                        sl["number"] = f"{idx_0:02d}"
                        if photo_slots:
                            ph = photo_slots[idx_0 % len(photo_slots)]
                            outlet = ph.get("outlet") or lead_outlet
                            sl["visual_mode"] = "press_photo"
                            sl["image_path"] = ph["local_photo_path"]
                            sl["photo_outlet"] = outlet
                            sl["photo_credit"] = f"사진 {outlet}"
                            sl["photo_url"] = ph.get("image_url", "")
                            sl["photo_source_url"] = ph.get("url", "")
                            sl["original_filename"] = ph.get("original_filename", "")
                            sl["image_license"] = f"Press photo editorial use — credit: {outlet}"

            # press_photo 모드도 최종적으로 단일 기본 테마(magazine_fullbleed) + 표지/본문/엔딩 구조 강제
            _enforce_magazine_structure(bible, cards=cards)

            # 민감어 초성 검열
            bible = _censor_recursive(bible)
            allowed_themes = {"dark", "navy", "warm_paper", "crimson_accent"}
            for sl in bible.get("slides", []):
                if sl.get("theme") not in allowed_themes:
                    sl["theme"] = "dark"

            ov = _overlap_pct(bible["source_excerpt"], bible)
            print(f"  [press_photo 재집필 {attempt}차] 원문 5-gram 일치율: {ov:.1f}%")
            if ov <= 20.0:
                break
            extra_warn = f"주의: 직전 원고의 원문 5-gram 일치율이 {ov:.1f}%였습니다. 모든 문장을 완전히 다른 어휘로 새로 쓰세요."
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
