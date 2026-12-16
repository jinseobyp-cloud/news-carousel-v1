#!/usr/bin/env python3
"""
magazine_fullbleed_renderer.py — news-carousel-v1 풀블리드 매거진형 테마 (@tripgoing 스타일)
1080x1350(4:5), 1~9장 가변 지원.

레이아웃:
  - magazine_cover  (1장 표지): 풀블리드 배경 + 하단 55~100% 선형 그라데이션 + wordmark_badge.png
                                + Pretendard ExtraBold 2줄 제목(그림자) + 하단 대칭 바(y=1265)
  - magazine_body   (중간 본문): 우측 상단 ©출처 + 하단 좌측 Bold(44) 제목 + 같은 줄 SemiBold(26) 보조정보
                                + Light(30) 3줄 본문(#EAEAEF) + 하단 중앙 미니 심볼(y=1295)
  - magazine_ending (마지막 엔딩): 표지 배경 블러+다크 + 정중앙 대형 워드마크 + Light(34) 2줄 인사말
                                + 출처 요약 + 하단 대칭 바(y=1265, 수미상관)
공통:
  - 비교 이미지 2장이 들어오면 좌우 50:50 세로 분할 콜라주로 자동 합성
"""

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

import face_guard
import logo_generator
from profile_loader import get_profile_logo_path, load_local_profile

CARD_W, CARD_H = 1080, 1350
SKILL_DIR = Path(__file__).resolve().parent.parent
FONTS_DIR = SKILL_DIR / "assets" / "fonts"

WHITE = (255, 255, 255, 255)
BODY_COL = (234, 234, 239, 255)       # #EAEAEF
MUTED_WHITE = (255, 255, 255, 195)
META_WHITE = (234, 234, 239, 215)
SYM_LINE_COL = (255, 255, 255, 135)

CAT_EN_MAP: Dict[str, str] = {
    "politics": "politics",
    "economy": "economy",
    "society": "society",
    "culture": "culture",
    "entertainment": "entertainment",
    "variety": "variety",
    "sports": "sports",
}


def _strip_markup(text: str) -> str:
    """다른 테마용 [[강조]]/{g:강조} 표기가 섞여 들어와도 깔끔하게 제거."""
    if not text:
        return ""
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\{(?:[rgb]:)?([^}]+)\}", r"\1", text)
    return text


def _load_pretendard(weight: str, size: int) -> ImageFont.FreeTypeFont:
    """assets/fonts/ 내 Pretendard 정적 OTF를 우선 로드."""
    candidates = [
        FONTS_DIR / f"Pretendard-{weight}.otf",
        FONTS_DIR / "Pretendard-Bold.otf" if weight in ("ExtraBold", "Bold", "SemiBold") else FONTS_DIR / "Pretendard-Regular.otf",
        Path(r"C:\Windows\Fonts\malgunbd.ttf") if weight in ("ExtraBold", "Bold", "SemiBold") else Path(r"C:\Windows\Fonts\malgun.ttf"),
    ]
    for p in candidates:
        if p.exists():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()


def _fit_cover(img: Image.Image, tw: int, th: int) -> Image.Image:
    """비율 유지 풀블리드 크롭 (검은 여백 없음)."""
    iw, ih = img.size
    if iw == 0 or ih == 0:
        return Image.new("RGB", (tw, th), (24, 26, 30))
    scale = max(tw / iw, th / ih)
    nw, nh = max(1, int(round(iw * scale))), max(1, int(round(ih * scale)))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    ox = (nw - tw) // 2
    oy = (nh - th) // 2
    return resized.crop((ox, oy, ox + tw, oy + th))


def _resolve_img_path(raw_path: str, base_dir: Path) -> Optional[Path]:
    if not raw_path:
        return None
    p = Path(raw_path)
    if not p.is_absolute():
        p = base_dir / p
    return p if p.exists() else None


def _make_fallback_bg(w: int, h: int, seed_idx: int) -> Image.Image:
    """이미지 파일이 없을 때 사용하는 차분한 다크 매거진 그라데이션."""
    palettes = [
        ((38, 48, 66), (14, 18, 26)),
        ((48, 42, 38), (18, 16, 15)),
        ((30, 52, 54), (12, 22, 24)),
        ((46, 38, 56), (18, 14, 22)),
    ]
    top_c, bot_c = palettes[seed_idx % len(palettes)]
    small = Image.new("RGB", (12, 120))
    px = small.load()
    for y in range(120):
        t = y / 119.0
        r = int(round(top_c[0] * (1 - t) + bot_c[0] * t))
        g = int(round(top_c[1] * (1 - t) + bot_c[1] * t))
        b = int(round(top_c[2] * (1 - t) + bot_c[2] * t))
        for x in range(12):
            px[x, y] = (r, g, b)
    return small.resize((w, h), Image.Resampling.BICUBIC)


