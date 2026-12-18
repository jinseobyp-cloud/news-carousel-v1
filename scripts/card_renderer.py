#!/usr/bin/env python3
"""
card_renderer.py — news-carousel-v1 순수 Python 카드뉴스 렌더러
Pillow(PIL) + fontTools만 사용하여 1080x1350(4:5) 카드뉴스 및 1080x1920(9:16) 릴스 커버를 생성한다.
기존 artwork-shorts-v6.2와 완전히 독립된 새 코드입니다.
"""

import argparse
import json
import math
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFilter, ImageFont
import face_guard
from profile_loader import get_profile_logo_path, load_local_profile

CARD_W, CARD_H = 1080, 1350
REELS_W, REELS_H = 1080, 1920
DEFAULT_OUTPUT_ROOT = Path(r"E:\인스타 카드뉴스\완성본")

# 강조 색상 팔레트
HIGHLIGHT_COLORS = {
    "g": (255, 201, 71, 255),   # 골드 #FFC947
    "r": (255, 107, 99, 255),   # 레드 #FF6B63
    "b": (126, 200, 255, 255),  # 블루 #7EC8FF
}
WHITE = (248, 249, 251, 255)
MUTED_LIGHT = (205, 212, 224, 255)
DARK_TEXT = (26, 28, 34, 255)
MUTED_DARK = (92, 96, 108, 255)

THEMES = {
    "dark": {"top": (18, 20, 26), "bot": (10, 11, 15), "accent": (255, 201, 71), "light_bg": False},
    "navy": {"top": (18, 34, 62), "bot": (10, 18, 34), "accent": (126, 200, 255), "light_bg": False},
    "warm_paper": {"top": (247, 243, 234), "bot": (235, 228, 214), "accent": (186, 128, 42), "light_bg": True},
    "crimson_accent": {"top": (98, 22, 26), "bot": (44, 12, 16), "accent": (255, 201, 71), "light_bg": False},
}

CATEGORY_KO = {
    "politics": "정치",
    "economy": "경제",
    "culture": "문화",
    "entertainment": "연예",
    "variety": "예능",
    "sports": "스포츠",
}


def safe_copy(src: Path, dst: Path) -> Path:
    """OneDrive/Windows 파일 잠금 오류를 방지하는 안전 복사."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    shutil.copy2(src, tmp)
    try:
        os.replace(tmp, dst)
    except PermissionError:
        try:
            shutil.copy2(src, dst)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
    return dst


def save_jpg_safe(img: Image.Image, dst: Path, quality: int = 94, exif_dt=None) -> Path:
    """임시 파일에 먼저 저장한 뒤 안전하게 교체. exif_dt가 주어지면 EXIF 촬영 일시 및 파일 시간도 동시 주입."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    save_kwargs = {"quality": quality, "subsampling": 0}
    if exif_dt is not None:
        from exif_utils import build_exif_bytes, set_file_mtime
        save_kwargs["exif"] = build_exif_bytes(exif_dt)
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False, dir=str(dst.parent)) as tf:
        tmp_path = Path(tf.name)
    try:
        img.convert("RGB").save(tmp_path, "JPEG", **save_kwargs)
        safe_copy(tmp_path, dst)
        if exif_dt is not None:
            set_file_mtime(dst, exif_dt)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
    return dst


def _font_has_hangul(font_path: Path) -> bool:
    try:
        tt = TTFont(str(font_path), fontNumber=0)
        cmap = tt.getBestCmap() or {}
        tt.close()
        return all(ord(ch) in cmap for ch in ("가", "나", "다", "경", "제"))
    except Exception:
        return False


