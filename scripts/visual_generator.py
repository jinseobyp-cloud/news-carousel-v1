#!/usr/bin/env python3
"""
visual_generator.py — news-carousel-v1 AI 배경 이미지 생성기
(Gemini Developer API `generate_content` 이미지 출력 방식, 3:4 비율)
- 더 이상 Gemini Developer API에서 지원되지 않는 구버전 `imagen-3.0-*` / `generate_images()` 호출을 제거하고,
  실제 `client.models.list()`에 등록된 최신 `gemini-*-image` / `gemini-nano-banana-*` 모델을 호출한다.
- 실존 인물 얼굴·언론사 로고·글자 금지 네거티브 가드를 유지한다.
- API 할당량 초과(예: 무료 등급 limit: 0)나 일시적 오류 발생 시 프로그램이 멈추지 않고
  친절한 한국어 안내와 함께 자동으로 typo_data_card 모드로 안전 폴백한다.
"""

import argparse
import io
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from PIL import Image

SKILL_DIR = Path(__file__).resolve().parent.parent
load_dotenv(SKILL_DIR / ".env")

NEGATIVE_GUARD = (
    "no real person, no politician, no celebrity, no athlete, no human face, "
    "no broadcast logo, no news watermark, no text, no letters, no Korean text, no English words"
)

# Gemini Developer API `generate_content` 지원 최신 이미지 생성 모델 우선순위
IMAGE_MODELS = [
    "gemini-2.5-flash-image",
    "gemini-3.1-flash-image",
    "gemini-3.1-flash-lite-image",
    "gemini-nano-banana-2.1",
    "gemini-3-pro-image",
    "gemini-nano-banana-3",
]


def _is_free_tier_zero_quota(err_text: str) -> bool:
    low = err_text.lower()
    return ("resource_exhausted" in low or "429" in low) and "limit: 0" in low and "free tier" in low


def _try_generate_image(client, prompt_en: str, out_file: Path) -> tuple[bool, str]:
    from google.genai import types

    full_prompt = (
        f"{prompt_en.strip()}, conceptual editorial illustration, "
        f"clean dark lower third for caption readability, {NEGATIVE_GUARD}"
    )
    config = types.GenerateContentConfig(
        response_modalities=["IMAGE"],
        image_config=types.ImageConfig(aspect_ratio="3:4"),
    )
    for model_name in IMAGE_MODELS:
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=full_prompt,
                config=config,
            )
            candidates = getattr(resp, "candidates", None) or []
            if not candidates or not getattr(candidates[0], "content", None):
                continue
            parts = getattr(candidates[0].content, "parts", None) or []
            img_part = next(
                (p for p in parts if getattr(p, "inline_data", None) and getattr(p.inline_data, "data", None)),
                None,
            )
            if not img_part:
                print(f"    [안내] {model_name} 응답에 이미지 데이터가 없습니다.")
                continue
            im = Image.open(io.BytesIO(img_part.inline_data.data)).convert("RGB")
            out_file.parent.mkdir(parents=True, exist_ok=True)
            im.save(out_file, "JPEG", quality=93, subsampling=0)
            return True, model_name
        except Exception as e:
            err_msg = str(e)
            if _is_free_tier_zero_quota(err_msg):
                print(
                    f"    [안내] {model_name} 호출 차단: 현재 GEMINI_API_KEY가 무료 등급(Free Tier)이며 "
                    "이미지 생성 무료 할당량이 0회(limit: 0)입니다. "
                    "(Google AI Studio에서 해당 프로젝트에 결제/Pay-as-you-go 연결 시 즉시 작동합니다.)"
                )
                return False, ""
            print(f"    [안내] {model_name} 생성 실패: {err_msg[:180]}")
    return False, ""


def generate_visuals(bible_path: Path) -> None:
    bible = json.loads(bible_path.read_text(encoding="utf-8"))
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    img_dir = bible_path.parent / "generated_bg"
    client = None

    if api_key and api_key != "여기에_키_입력":
        try:
            from google import genai
            client = genai.Client(api_key=api_key)
        except Exception as e:
            print(f"[안내] Gemini 클라이언트 초기화 실패 -> typo_data_card 폴백: {e}")

    changed = False
    for sl in bible.get("slides", []):
        if sl.get("visual_mode") != "ai_editorial":
            continue
        idx = sl["index"]
        if sl.get("image_path"):
            p = Path(sl["image_path"])
            if not p.is_absolute():
                p = bible_path.parent / p
            if p.exists():
                print(f"  [카드 {idx}] 기존 배경 이미지 유지: {p.name}")
                continue
        prompt_en = sl.get("ai_prompt") or sl.get("prompt_en") or ""
        out_file = img_dir / f"bg_{idx:02d}.jpg"
        ok = False
        used_model = ""
        if client and prompt_en:
            print(f"  [카드 {idx}] AI 배경 생성 시도 중 (Gemini generate_content 이미지 API, 3:4)...")
            ok, used_model = _try_generate_image(client, prompt_en, out_file)

        if ok:
            sl["image_path"] = str(out_file)
            sl["image_license"] = f"AI-generated editorial background (non-real-person, {used_model})"
            changed = True
            print(f"  [카드 {idx}] AI 배경 생성 완료 ({used_model}) -> {out_file.name}")
        else:
            # 안전한 자동 폴백: 프로그램이 멈추지 않도록 typo_data_card로 전환
            sl["visual_mode"] = "typo_data_card"
            sl["image_license"] = "Fallback to typo_data_card (AI generation unavailable)"
            sl.pop("image_path", None)
            changed = True
            print(f"  [카드 {idx}] AI 배경 생성 건너뜀 -> 고급 typo_data_card 모드로 자동 전환")

    if changed:
        bible_path.write_text(json.dumps(bible, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="news-carousel-v1 AI 배경 이미지 생성기")
    ap.add_argument("bible_json")
    args = ap.parse_args()
    generate_visuals(Path(args.bible_json).resolve())


if __name__ == "__main__":
    main()