def _load_slide_background_with_mode(
    slide: dict,
    base_dir: Path,
    fallback_idx: int = 0,
    force_cover_only: bool = False,
    card_w: int = CARD_W,
    card_h: int = CARD_H,
) -> Tuple[Image.Image, str, int]:
    """
    단일 이미지는 face_guard.compose_magazine_background(블러 0%, 액자 0%, 잘림 0%)로 배치하고,
    비교 이미지 2장이 있으면 좌우 50:50 세로 분할 콜라주로 자동 합성합니다.
    """
    paths_raw: List[str] = []
    if isinstance(slide.get("image_paths"), list) and slide["image_paths"]:
        paths_raw.extend(str(p) for p in slide["image_paths"] if p)
    else:
        if slide.get("image_path"):
            paths_raw.append(str(slide["image_path"]))
        if slide.get("image_path_2"):
            paths_raw.append(str(slide["image_path_2"]))

    resolved: List[Path] = []
    for rp in paths_raw:
        found = _resolve_img_path(rp, base_dir)
        if found:
            resolved.append(found)

    if len(resolved) >= 2:
        half_w = card_w // 2
        if card_h == 1080:
            # 1:1 캔버스에서는 상단 740px 영역에 두 사진을 잘림 최소화 비율로 나란히 배치 + 하단 딥블랙 연결
            photo_h = 740
            left_im = face_guard.render_top_anchor_cover(Image.open(resolved[0]).convert("RGB"), half_w, photo_h)
            right_im = face_guard.render_top_anchor_cover(Image.open(resolved[1]).convert("RGB"), card_w - half_w, photo_h)
            canvas = Image.new("RGBA", (card_w, card_h), (*face_guard.DEEP_BLACK, 255))
            canvas.paste(left_im.convert("RGBA"), (0, 0))
            canvas.paste(right_im.convert("RGBA"), (half_w, 0))
            d = ImageDraw.Draw(canvas)
            d.line([(half_w, 0), (half_w, photo_h)], fill=(255, 255, 255, 200), width=2)
            # 하단 110px 자연 그라데이션
            fh = 110
            strip = Image.new("RGBA", (1, photo_h), (0, 0, 0, 0))
            spx = strip.load()
            for y in range(photo_h - fh, photo_h):
                t = (y - (photo_h - fh)) / max(1, fh - 1)
                spx[0, y] = (*face_guard.DEEP_BLACK, int(round(255 * (t ** 1.35))))
            canvas.alpha_composite(strip.resize((card_w, photo_h), Image.Resampling.NEAREST), (0, 0))
            return canvas.convert("RGB"), "top_bleed", photo_h
        left_im = _fit_cover(Image.open(resolved[0]).convert("RGB"), half_w, card_h)
        right_im = _fit_cover(Image.open(resolved[1]).convert("RGB"), card_w - half_w, card_h)
        canvas = Image.new("RGB", (card_w, card_h))
        canvas.paste(left_im, (0, 0))
        canvas.paste(right_im, (half_w, 0))
        d = ImageDraw.Draw(canvas)
        d.line([(half_w, 0), (half_w, card_h)], fill=(255, 255, 255), width=2)
        return canvas, "collage", card_h

    if len(resolved) == 1:
        with Image.open(resolved[0]) as src:
            rgb = src.convert("RGB")
            return face_guard.compose_magazine_background(
                rgb,
                card_w=card_w,
                card_h=card_h,
                is_cover_blur_only=force_cover_only,
            )

    return _make_fallback_bg(card_w, card_h, fallback_idx), "fallback", card_h


def _load_slide_background(slide: dict, base_dir: Path, fallback_idx: int = 0) -> Image.Image:
    bg, _, _ = _load_slide_background_with_mode(slide, base_dir, fallback_idx=fallback_idx)
    return bg


def _apply_deepblack_text_fade(canvas: Image.Image, text_top_y: int, photo_bot: int) -> Image.Image:
    """가로 사진이 정사각에 가까워 텍스트가 사진 하단과 겹칠 때만 #0B0C0F 그라데이션을 부드럽게 확장합니다."""
    if text_top_y >= photo_bot:
        return canvas
    w, h = canvas.size
    fade_start = max(0, text_top_y - 95)
    fade_end = min(h, photo_bot)
    span = max(1, fade_end - fade_start)
    strip = Image.new("RGBA", (1, h), (0, 0, 0, 0))
    spx = strip.load()
    for y in range(fade_start, fade_end):
        t = (y - fade_start) / span
        spx[0, y] = (*face_guard.DEEP_BLACK, int(round(248 * (t ** 1.2))))
    for y in range(fade_end, h):
        spx[0, y] = (*face_guard.DEEP_BLACK, 255)
    out = canvas.convert("RGBA")
    out.alpha_composite(strip.resize((w, h), Image.Resampling.NEAREST))
    return out