def detect_korean_fonts() -> Tuple[Path, Path]:
    """PC에 설치된 Pretendard / NotoSansKR / 맑은 고딕 / 나눔명조를 자동 탐지."""
    candidates_bold = [
        Path(r"C:\Windows\Fonts\Pretendard-Bold.ttf"),
        Path(r"C:\Windows\Fonts\Pretendard-SemiBold.ttf"),
        Path(r"C:\Windows\Fonts\malgunbd.ttf"),
        Path(r"C:\Windows\Fonts\NotoSansKR-VF.ttf"),
        Path(r"C:\Windows\Fonts\NanumGothicBold.ttf"),
        Path(r"C:\Windows\Fonts\NanumMyeongjoBold.ttf"),
        Path(r"C:\Windows\Fonts\malgun.ttf"),
    ]
    candidates_reg = [
        Path(r"C:\Windows\Fonts\Pretendard-Medium.ttf"),
        Path(r"C:\Windows\Fonts\Pretendard-Regular.ttf"),
        Path(r"C:\Windows\Fonts\malgun.ttf"),
        Path(r"C:\Windows\Fonts\NotoSansKR-VF.ttf"),
        Path(r"C:\Windows\Fonts\NanumGothic.ttf"),
        Path(r"C:\Windows\Fonts\batang.ttc"),
    ]
    bold_font = next((p for p in candidates_bold if p.exists() and _font_has_hangul(p)), None)
    reg_font = next((p for p in candidates_reg if p.exists() and _font_has_hangul(p)), None)
    if not bold_font or not reg_font:
        raise RuntimeError("사용 가능한 한글 글꼴(맑은 고딕/Pretendard 등)을 찾지 못했습니다.")
    return bold_font, reg_font


def make_gradient_bg(w: int, h: int, top: Tuple[int, int, int], bot: Tuple[int, int, int]) -> Image.Image:
    """부드러운 세로 그라데이션 + 은은한 중앙 광원 배경 생성."""
    sw, sh = 180, max(180, int(round(180 * h / w)))
    im = Image.new("RGB", (sw, sh))
    px = im.load()
    cx, cy = sw * 0.5, sh * 0.36
    for y in range(sh):
        t = y / max(1, sh - 1)
        br = top[0] + (bot[0] - top[0]) * t
        bg = top[1] + (bot[1] - top[1]) * t
        bb = top[2] + (bot[2] - top[2]) * t
        for x in range(sw):
            dx = (x - cx) / (sw * 0.72)
            dy = (y - cy) / (sh * 0.58)
            glow = max(0.0, 1.0 - (dx * dx + dy * dy)) ** 1.8 * 24.0
            px[x, y] = (
                min(255, int(round(br + glow))),
                min(255, int(round(bg + glow))),
                min(255, int(round(bb + glow * 1.1))),
            )
    return im.resize((w, h), Image.Resampling.BICUBIC)


def is_reddish_region(img: Image.Image, box: Tuple[int, int, int, int]) -> bool:
    """텍스트 배경 영역이 붉은 계열인지 자동 판별 (붉은 배경이면 레드 강조를 골드로 자동 전환)."""
    crop = img.crop(box).resize((40, 40)).convert("RGB")
    pixels = list(crop.getdata())
    avg_r = sum(p[0] for p in pixels) / len(pixels)
    avg_g = sum(p[1] for p in pixels) / len(pixels)
    avg_b = sum(p[2] for p in pixels) / len(pixels)
    return avg_r >= 78 and (avg_r - avg_g) >= 28 and (avg_r - avg_b) >= 26


def is_bright_or_busy(img: Image.Image, box: Tuple[int, int, int, int]) -> bool:
    """하단 배경이 밝거나 복잡한지 판별하여 bottom_scrim 자동 적용 여부 결정."""
    crop = img.crop(box).resize((60, 40)).convert("RGB")
    pixels = list(crop.getdata())
    lums = [0.299 * r + 0.587 * g + 0.114 * b for r, g, b in pixels]
    mean_lum = sum(lums) / len(lums)
    var_lum = sum((l - mean_lum) ** 2 for l in lums) / len(lums)
    return mean_lum >= 82 or math.sqrt(var_lum) >= 34


def apply_bottom_scrim(img: Image.Image, start_ratio: float = 0.44, max_alpha: int = 215) -> Image.Image:
    """경계선 없는 부드러운 하단 암부 그라데이션(bottom_scrim) 합성."""
    w, h = img.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    px = overlay.load()
    start_y = int(h * start_ratio)
    span = max(1, h - start_y)
    for y in range(start_y, h):
        t = (y - start_y) / span
        a = int(round(max_alpha * (t ** 1.45)))
        for x in range(w):
            px[x, y] = (8, 10, 14, a)
    out = img.convert("RGBA")
    out.alpha_composite(overlay)
    return out.convert("RGB")