def _apply_bottom_gradient(img: Image.Image, start_ratio: float = 0.55, max_alpha: int = 242) -> Image.Image:
    """
    하단(기본 y: 55% ~ 100%)에만 부드러운 검은색 선형 그라데이션 적용.
    상단 사진은 원래 색감 그대로 선명하게 살립니다.
    """
    w, h = img.size
    start_y = int(round(h * start_ratio))
    span = max(1, h - start_y)

    strip = Image.new("RGBA", (1, h), (0, 0, 0, 0))
    spx = strip.load()
    for y in range(start_y, h):
        t = (y - start_y) / span
        # 부드러운 ease-in-out 곡선으로 경계선 이질감 제거
        eased = t ** 1.25
        a = int(round(max_alpha * min(1.0, eased)))
        spx[0, y] = (8, 9, 12, a)
    grad = strip.resize((w, h), Image.Resampling.NEAREST)

    base = img.convert("RGBA")
    base.alpha_composite(grad)
    return base


def _apply_subtle_top_scrim(img: Image.Image, height: int = 150, max_alpha: int = 90) -> Image.Image:
    """우측 상단 ©출처 글씨가 밝은 하늘 위에서도 살짝 선명하게 읽히도록 은은한 상단 음영."""
    w, h = img.size
    strip = Image.new("RGBA", (1, h), (0, 0, 0, 0))
    spx = strip.load()
    for y in range(min(height, h)):
        t = 1.0 - (y / max(1, height))
        a = int(round(max_alpha * (t ** 1.6)))
        spx[0, y] = (8, 9, 12, a)
    grad = strip.resize((w, h), Image.Resampling.NEAREST)
    img.alpha_composite(grad)
    return img


def _paste_logo_scaled(canvas: Image.Image, logo_path: Path, target_w: Optional[int] = None, target_h: Optional[int] = None, pos: Tuple[int, int] = (0, 0), opacity: float = 1.0) -> Tuple[int, int]:
    """투명 PNG 로고를 비율 유지하며 붙여넣고 실제 (w, h) 반환."""
    logo = Image.open(logo_path).convert("RGBA")
    lw, lh = logo.size
    if target_h is not None:
        nw = max(1, int(round(lw * (target_h / lh))))
        nh = target_h
    elif target_w is not None:
        nw = target_w
        nh = max(1, int(round(lh * (target_w / lw))))
    else:
        nw, nh = lw, lh
    logo = logo.resize((nw, nh), Image.Resampling.LANCZOS)

    if opacity < 0.999:
        r, g, b, a = logo.split()
        a = a.point(lambda px: int(round(px * opacity)))
        logo = Image.merge("RGBA", (r, g, b, a))

    canvas.alpha_composite(logo, (int(round(pos[0])), int(round(pos[1]))))
    return nw, nh


def _draw_shadow_text(canvas: Image.Image, pos: Tuple[float, float], text: str, font: ImageFont.FreeTypeFont, fill: Tuple[int, int, int, int], shadow_offset: Tuple[int, int] = (0, 4), shadow_blur: int = 8, shadow_alpha: int = 125) -> None:
    """부드러운 그림자가 들어간 선명한 텍스트 출력."""
    x, y = pos
    sh_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh_layer)
    sd.text((x + shadow_offset[0], y + shadow_offset[1]), text, font=font, fill=(0, 0, 0, shadow_alpha))
    if shadow_blur > 0:
        sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(radius=shadow_blur))
    canvas.alpha_composite(sh_layer)
    d = ImageDraw.Draw(canvas)
    d.text((x, y), text, font=font, fill=fill)


def _draw_dotted_line(draw: ImageDraw.ImageDraw, x0: float, x1: float, y: float, step: float = 11.0, radius: float = 1.6, fill: Tuple[int, int, int, int] = SYM_LINE_COL) -> None:
    if x1 <= x0 + step:
        return
    cx = x0
    while cx <= x1:
        draw.ellipse([cx - radius, y - radius, cx + radius, y + radius], fill=fill)
        cx += step