def parse_highlight_tokens(text: str, red_safe_to_gold: bool = False) -> List[Tuple[str, str]]:
    """
    {단어}, {g:단어}, {r:단어}, {b:단어} 문법을 (단어, 색상코드) 리스트로 파싱.
    공백 기준으로 단어 단위 유지하여 줄바꿈 시에도 색상이 깨지지 않도록 보장.
    """
    segs: List[Tuple[str, str]] = []
    pos = 0
    for m in re.finditer(r"\{(?:([rgb]):)?([^}]+)\}", text):
        if m.start() > pos:
            segs.append((text[pos:m.start()], "base"))
        tag = (m.group(1) or "g").lower()
        if tag == "r" and red_safe_to_gold:
            tag = "g"
        segs.append((m.group(2), tag))
        pos = m.end()
    if pos < len(text):
        segs.append((text[pos:], "base"))
    return segs


def wrap_colored_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_w: int,
    red_safe_to_gold: bool = False,
) -> List[List[Tuple[str, str]]]:
    """강조 색상을 유지한 채 공백/음절 단위로 줄바꿈 수행."""
    raw_lines = text.split("\n")
    out_lines: List[List[Tuple[str, str]]] = []
    for raw in raw_lines:
        segs = parse_highlight_tokens(raw, red_safe_to_gold=red_safe_to_gold)
        # (chunk_text, color_key) 토큰으로 분해
        tokens: List[Tuple[str, str]] = []
        for s_txt, c_key in segs:
            parts = re.split(r"(\s+)", s_txt)
            for p in parts:
                if p:
                    tokens.append((p, c_key))
        cur: List[Tuple[str, str]] = []
        cur_w = 0.0
        for tok, ck in tokens:
            tw = draw.textlength(tok, font=font)
            if tok.isspace() and not cur:
                continue
            if cur and (cur_w + tw) > max_w and not tok.isspace():
                # 줄 끝 공백 제거
                while cur and cur[-1][0].isspace():
                    cur.pop()
                out_lines.append(cur)
                cur = [(tok, ck)]
                cur_w = tw
            else:
                cur.append((tok, ck))
                cur_w += tw
        while cur and cur[-1][0].isspace():
            cur.pop()
        if cur:
            out_lines.append(cur)
    return out_lines


def draw_colored_lines(
    draw: ImageDraw.ImageDraw,
    lines: List[List[Tuple[str, str]]],
    x: int,
    y: int,
    font: ImageFont.FreeTypeFont,
    line_gap: int,
    base_color: Tuple[int, int, int, int],
    light_bg: bool = False,
    center_w: Optional[int] = None,
) -> int:
    """강조 색상이 보존된 줄들을 출력하고 마지막 y 좌표를 반환."""
    cur_y = y
    for line in lines:
        full_txt = "".join(t for t, _ in line)
        lw = draw.textlength(full_txt, font=font)
        cur_x = (x + (center_w - lw) * 0.5) if center_w is not None else float(x)
        for chunk, ck in line:
            if ck == "base":
                col = base_color
            else:
                col = HIGHLIGHT_COLORS.get(ck, HIGHLIGHT_COLORS["g"])
                if light_bg and ck == "g":
                    col = (178, 118, 22, 255)  # 밝은 웜페이퍼용 딥 골드
                elif light_bg and ck == "b":
                    col = (34, 102, 178, 255)
                elif light_bg and ck == "r":
                    col = (196, 56, 48, 255)
            draw.text((cur_x, cur_y), chunk, font=font, fill=col)
            cur_x += draw.textlength(chunk, font=font)
        cur_y += font.size + line_gap
    return cur_y


def draw_swipe_arrow(draw: ImageDraw.ImageDraw, w: int, h: int, light_bg: bool = False) -> None:
    """우측 하단 스와이프 화살표(→) — 1~(N-1)장에만 표시."""
    cx, cy = w - 92, h - 86
    r = 32
    bg = (24, 28, 36, 40) if light_bg else (255, 255, 255, 46)
    border = (26, 28, 34, 130) if light_bg else (255, 255, 255, 165)
    fg = (26, 28, 34, 235) if light_bg else (255, 255, 255, 245)
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=bg, outline=border, width=2)
    draw.line([(cx - 12, cy), (cx + 12, cy)], fill=fg, width=3)
    draw.line([(cx + 4, cy - 9), (cx + 13, cy), (cx + 4, cy + 9)], fill=fg, width=3)