def _draw_symmetry_footer(canvas: Image.Image, monogram_path: Path, left_label: str, right_label: str, center_y: int = 1265, pad_x: int = 70) -> None:
    """
    표지·엔딩 공통 하단 대칭 바 (y: 1265px):
    [좌측 키워드] ············ [monogram_symbol.png] ············ [우측 카테고리]
    """
    draw = ImageDraw.Draw(canvas)
    f_label = _load_pretendard("Regular", 25)

    # 중앙 심볼 로고 배치 (공식 원형 channel_logo.png)
    sym_h = 54
    sw, sh = _paste_logo_scaled(
        canvas,
        monogram_path,
        target_h=sym_h,
        pos=(CARD_W // 2 - sym_h // 2, center_y - sym_h // 2),
        opacity=0.98,
    )
    sym_left = CARD_W / 2 - sw / 2
    sym_right = CARD_W / 2 + sw / 2

    # 좌측 키워드
    l_bbox = draw.textbbox((0, 0), left_label, font=f_label)
    l_w = l_bbox[2] - l_bbox[0]
    l_h = l_bbox[3] - l_bbox[1]
    l_x = pad_x - l_bbox[0]
    l_y = center_y - l_h / 2 - l_bbox[1]
    draw.text((l_x, l_y), left_label, font=f_label, fill=MUTED_WHITE)

    # 우측 카테고리
    r_bbox = draw.textbbox((0, 0), right_label, font=f_label)
    r_w = r_bbox[2] - r_bbox[0]
    r_h = r_bbox[3] - r_bbox[1]
    r_x = (CARD_W - pad_x) - r_w - r_bbox[0]
    r_y = center_y - r_h / 2 - r_bbox[1]
    draw.text((r_x, r_y), right_label, font=f_label, fill=MUTED_WHITE)

    # 양쪽 대칭 점선 (텍스트/로고와 24px 여유)
    gap = 24
    dot_y = center_y + 1
    _draw_dotted_line(draw, pad_x + l_w + gap, sym_left - gap, dot_y, step=10.5, radius=1.5)
    _draw_dotted_line(draw, sym_right + gap, (CARD_W - pad_x) - r_w - gap, dot_y, step=10.5, radius=1.5)


def _wrap_lines(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int, max_lines: Optional[int] = None) -> List[str]:
    lines: List[str] = []
    for raw in text.split("\n"):
        raw = raw.strip()
        if not raw:
            continue
        words = raw.split(" ")
        cur = ""
        for w in words:
            cand = f"{cur} {w}".strip() if cur else w
            if draw.textlength(cand, font=font) <= max_w:
                cur = cand
            else:
                if cur:
                    lines.append(cur)
                # 단일 단어가 너무 길면 글자 단위로 분리
                if draw.textlength(w, font=font) > max_w:
                    chunk = ""
                    for ch in w:
                        if draw.textlength(chunk + ch, font=font) <= max_w:
                            chunk += ch
                        else:
                            if chunk:
                                lines.append(chunk)
                            chunk = ch
                    cur = chunk
                else:
                    cur = w
        if cur:
            lines.append(cur)
    if max_lines is not None and len(lines) > max_lines:
        trimmed = lines[:max_lines]
        last = trimmed[-1].rstrip(" .")
        while last and draw.textlength(last + "…", font=font) > max_w:
            last = last[:-1].rstrip(" .")
        trimmed[-1] = last + "…"
        return trimmed
    return lines


def _resolve_footer_labels(slide: dict, bible: dict, cfg: dict) -> Tuple[str, str]:
    render_cfg = bible.get("render", {})
    left = (
        slide.get("footer_left")
        or render_cfg.get("footer_left")
        or cfg.get("brand_label")
        or cfg.get("default_keyword")
        or "your_brand_name"
    )
    cat_key = str(bible.get("category") or "").lower()
    right = (
        slide.get("footer_right")
        or render_cfg.get("footer_right")
        or CAT_EN_MAP.get(cat_key)
        or cfg.get("default_category_label")
        or "news"
    )
    return str(left).lower(), str(right).lower()


def _format_source_summary(bible: dict, slide: dict) -> str:
    if slide.get("source_summary"):
        return str(slide["source_summary"])
    sources = bible.get("sources") or []
    if not sources:
        return ""
    first_outlet = (sources[0].get("outlet") or "").strip()
    if not first_outlet:
        return ""
    extra = len(sources) - 1
    if extra > 0:
        return f"참고: {first_outlet} 외 {extra}곳 보도"
    return f"참고: {first_outlet} 보도"


def _draw_top_right_credit(canvas: Image.Image, slide: dict) -> None:
    """표지·본문 공통 우측 상단(x: 1020px, y: 45px) 사진 출처 표기 (Pretendard Light + 은은한 그림자)."""
    raw_credit = (
        slide.get("photo_credit")
        or slide.get("photo_outlet")
        or ("AI Editorial" if slide.get("visual_mode") == "ai_editorial" else "")
    )
    if not raw_credit:
        return
    draw = ImageDraw.Draw(canvas)
    credit_text = raw_credit if raw_credit.startswith("©") else f"©{raw_credit}"
    f_credit = _load_pretendard("Light", 24)
    cb = draw.textbbox((0, 0), credit_text, font=f_credit)
    cw = cb[2] - cb[0]
    _draw_shadow_text(
        canvas,
        (1020 - cw - cb[0], 45 - cb[1]),
        credit_text,
        f_credit,
        (255, 255, 255, 225),
        shadow_offset=(0, 2),
        shadow_blur=5,
        shadow_alpha=125,
    )


def _render_cover(
    slide: dict,
    bible: dict,
    base_dir: Path,
    wm_path: Path,
    mg_path: Path,
    cfg: dict,
    card_w: int = CARD_W,
    card_h: int = CARD_H,
) -> Image.Image:
    """1장: 표지 카드 (magazine_cover)."""
    bg, mode, photo_bot = _load_slide_background_with_mode(
        slide, base_dir, fallback_idx=0, card_w=card_w, card_h=card_h
    )
    if mode == "top_bleed":
        canvas = bg.convert("RGBA")
    else:
        canvas = _apply_bottom_gradient(bg, start_ratio=0.55, max_alpha=235)
    canvas = _apply_subtle_top_scrim(canvas, height=130, max_alpha=95)
    draw = ImageDraw.Draw(canvas)

    pad_x = 70
    max_w = card_w - pad_x * 2

    # 우측 상단 사진 출처 표기 (예: ©사진 MBN, ©AI Editorial)
    _draw_top_right_credit(canvas, slide)

    # 제목 (Pretendard ExtraBold, 줄간격 1.25 — 끝 잘림 방지 단계적 축소)
    title_text = _strip_markup(slide.get("headline") or bible.get("title") or "")
    base_sz = 64 if card_h == 1080 else 74
    f_title = _load_pretendard("ExtraBold", base_sz)
    lines = _wrap_lines(draw, title_text, f_title, max_w, max_lines=2)
    for sz in (58, 52, 46):
        if lines and lines[-1].endswith("…"):
            f_title = _load_pretendard("ExtraBold", sz)
            lines = _wrap_lines(draw, title_text, f_title, max_w, max_lines=3 if sz <= 52 else 2)

    line_step = int(round(f_title.size * 1.25))
    title_block_h = len(lines) * line_step - (line_step - f_title.size)

    footer_y = (card_h - 68) if card_h == 1080 else 1265
    title_bottom = footer_y - 78
    title_top = title_bottom - title_block_h
    if mode == "top_bleed":
        canvas = _apply_deepblack_text_fade(canvas, title_top, photo_bot)

    # 그림자 있는 굵은 흰색 제목 출력
    cy = title_top
    for ln in lines:
        _draw_shadow_text(canvas, (pad_x, cy), ln, f_title, WHITE, shadow_offset=(0, 4), shadow_blur=10, shadow_alpha=135)
        cy += line_step

    # 맨 아래 대칭 바
    left_label, right_label = _resolve_footer_labels(slide, bible, cfg)
    _draw_symmetry_footer(canvas, mg_path, left_label, right_label, center_y=footer_y, pad_x=pad_x)

    return canvas.convert("RGB")


def _render_body(
    slide: dict,
    bible: dict,
    base_dir: Path,
    mg_path: Path,
    idx: int,
    card_w: int = CARD_W,
    card_h: int = CARD_H,
) -> Image.Image:
    """중간 본문 카드 (magazine_body)."""
    bg, mode, photo_bot = _load_slide_background_with_mode(
        slide, base_dir, fallback_idx=idx, card_w=card_w, card_h=card_h
    )
    if mode == "top_bleed":
        canvas = bg.convert("RGBA")
    else:
        canvas = _apply_bottom_gradient(bg, start_ratio=0.55, max_alpha=235)
    canvas = _apply_subtle_top_scrim(canvas, height=130, max_alpha=85)
    draw = ImageDraw.Draw(canvas)

    # 우측 상단(x: 1020px, y: 45px, 우측 정렬) ©출처명
    _draw_top_right_credit(canvas, slide)

    pad_x = 75
    max_w = card_w - pad_x * 2

    # 제목(Pretendard Bold 44px) + 본문(Pretendard Light 30px)
    # subtext가 비어 있고 headline에 줄바꿈이나 2문장 이상이 들어온 경우 자동으로 제목/본문 분리 (글자 잘림 방지)
    raw_hl = _strip_markup(slide.get("headline") or "").strip()
    raw_sub = _strip_markup(slide.get("subtext") or "").strip()
    if not raw_sub and "\n" in raw_hl:
        parts = [p.strip() for p in raw_hl.split("\n") if p.strip()]
        if len(parts) >= 2:
            raw_hl = parts[0]
            raw_sub = " ".join(parts[1:])
    elif not raw_sub and len(raw_hl) > 36 and ". " in raw_hl:
        first_s, rest_s = raw_hl.split(". ", 1)
        if rest_s.strip():
            raw_hl = first_s.strip() + "."
            raw_sub = rest_s.strip()

    title_text = " ".join(raw_hl.split())
    meta_text = " ".join(_strip_markup(slide.get("hero_stat") or slide.get("kicker") or slide.get("date_label") or "").split())

    f_title = _load_pretendard("Bold", 38 if card_h == 1080 else 44)
    f_meta = _load_pretendard("SemiBold", 24 if card_h == 1080 else 26)
    f_body = _load_pretendard("Light", 27 if card_h == 1080 else 30)

    # 본문 (최대 4줄까지 허용해 잘림 방지, 넘치면 축소)
    body_text = " ".join(raw_sub.split())
    body_lines = _wrap_lines(draw, body_text, f_body, max_w, max_lines=4) if body_text else []
    if body_lines and body_lines[-1].endswith("…"):
        f_body = _load_pretendard("Light", 24 if card_h == 1080 else 27)
        body_lines = _wrap_lines(draw, body_text, f_body, max_w, max_lines=4)
    body_step = int(round(f_body.size * 1.44))
    body_block_h = len(body_lines) * body_step - (body_step - f_body.size) if body_lines else 0

    # 제목 자동 줄바꿈 (넘치면 단계적 축소해 끝 잘림 방지)
    title_lines = _wrap_lines(draw, title_text, f_title, max_w, max_lines=2)
    if title_lines and title_lines[-1].endswith("…"):
        f_title = _load_pretendard("Bold", 34 if card_h == 1080 else 38)
        title_lines = _wrap_lines(draw, title_text, f_title, max_w, max_lines=3)
    if title_lines and title_lines[-1].endswith("…"):
        f_title = _load_pretendard("Bold", 30 if card_h == 1080 else 34)
        title_lines = _wrap_lines(draw, title_text, f_title, max_w, max_lines=4)
    title_step = int(round(f_title.size * 1.26))
    title_block_h = len(title_lines) * title_step - (title_step - f_title.size) if title_lines else 0

    # 하단 중앙 심볼 위로 충분한 여백 확보
    mini_y = (card_h - 46) if card_h == 1080 else 1295
    body_bottom = mini_y - 68
    body_top = body_bottom - body_block_h
    title_y = (body_top - 18 - title_block_h) if body_lines else (body_bottom - title_block_h - 10)
    if mode == "top_bleed":
        canvas = _apply_deepblack_text_fade(canvas, title_y, photo_bot)

    # 제목 출력 (1~2줄 안전 출력)
    ty = title_y
    for tln in title_lines:
        _draw_shadow_text(canvas, (pad_x, ty), tln, f_title, WHITE, shadow_offset=(0, 3), shadow_blur=7, shadow_alpha=120)
        ty += title_step

    # 1줄 제목일 때만 같은 줄 오른쪽에 날짜/핵심 수치 나란히 배치 (baseline 맞춤)
    if meta_text and len(title_lines) == 1:
        tw = draw.textlength(title_lines[0], font=f_title)
        meta_x = pad_x + tw + 18
        meta_y = title_y + (f_title.size - 26) - 2
        if meta_x + draw.textlength(meta_text, font=f_meta) <= CARD_W - pad_x:
            _draw_shadow_text(
                canvas,
                (meta_x, meta_y),
                meta_text,
                f_meta,
                META_WHITE,
                shadow_offset=(0, 2),
                shadow_blur=5,
                shadow_alpha=110,
            )

    # 본문 3줄 출력
    cy = body_top
    for ln in body_lines:
        _draw_shadow_text(canvas, (pad_x, cy), ln, f_body, BODY_COL, shadow_offset=(0, 2), shadow_blur=5, shadow_alpha=105)
        cy += body_step

    # 맨 아래 정중앙 공식 원형 심볼 로고
    mini_h = 44
    _paste_logo_scaled(
        canvas,
        mg_path,
        target_h=mini_h,
        pos=(card_w // 2 - mini_h // 2, mini_y - mini_h // 2),
        opacity=0.95,
    )

    return canvas.convert("RGB")


def _draw_cursor_arrow(canvas: Image.Image, tip_x: int, tip_y: int, size: int = 38) -> None:
    """4배 슈퍼샘플링으로 부드럽고 또렷한 흰색 마우스 커서 화살표 아이콘을 그립니다."""
    sc = 4
    w = int(size * sc)
    h = int(size * sc * 1.15)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    # 깔끔한 화살표 커서 폴리곤 (정규화 좌표)
    pts = [
        (0.10 * w, 0.06 * h),
        (0.10 * w, 0.80 * h),
        (0.32 * w, 0.62 * h),
        (0.46 * w, 0.90 * h),
        (0.60 * w, 0.84 * h),
        (0.46 * w, 0.56 * h),
        (0.76 * w, 0.56 * h),
    ]
    # 은은한 그림자
    sh_pts = [(px + 2 * sc, py + 2 * sc) for px, py in pts]
    d.polygon(sh_pts, fill=(0, 0, 0, 95))
    # 얇은 어두운 외곽선 + 흰색 채우기
    d.polygon(pts, fill=(255, 255, 255, 255), outline=(28, 32, 42, 230))
    d.line(pts + [pts[0]], fill=(28, 32, 42, 230), width=max(2, int(1.6 * sc)))
    small = im.resize((size, int(round(size * 1.15))), Image.Resampling.LANCZOS)
    canvas.alpha_composite(small, (tip_x, tip_y))


def _render_ending(
    slide: dict,
    bible: dict,
    base_dir: Path,
    wm_path: Path,
    mg_path: Path,
    cfg: dict,
    card_w: int = CARD_W,
    card_h: int = CARD_H,
) -> Image.Image:
    """마지막 장: 45% 반투명 실루엣 배경 + 중앙 하얀 테두리 투명 팔로우 박스 엔딩 카드."""
    # 1. 표지(1장) 배경 사진에 약한 가우시안 블러(radius=4) + 약 45% 어두운 오버레이만 적용
    cover_slide = next((s for s in bible.get("slides", []) if s.get("index") == 1), None)
    bg_source = cover_slide if (cover_slide and not slide.get("image_path") and not slide.get("image_paths")) else slide
    bg, _, _ = _load_slide_background_with_mode(
        bg_source, base_dir, fallback_idx=0, force_cover_only=True, card_w=card_w, card_h=card_h
    )
    bg = bg.filter(ImageFilter.GaussianBlur(radius=4))
    canvas = bg.convert("RGBA")
    tint = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 115))  # ~45% opacity
    canvas.alpha_composite(tint)

    draw = ImageDraw.Draw(canvas)

    # 2. 상단 마무리 문구 (y: 360 ~ 470px, 중앙 정렬, Pretendard 흰색 + 은은한 그림자)
    lead_text = _strip_markup(slide.get("ending_lead") or "").strip()
    if not lead_text:
        cat_key = str(bible.get("category") or "").lower()
        lead_text = {
            "entertainment": "새로운 소식",
            "sports": "뜨거운 현장 소식",
            "economy": "오늘의 핵심 이슈",
            "politics": "오늘의 핵심 이슈",
            "society": "오늘의 핵심 이슈",
            "culture": "영감이 되는 이야기",
        }.get(cat_key, "새로운 소식")
    prof = load_local_profile()
    channel_ko = prof.get("channel_name_ko") or cfg.get("channel_name_ko") or "내 채널"
    brand_ko_line = f"'{channel_ko}'과 함께 만나보세요."

    is_sq = (card_h == 1080)
    lead_y = 250 if is_sq else 368
    main_y = 304 if is_sq else 424
    f_lead = _load_pretendard("Regular", 34 if is_sq else 36)
    f_main = _load_pretendard("Bold", 40 if is_sq else 44)
    lw1 = draw.textlength(lead_text, font=f_lead)
    _draw_shadow_text(canvas, ((card_w - lw1) / 2, lead_y), lead_text, f_lead, WHITE, shadow_offset=(0, 3), shadow_blur=8, shadow_alpha=125)
    lw2 = draw.textlength(brand_ko_line, font=f_main)
    _draw_shadow_text(canvas, ((card_w - lw2) / 2, main_y), brand_ko_line, f_main, WHITE, shadow_offset=(0, 3), shadow_blur=10, shadow_alpha=135)

    # 3. 중앙 하얀 테두리 투명 팔로우 박스 (540x104px, 모서리 반지름 14px, 투명 바탕 + 흰색 테두리)
    rect_w, rect_h = 540, 104
    rect_x = (card_w - rect_w) // 2
    rect_y = 445 if is_sq else 578
    rect_r = 14

    if canvas.mode != "RGBA":
        canvas = canvas.convert("RGBA")
    box_layer = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    bd = ImageDraw.Draw(box_layer)
    bd.rounded_rectangle(
        [rect_x, rect_y, rect_x + rect_w, rect_y + rect_h],
        radius=rect_r,
        fill=(0, 0, 0, 0),
        outline=(255, 255, 255, 240),
        width=2,
    )
    canvas.alpha_composite(box_layer)
    draw = ImageDraw.Draw(canvas)

    # 왼쪽: 속이 투명한 흰색 라인 로고 channel_logo.png (58x58px)
    logo_sz = 58
    logo_x = rect_x + 26
    logo_y = rect_y + (rect_h - logo_sz) // 2
    _paste_logo_scaled(canvas, mg_path, target_h=logo_sz, pos=(logo_x, logo_y), opacity=1.0)

    # 공통 폰트: daytripper_mag 와 팔로우 모두 Pretendard Bold 30px 통일
    f_badge_bold = _load_pretendard("Bold", 30)

    # 오른쪽: 파란색(#4A6CF7) 사각 버튼 (122x52px, radius 11px) + 흰색 Bold(30px) 팔로우
    btn_w, btn_h = 122, 52
    btn_x = rect_x + rect_w - btn_w - 24
    btn_y = rect_y + (rect_h - btn_h) // 2
    draw.rounded_rectangle([btn_x, btn_y, btn_x + btn_w, btn_y + btn_h], radius=11, fill=(74, 108, 247, 255))

    follow_txt = "팔로우"
    fb = draw.textbbox((0, 0), follow_txt, font=f_badge_bold)
    fw = fb[2] - fb[0]
    fh = fb[3] - fb[1]
    draw.text((btn_x + (btn_w - fw) / 2 - fb[0], btn_y + (btn_h - fh) / 2 - fb[1]), follow_txt, font=f_badge_bold, fill=(255, 255, 255, 255))

    # 가운데: 채널 브랜드명 (흰색 #FFFFFF, Pretendard Bold 30px) — 투명 박스 위 선명한 가독성
    handle_txt = (
        prof.get("brand_label")
        or prof.get("channel_handle", "").lstrip("@")
        or "your_brand_name"
    )
    hb = draw.textbbox((0, 0), handle_txt, font=f_badge_bold)
    hw = hb[2] - hb[0]
    hh = hb[3] - hb[1]
    mid_left = logo_x + logo_sz + 14
    mid_right = btn_x - 14
    hx = mid_left + ((mid_right - mid_left) - hw) / 2 - hb[0]
    hy = rect_y + (rect_h - hh) / 2 - hb[1]
    _draw_shadow_text(canvas, (hx, hy), handle_txt, f_badge_bold, WHITE, shadow_offset=(0, 2), shadow_blur=4, shadow_alpha=110)

    # 버튼 오른쪽 아래 모서리에 작은 마우스 커서 화살표 아이콘
    _draw_cursor_arrow(canvas, btn_x + btn_w - 16, btn_y + btn_h - 11, size=32)

    # 4. 배지 아래 문구 (중앙 정렬, Pretendard Medium 30px)
    cta_y = 610 if is_sq else 755
    src_y = 665 if is_sq else 815
    bot_y = 975 if is_sq else 1230

    cta_sub = "- 실시간 소식 받아보기 -"
    f_cta = _load_pretendard("Medium", 30)
    cw = draw.textlength(cta_sub, font=f_cta)
    _draw_shadow_text(canvas, ((card_w - cw) / 2, cta_y), cta_sub, f_cta, WHITE, shadow_offset=(0, 2), shadow_blur=6, shadow_alpha=120)

    # 그 아래 연한 회백색(22px) 기사 출처 요약
    source_summary = _format_source_summary(bible, slide)
    if source_summary:
        f_src = _load_pretendard("Light", 22)
        sw = draw.textlength(source_summary, font=f_src)
        _draw_shadow_text(canvas, ((card_w - sw) / 2, src_y), source_summary, f_src, (230, 232, 238, 215), shadow_offset=(0, 1), shadow_blur=4, shadow_alpha=100)

    # 5. 맨 아래 중앙 로고 (안쪽 투명 흰색 라인 로고, 반투명 65%, 64x64px)
    bot_sz = 64
    _paste_logo_scaled(
        canvas,
        mg_path,
        target_h=bot_sz,
        pos=((card_w - bot_sz) // 2, bot_y - bot_sz // 2),
        opacity=0.65,
    )

    return canvas.convert("RGB")


def render_magazine_fullbleed_slide(
    slide: dict,
    bible: dict,
    total_slides: int,
    base_dir: Path,
) -> Image.Image:
    """
    magazine_fullbleed 테마의 슬라이드 1장을 렌더링합니다.
    layout 지정값이 없어도 index와 total_slides에 따라 자동으로
    1장=magazine_cover, 마지막 장(2장 이상)=magazine_ending, 중간=magazine_body로 결정합니다.
    """
    cfg = logo_generator.load_channel_config()
    render_cfg = bible.get("render", {})
    wm_path, mg_path = logo_generator.ensure_logos(
        wordmark_left=(
            "" if render_cfg.get("wordmark_left", "").strip().lower() in ("", "news")
            else render_cfg.get("wordmark_left", "")
        ),
        wordmark_right=(
            "" if render_cfg.get("wordmark_right", "").strip().lower() in ("", "brief")
            else render_cfg.get("wordmark_right", "")
        ),
        initials=(
            "" if render_cfg.get("initials", "").strip().upper() in ("", "NB")
            else render_cfg.get("initials", "")
        ),
    )

    idx = int(slide.get("index", 1))

    # 1~9장 어떤 장수·구버전 layout 이름이 들어와도 항상 [표지 + 본문들 + 엔딩] 구조 강제
    if idx == 1:
        layout = "magazine_cover"
    elif total_slides >= 2 and idx == total_slides:
        layout = "magazine_ending"
    else:
        layout = "magazine_body"

    card_w, card_h = face_guard.determine_carousel_canvas_size(bible, base_dir)

    if layout == "magazine_cover":
        return _render_cover(slide, bible, base_dir, wm_path, mg_path, cfg, card_w=card_w, card_h=card_h)
    if layout == "magazine_ending":
        return _render_ending(slide, bible, base_dir, wm_path, mg_path, cfg, card_w=card_w, card_h=card_h)
    return _render_body(slide, bible, base_dir, mg_path, idx, card_w=card_w, card_h=card_h)