def fit_cover(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    iw, ih = img.size
    scale = max(target_w / iw, target_h / ih)
    nw, nh = int(round(iw * scale)), int(round(ih * scale))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    ox = (nw - target_w) // 2
    oy = (nh - target_h) // 2
    return resized.crop((ox, oy, ox + target_w, oy + target_h))


def render_ai_abstract_editorial(w: int, h: int, theme_name: str, seed_idx: int) -> Image.Image:
    """외부 이미지 파일이 아직 없는 ai_editorial 테스트 시 고급 기하 에디토리얼 배경 생성."""
    th = THEMES.get(theme_name, THEMES["navy"])
    canvas = make_gradient_bg(w, h, th["top"], th["bot"]).convert("RGBA")
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    acc = th["accent"]
    # 은은한 에디토리얼 아크 & 그리드 라인
    for k in range(1, 5):
        r = 160 + k * 95 + (seed_idx * 17) % 40
        cx, cy = int(w * 0.72), int(h * 0.28)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(acc[0], acc[1], acc[2], max(14, 52 - k * 9)), width=2)
    for gx in range(120, w, 160):
        d.line([(gx, 0), (gx, int(h * 0.70))], fill=(255, 255, 255, 10), width=1)
    # 상승/파동 라인 모티브
    pts = []
    for i in range(0, 13):
        px = int(w * (0.08 + i * 0.07))
        py = int(h * (0.44 - 0.015 * i + 0.025 * math.sin(i * 0.9 + seed_idx)))
        pts.append((px, py))
    d.line(pts, fill=(acc[0], acc[1], acc[2], 140), width=4)
    for px, py in pts[-3:]:
        d.ellipse([px - 7, py - 7, px + 7, py + 7], fill=(acc[0], acc[1], acc[2], 220))
    ov = ov.filter(ImageFilter.GaussianBlur(radius=0.6))
    canvas.alpha_composite(ov)
    return canvas.convert("RGB")


def _paste_channel_logo(canvas: Image.Image, size: int, pos: Tuple[int, int], opacity: float = 1.0) -> bool:
    """local_profile/channel_logo.png 공식 원형 로고를 투명 배경 그대로 합성합니다."""
    logo_path = get_profile_logo_path(dark=False)
    if logo_path is None or not logo_path.exists():
        return False
    logo = Image.open(logo_path).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    if opacity < 0.999:
        r, g, b, a = logo.split()
        a = a.point(lambda px: int(round(px * opacity)))
        logo = Image.merge("RGBA", (r, g, b, a))
    base = canvas.convert("RGBA")
    base.alpha_composite(logo, (int(round(pos[0])), int(round(pos[1]))))
    canvas.paste(base.convert(canvas.mode))
    return True


def render_slide(
    slide: dict,
    bible: dict,
    total_slides: int,
    bold_font_path: Path,
    reg_font_path: Path,
    canvas_size: Tuple[int, int] = (CARD_W, CARD_H),
    bible_dir: Optional[Path] = None,
    reels_mode: bool = False,
) -> Image.Image:
    w, h = canvas_size
    mode = slide["visual_mode"]
    theme_name = slide.get("theme") or ("navy" if slide["index"] == 1 else "dark")
    th = THEMES.get(theme_name, THEMES["dark"])
    light_bg = th["light_bg"] and mode == "typo_data_card"

    # 1. 배경 생성
    img_path_raw = slide.get("image_path")
    if mode in ("ai_editorial", "verified_public") and img_path_raw:
        p = Path(img_path_raw)
        if not p.is_absolute() and bible_dir is not None:
            p = bible_dir / p
        if p.exists():
            canvas = face_guard.render_face_aware_cover(Image.open(p).convert("RGB"), card_w=w, card_h=h)
        elif mode == "ai_editorial":
            canvas = render_ai_abstract_editorial(w, h, theme_name, slide["index"])
        else:
            raise FileNotFoundError(f"verified_public 이미지 파일을 찾을 수 없습니다: {p}")
    elif mode == "ai_editorial":
        canvas = render_ai_abstract_editorial(w, h, theme_name, slide["index"])
    else:
        canvas = make_gradient_bg(w, h, th["top"], th["bot"])

    # 2. 붉은 배경 감지 (어두운 그라데이션 적용 전에 원본 배경으로 판정!)
    red_bg = (theme_name == "crimson_accent") or is_reddish_region(canvas, (60, int(h * 0.45), w - 60, h - 120))

    # 3. 가독성 자동 보호 (하단 그라데이션 bottom_scrim)
    use_scrim = bible.get("render", {}).get("bottom_scrim", True)
    if use_scrim and (mode != "typo_data_card" or is_bright_or_busy(canvas, (0, int(h * 0.55), w, h))):
        if not light_bg:
            canvas = apply_bottom_scrim(canvas, start_ratio=0.40, max_alpha=215)

    draw = ImageDraw.Draw(canvas, "RGBA")
    pad_x = 84
    max_text_w = w - pad_x * 2

    # 4. 상단 좌측 카테고리 배지 (좌측 상단 로고 미표시, 우측 상단 페이지 번호 배지 1/8도 미표시)
    cat_label = CATEGORY_KO.get(bible.get("category", "economy"), "뉴스")
    kicker = slide.get("kicker") or cat_label
    f_kicker = ImageFont.truetype(str(bold_font_path), 28)
    top_y = 140 if reels_mode else 78
    badge_x = pad_x
    acc = th["accent"]
    badge_txt = f"{cat_label}  ·  {kicker}" if kicker != cat_label else cat_label
    btw = draw.textlength(badge_txt, font=f_kicker)
    pill_fill = (26, 28, 34, 24) if light_bg else (255, 255, 255, 28)
    pill_text = (26, 28, 34, 235) if light_bg else (acc[0], acc[1], acc[2], 255)
    draw.rounded_rectangle([badge_x, top_y, badge_x + btw + 38, top_y + 52], radius=26, fill=pill_fill, outline=(acc[0], acc[1], acc[2], 140), width=1)
    draw.text((badge_x + 19, top_y + 10), badge_txt, font=f_kicker, fill=pill_text)

    base_col = DARK_TEXT if light_bg else WHITE
    sub_col = MUTED_DARK if light_bg else MUTED_LIGHT

    # 5. 콘텐츠 레이아웃
    if mode == "typo_data_card" and (slide.get("hero_stat") or slide.get("quote_text")):
        # 데이터/인용구 카드
        if slide.get("hero_stat"):
            f_stat = ImageFont.truetype(str(bold_font_path), 148)
            f_lbl = ImageFont.truetype(str(bold_font_path), 36)
            stat = slide["hero_stat"]
            sw = draw.textlength(stat, font=f_stat)
            sy = int(h * 0.25)
            stat_col = (178, 118, 22, 255) if light_bg else (acc[0], acc[1], acc[2], 255)
            draw.text(((w - sw) * 0.5, sy), stat, font=f_stat, fill=stat_col)
            if slide.get("hero_label"):
                lw = draw.textlength(slide["hero_label"], font=f_lbl)
                draw.text(((w - lw) * 0.5, sy + 194), slide["hero_label"], font=f_lbl, fill=sub_col)
            # 얇은 구분선
            draw.line([(pad_x, sy + 272), (w - pad_x, sy + 272)], fill=(acc[0], acc[1], acc[2], 95), width=2)
            head_y = sy + 314
        else:
            f_q = ImageFont.truetype(str(bold_font_path), 54)
            f_qa = ImageFont.truetype(str(reg_font_path), 32)
            q_lines = wrap_colored_text(draw, f"“{slide['quote_text']}”", f_q, max_text_w, red_safe_to_gold=red_bg)
            qy = int(h * 0.28)
            end_qy = draw_colored_lines(draw, q_lines, pad_x, qy, f_q, 24, base_col, light_bg=light_bg, center_w=max_text_w)
            if slide.get("quote_author"):
                aw = draw.textlength(f"— {slide['quote_author']}", font=f_qa)
                draw.text(((w - aw) * 0.5, end_qy + 20), f"— {slide['quote_author']}", font=f_qa, fill=sub_col)
            head_y = end_qy + 110

        f_head = ImageFont.truetype(str(bold_font_path), 50)
        f_sub = ImageFont.truetype(str(reg_font_path), 34)
        h_lines = wrap_colored_text(draw, slide["headline"], f_head, max_text_w, red_safe_to_gold=red_bg)
        hy_end = draw_colored_lines(draw, h_lines, pad_x, head_y, f_head, 18, base_col, light_bg=light_bg)
        if slide.get("subtext"):
            s_lines = wrap_colored_text(draw, slide["subtext"], f_sub, max_text_w, red_safe_to_gold=red_bg)
            draw_colored_lines(draw, s_lines, pad_x, hy_end + 26, f_sub, 16, sub_col, light_bg=light_bg)
    else:
        # 에디토리얼 / verified_public / 기본 텍스트 카드
        f_head = ImageFont.truetype(str(bold_font_path), 68 if slide["index"] == 1 else 58)
        f_sub = ImageFont.truetype(str(reg_font_path), 35)
        h_lines = wrap_colored_text(draw, slide["headline"], f_head, max_text_w, red_safe_to_gold=red_bg)
        s_lines = wrap_colored_text(draw, slide.get("subtext", ""), f_sub, max_text_w, red_safe_to_gold=red_bg) if slide.get("subtext") else []
        total_blk_h = len(h_lines) * (f_head.size + 18) + (28 + len(s_lines) * (f_sub.size + 15) if s_lines else 0)
        anchor_bot = int(h * (0.76 if reels_mode else 0.87))
        start_y = max(top_y + 120, anchor_bot - total_blk_h)
        # 얇은 포인트 바
        draw.rectangle([pad_x, start_y - 34, pad_x + 76, start_y - 26], fill=(acc[0], acc[1], acc[2], 255))
        hy_end = draw_colored_lines(draw, h_lines, pad_x, start_y, f_head, 18, base_col, light_bg=light_bg)
        if s_lines:
            draw_colored_lines(draw, s_lines, pad_x, hy_end + 24, f_sub, 15, sub_col, light_bg=light_bg)

    # 6. 하단 브랜드 표기 + 하단 중앙 공식 원형 로고 & 스와이프 화살표(마지막 N장은 자동 제거!)
    prof = load_local_profile()
    brand = bible.get("render", {}).get("brand_label") or prof.get("brand_label", "your_brand_name")
    f_brand = ImageFont.truetype(str(reg_font_path), 24)
    draw.text((pad_x, h - 98), brand, font=f_brand, fill=(92, 96, 108, 220) if light_bg else (210, 214, 222, 185))

    bot_logo_sz = 48
    _paste_channel_logo(canvas, bot_logo_sz, (w // 2 - bot_logo_sz // 2, h - 86 - bot_logo_sz // 2), opacity=0.95)
    draw = ImageDraw.Draw(canvas, "RGBA")

    is_last = (slide["index"] == total_slides) or bool(slide.get("is_ending", False))
    if not reels_mode and not is_last:
        draw_swipe_arrow(draw, w, h, light_bg=light_bg)

    return canvas


def build_safezone_debug(img: Image.Image, out_path: Path) -> None:
    """인스타그램 안전 영역 및 여백 확인용 debug_safezone_grid.jpg 생성."""
    dbg = img.copy().convert("RGBA")
    ov = Image.new("RGBA", dbg.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    w, h = dbg.size
    # 외곽 여백 84px 표시
    d.rectangle([84, 78, w - 84, h - 78], outline=(80, 255, 160, 190), width=3)
    # 우측 상단(인스타그램 페이지 표시 보호 구역)
    d.rectangle([w - 190, 24, w - 24, 110], fill=(255, 80, 80, 75), outline=(255, 80, 80, 220), width=2)
    # 하단 캡션 안전선
    d.line([(0, int(h * 0.87)), (w, int(h * 0.87))], fill=(255, 210, 70, 200), width=2)
    dbg.alpha_composite(ov)
    save_jpg_safe(dbg.convert("RGB"), out_path, quality=90)


def resolve_output_dir(bible: dict) -> Path:
    root = Path(bible.get("render", {}).get("output_root") or DEFAULT_OUTPUT_ROOT)
    folder = f"{bible['date']}_{bible['category']}_{bible['slug']}"
    return root / folder / "ko"


def main():
    ap = argparse.ArgumentParser(description="news-carousel-v1 카드 렌더러")
    ap.add_argument("bible_json", help="news_bible.json 경로")
    ap.add_argument("--reels-cover-only", action="store_true", help="9:16 릴스 커버만 생성")
    args = ap.parse_args()

    bible_path = Path(args.bible_json).resolve()
    bible = json.loads(bible_path.read_text(encoding="utf-8"))
    out_dir = resolve_output_dir(bible)
    out_dir.mkdir(parents=True, exist_ok=True)
    bold_font, reg_font = detect_korean_fonts()
    print(f"[글꼴 탐지] 굵은 글꼴: {bold_font.name} / 본문 글꼴: {reg_font.name}")

    slides = sorted(bible["slides"], key=lambda s: s["index"])
    total = len(slides)
    # 단일 기본 테마 영구 고정: 어떤 대본/옵션이 와도 항상 magazine_fullbleed 렌더러만 사용
    import magazine_fullbleed_renderer as mg_mod
    style_preset = "magazine_fullbleed"
    bible.setdefault("render", {})["style_preset"] = "magazine_fullbleed"
    print("[테마 고정] magazine_fullbleed (공식 원형 로고 channel_logo.png 적용)")

    if args.reels_cover_only:
        cover_4x5 = mg_mod.render_magazine_fullbleed_slide(slides[0], bible, total, bible_path.parent)
        cover = fit_cover(cover_4x5, REELS_W, REELS_H)
        out_p = out_dir / "reels_cover_9x16.jpg"
        save_jpg_safe(cover, out_p)
        print(f"[완료] 릴스 커버 저장: {out_p}")
        return

    import datetime
    from exif_utils import slide_datetime
    base_dt = datetime.datetime.now().replace(microsecond=0)
    used_photo_ids = set()
    used_img_paths = set()
    for idx, sl in enumerate(slides, 1):
        is_ending = (total >= 2 and idx == total)
        if not is_ending:
            pids_to_check = []
            if isinstance(sl.get("photo_ids"), list) and sl["photo_ids"]:
                pids_to_check.extend(str(p).strip() for p in sl["photo_ids"] if str(p).strip())
            elif sl.get("photo_id"):
                pids_to_check.append(str(sl["photo_id"]).strip())
            for pid in pids_to_check:
                if pid in used_photo_ids:
                    raise RuntimeError(
                        f"[1사진 1사용 위반] 슬라이드 {idx}번이 이미 사용된 photo_id('{pid}')를 재사용하려 했습니다."
                    )
                used_photo_ids.add(pid)
            slide_imgs = []
            if isinstance(sl.get("image_paths"), list) and sl["image_paths"]:
                slide_imgs.extend(str(p) for p in sl["image_paths"] if p)
            else:
                if sl.get("image_path"):
                    slide_imgs.append(str(sl["image_path"]))
                if sl.get("image_path_2"):
                    slide_imgs.append(str(sl["image_path_2"]))
            for sp in slide_imgs:
                norm_p = str(Path(sp).resolve()) if Path(sp).exists() else sp
                if norm_p in used_img_paths:
                    raise RuntimeError(
                        f"[1사진 1사용 위반] 슬라이드 {idx}번이 이미 사용된 이미지('{Path(sp).name}')를 재사용하려 했습니다."
                    )
                used_img_paths.add(norm_p)
        img = mg_mod.render_magazine_fullbleed_slide(sl, bible, total, bible_path.parent)
        out_p = out_dir / f"slide_{idx:02d}.jpg"
        dt = slide_datetime(base_dt, idx, step_seconds=10)
        save_jpg_safe(img, out_p, exif_dt=dt)
        if idx == 1:
            build_safezone_debug(img, out_dir / "debug_safezone_grid.jpg")
        role = "magazine_cover" if idx == 1 else ("magazine_ending" if (total >= 2 and idx == total) else "magazine_body")
        print(f"  [카드 {idx}/{total}] {out_p.name} ({role}) | EXIF {dt.strftime('%Y:%m:%d %H:%M:%S')}")

    print(f"[완료] 전체 {total}장 저장 위치: {out_dir}")


if __name__ == "__main__":
    main()
