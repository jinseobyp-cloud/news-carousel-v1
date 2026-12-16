#!/usr/bin/env python3
"""
editorial_split_renderer.py — news-carousel-v1 상하 분할 매거진형 템플릿(editorial_split)
컬러 팔레트:
  - 배경: #181412 (다크 에스프레소)
  - 강조: #D9823B (웜 앰버 오렌지)
  - 본문: #F2EFE9 (크림 화이트)
  - 하단: #8C827A (웜 그레이)
  - 반응 상자: #241E1B
  - 구분선: #5C4332 (1px)
지원 레이아웃:
  - cover_box_highlight (1장 표지 — [[대괄호]] 주황 박스 강조 + {중괄호} 글자색 강조)
  - split_numbered (2~7장 — 상단 56% 이미지/그래픽, 하단 44% #181412 + 01~06 번호)
  - issue_vertical_bar (8장 — 테두리 배지 + 4px 주황 세로 막대 + 깊이 있는 쟁점 요약)
  - reaction_boxes (9장 — 주황 배지 + 왼쪽 주황 줄 둥근 반응 상자 4~5개)
"""

import math
import re
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont
import face_guard
from profile_loader import get_profile_logo_path, load_local_profile

CARD_W, CARD_H = 1080, 1350
SPLIT_Y = 756  # 상단 56% (0~756px), 하단 44% (756~1350px)

ESPRESSO = (24, 20, 18)         # #181412
AMBER = (224, 138, 68)          # #E08A44 (주황 강조 박스)
CREAM = (242, 239, 233)         # #F2EFE9
WARM_GRAY = (140, 130, 122)     # #8C827A
BOX_BG = (36, 30, 27)           # #241E1B
RULE_COL = (92, 67, 50)         # #5C4332

HL_COLORS = {
    "g": (255, 201, 71, 255),
    "r": (255, 107, 99, 255),
    "b": (126, 200, 255, 255),
}

CAT_KO = {
    "politics": "정치",
    "economy": "경제",
    "culture": "문화",
    "entertainment": "연예",
    "variety": "예능",
    "sports": "스포츠",
    "society": "사회",
}


def _fit_cover(img: Image.Image, tw: int, th: int) -> Image.Image:
    iw, ih = img.size
    sc = max(tw / iw, th / ih)
    nw, nh = int(round(iw * sc)), int(round(ih * sc))
    r = img.resize((nw, nh), Image.Resampling.LANCZOS)
    ox = (nw - tw) // 2
    oy = (nh - th) // 2
    return r.crop((ox, oy, ox + tw, oy + th))


def _make_editorial_artwork(w: int, h: int, seed_idx: int, is_cover: bool = False, stat_text: str = "") -> Image.Image:
    """저작권 안전한 웜 다크 에디토리얼 일러스트/데이터 그래픽 배경 생성."""
    sw, sh = 180, max(120, int(round(180 * h / w)))
    bg = Image.new("RGB", (sw, sh))
    px = bg.load()
    cx = sw * (0.62 if seed_idx % 2 == 0 else 0.38)
    cy = sh * (0.40 if is_cover else 0.48)
    for y in range(sh):
        t = y / max(1, sh - 1)
        br = 46 - 20 * t
        bg_c = 34 - 14 * t
        bb = 27 - 10 * t
        for x in range(sw):
            dx = (x - cx) / (sw * 0.62)
            dy = (y - cy) / (sh * 0.62)
            glow = max(0.0, 1.0 - (dx * dx + dy * dy)) ** 1.7
            r = min(255, int(round(br + glow * 92)))
            g = min(255, int(round(bg_c + glow * 52)))
            b = min(255, int(round(bb + glow * 26)))
            px[x, y] = (r, g, b)
    canvas = bg.resize((w, h), Image.Resampling.BICUBIC).convert("RGBA")
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    # 미세한 매거진 그리드 & 앰버 아크
    for gx in range(90, w, 120):
        d.line([(gx, 0), (gx, h)], fill=(242, 239, 233, 12), width=1)
    for gy in range(80, h, 120):
        d.line([(0, gy), (w, gy)], fill=(242, 239, 233, 10), width=1)

    variant = seed_idx % 4
    if variant == 1 or is_cover:
        # 상승/변동 건축적 레이어 막대 + 원형 광원
        ocx, ocy = int(w * 0.72), int(h * (0.34 if is_cover else 0.42))
        for k in range(1, 5):
            rad = 95 + k * 78
            d.ellipse([ocx - rad, ocy - rad, ocx + rad, ocy + rad], outline=(217, 130, 59, max(16, 78 - k * 14)), width=2)
        bar_w = 54
        heights = [0.22, 0.34, 0.28, 0.46, 0.56, 0.42, 0.64]
        base_y = int(h * (0.64 if is_cover else 0.86))
        start_x = int(w * 0.12)
        for i, hf in enumerate(heights):
            bx = start_x + i * 116
            bh = int(h * hf * 0.62)
            col = (217, 130, 59, 175) if i in (4, 6) else (242, 239, 233, 38)
            d.rounded_rectangle([bx, base_y - bh, bx + bar_w, base_y], radius=8, fill=col)
    elif variant == 2:
        # 꺾은선 추이 그래픽
        pts = []
        for i in range(0, 11):
            px_i = int(w * (0.08 + i * 0.084))
            py_i = int(h * (0.72 - 0.038 * i + 0.07 * math.sin(i * 1.15 + seed_idx)))
            pts.append((px_i, py_i))
        poly = [(pts[0][0], int(h * 0.88))] + pts + [(pts[-1][0], int(h * 0.88))]
        d.polygon(poly, fill=(217, 130, 59, 34))
        d.line(pts, fill=(217, 130, 59, 220), width=5)
        for px_i, py_i in pts[2::2]:
            d.ellipse([px_i - 9, py_i - 9, px_i + 9, py_i + 9], fill=(24, 20, 18, 255), outline=(217, 130, 59, 255), width=3)
    elif variant == 3:
        # 동심원 레이더/비중 도넛 그래픽
        cx_d, cy_d = int(w * 0.5), int(h * 0.50)
        for rad, alp, w_l in [(230, 48, 2), (180, 95, 16), (128, 36, 2)]:
            d.ellipse([cx_d - rad, cy_d - rad, cx_d + rad, cy_d + rad], outline=(242, 239, 233, alp), width=w_l)
        d.arc([cx_d - 180, cy_d - 180, cx_d + 180, cy_d + 180], start=-90, end=155, fill=(217, 130, 59, 235), width=18)
    else:
        # 건축 블록/기둥 실루엣
        for i in range(6):
            bx = int(w * (0.10 + i * 0.145))
            bw = 92
            bh = int(h * (0.28 + ((i * 3 + seed_idx) % 4) * 0.11))
            d.rounded_rectangle([bx, int(h * 0.90) - bh, bx + bw, int(h * 0.90)], radius=6, fill=(217, 130, 59, 36 + i * 16), outline=(217, 130, 59, 95), width=1)

    ov = ov.filter(ImageFilter.GaussianBlur(radius=0.35))
    canvas.alpha_composite(ov)
    return canvas.convert("RGB")


def _apply_cover_scrim(img: Image.Image) -> Image.Image:
    w, h = img.size
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    px = ov.load()
    start_y = int(h * 0.36)
    span = max(1, h - start_y)
    for y in range(start_y, h):
        t = (y - start_y) / span
        a = int(round(255 * min(1.0, (t ** 1.35) * 1.12)))
        for x in range(w):
            px[x, y] = (ESPRESSO[0], ESPRESSO[1], ESPRESSO[2], a)
    out = img.convert("RGBA")
    out.alpha_composite(ov)
    return out.convert("RGB")


def _parse_rich_tokens(text: str) -> List[Tuple[str, str]]:
    """
    [[주황박스강조]] -> ('텍스트', 'box')
    {단어}/{g:단어}/{r:단어}/{b:단어} -> ('텍스트', 'g'|'r'|'b')
    """
    segs: List[Tuple[str, str]] = []
    pos = 0
    pat = re.compile(r"\[\[([^\]]+)\]\]|\{(?:([rgb]):)?([^}]+)\}")
    for m in pat.finditer(text):
        if m.start() > pos:
            segs.append((text[pos:m.start()], "base"))
        if m.group(1) is not None:
            segs.append((m.group(1), "box"))
        else:
            segs.append((m.group(3), (m.group(2) or "g").lower()))
        pos = m.end()
    if pos < len(text):
        segs.append((text[pos:], "base"))
    return segs


def _wrap_rich_lines(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int) -> List[List[Tuple[str, str]]]:
    out: List[List[Tuple[str, str]]] = []
    for raw in text.split("\n"):
        segs = _parse_rich_tokens(raw)
        toks: List[Tuple[str, str]] = []
        for txt, kind in segs:
            if kind == "box":
                # [[박스 강조]]는 한 덩어리로 유지
                toks.append((txt, "box"))
            else:
                for p in re.split(r"(\s+)", txt):
                    if p:
                        toks.append((p, kind))
        cur: List[Tuple[str, str]] = []
        cur_w = 0.0
        for tok, kind in toks:
            tw = draw.textlength(tok, font=font) + (18 if kind == "box" else 0)
            if tok.isspace() and not cur:
                continue
            if cur and cur_w + tw > max_w and not tok.isspace():
                while cur and cur[-1][0].isspace():
                    cur.pop()
                out.append(cur)
                cur = [(tok, kind)]
                cur_w = tw
            else:
                cur.append((tok, kind))
                cur_w += tw
        while cur and cur[-1][0].isspace():
            cur.pop()
        if cur:
            out.append(cur)
    return out


def _draw_rich_lines(
    draw: ImageDraw.ImageDraw,
    lines: List[List[Tuple[str, str]]],
    x: int,
    y: int,
    font: ImageFont.FreeTypeFont,
    line_mult: float = 1.5,
    base_col: Tuple[int, int, int, int] = (*CREAM, 255),
) -> int:
    step = int(round(font.size * line_mult))
    cur_y = y
    for line in lines:
        cur_x = float(x)
        for chunk, kind in line:
            tw = draw.textlength(chunk, font=font)
            if kind == "box":
                pad_x = 9
                top = cur_y + 2
                bot = cur_y + font.size + 12
                draw.rounded_rectangle([cur_x - 2, top, cur_x + tw + pad_x * 2 - 2, bot], radius=6, fill=(*AMBER, 255))
                draw.text((cur_x + pad_x - 2, cur_y), chunk, font=font, fill=(*ESPRESSO, 255))
                cur_x += tw + pad_x * 2
            elif kind == "base":
                draw.text((cur_x, cur_y), chunk, font=font, fill=base_col)
                cur_x += tw
            else:
                draw.text((cur_x, cur_y), chunk, font=font, fill=HL_COLORS.get(kind, HL_COLORS["g"]))
                cur_x += tw
        cur_y += step
    return cur_y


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


def _draw_footer(
    canvas: Image.Image,
    bible: dict,
    idx: int,
    total: int,
    reg_font_path: Path,
    bold_font_path: Path,
    slide: Optional[dict] = None,
) -> None:
    draw = ImageDraw.Draw(canvas, "RGBA")
    prof = load_local_profile()
    handle = bible.get("render", {}).get("channel_handle") or prof.get("channel_handle", "@your_instagram_id")
    is_press = (bible.get("photo_mode") == "press_photo") or (bible.get("render", {}).get("photo_mode") == "press_photo")
    f_l = ImageFont.truetype(str(bold_font_path), 24)
    f_r = ImageFont.truetype(str(reg_font_path), 22)
    draw.text((60, 1286), handle, font=f_l, fill=(*AMBER, 255))

    if is_press and slide is not None:
        layout = slide.get("layout", "")
        credit = (slide.get("photo_credit") or "").strip()
        if not credit and slide.get("photo_outlet"):
            credit = f"사진 {slide['photo_outlet']}"
        if total == 1 or layout == "single_card":
            right_txt = credit or "보도사진"
        elif layout == "cover_box_highlight":
            right_txt = f"{credit}  ·  {idx} / {total}" if credit else f"{idx} / {total}"
        elif layout == "issue_vertical_bar":
            right_txt = f"{idx} / {total}"
        elif layout == "reaction_boxes":
            right_txt = f"주요 여론 요약  ·  {idx} / {total}"
        else:
            right_txt = f"{credit}  ·  {idx} / {total}" if credit else f"{idx} / {total}"
    else:
        src_lbl = bible.get("render", {}).get("footer_source_label", "그래픽 AI 재구성")
        right_txt = f"{src_lbl}" if total == 1 else f"{src_lbl}  ·  {idx} / {total}"
    rw = draw.textlength(right_txt, font=f_r)
    draw.text((1020 - rw, 1288), right_txt, font=f_r, fill=(*WARM_GRAY, 255))

    # 하단 중앙 공식 원형 로고 심볼 배치
    sym_sz = 46
    _paste_channel_logo(canvas, sym_sz, (CARD_W // 2 - sym_sz // 2, 1299 - sym_sz // 2), opacity=0.95)


def _load_top_image(slide: dict, w: int, h: int, seed_idx: int, bible_dir: Optional[Path], is_cover: bool = False) -> Image.Image:
    ip = slide.get("image_path")
    if ip:
        p = Path(ip)
        if not p.is_absolute() and bible_dir is not None:
            p = bible_dir / p
        if p.exists():
            rgb = Image.open(p).convert("RGB")
            if is_cover:
                bg_im, _ = face_guard.compose_person_safe_background(rgb, card_w=w, card_h=h)
                return bg_im
            return face_guard.render_safe_frame_canvas(rgb, card_w=w, card_h=h, zone_top=0, zone_bottom=h)
    return _make_editorial_artwork(w, h, seed_idx=seed_idx, is_cover=is_cover)


def render_editorial_split_slide(
    slide: dict,
    bible: dict,
    total_slides: int,
    bold_font_path: Path,
    reg_font_path: Path,
    bible_dir: Optional[Path] = None,
) -> Image.Image:
    idx = slide["index"]
    layout = slide.get("layout")
    if not layout:
        if total_slides == 1:
            layout = "single_card"
        elif total_slides <= 3:
            layout = "cover_box_highlight" if idx == 1 else "split_numbered"
        elif total_slides <= 6:
            if idx == 1:
                layout = "cover_box_highlight"
            elif idx == total_slides:
                layout = "issue_vertical_bar"
            else:
                layout = "split_numbered"
        else:
            if idx == 1:
                layout = "cover_box_highlight"
            elif idx == total_slides:
                layout = "reaction_boxes"
            elif idx == total_slides - 1:
                layout = "issue_vertical_bar"
            else:
                layout = "split_numbered"

    cat_txt = slide.get("badge") or CAT_KO.get(bible.get("category", "economy"), "뉴스")
    pad_x = 64
    max_w = CARD_W - pad_x * 2

    # 1. 표지 / 단독 1장 카드 (cover_box_highlight / single_card)
    if layout in ("cover_box_highlight", "single_card"):
        is_single = (layout == "single_card" or total_slides == 1)
        bg = _apply_cover_scrim(_load_top_image(slide, CARD_W, CARD_H, idx, bible_dir, is_cover=True))
        draw = ImageDraw.Draw(bg, "RGBA")
        f_badge = ImageFont.truetype(str(bold_font_path), 27)
        f_head = ImageFont.truetype(str(bold_font_path), 62 if is_single else 66)
        f_sub = ImageFont.truetype(str(reg_font_path), 31 if is_single else 33)

        h_lines = _wrap_rich_lines(draw, slide["headline"], f_head, max_w)
        s_lines = _wrap_rich_lines(draw, slide.get("subtext", ""), f_sub, max_w) if slide.get("subtext") else []
        head_h = len(h_lines) * int(round(f_head.size * 1.42))
        sub_h = len(s_lines) * int(round(f_sub.size * 1.48)) if s_lines else 0
        start_y = max(560, 1200 - head_h - sub_h - 36)

        # 주황 알약 카테고리 배지 (좌측 상단 로고 미표시)
        bw = draw.textlength(cat_txt, font=f_badge)
        is_press_cover = (bible.get("photo_mode") == "press_photo") or (bible.get("render", {}).get("photo_mode") == "press_photo") or is_single
        if is_press_cover:
            bx = pad_x
            draw.rounded_rectangle([bx, 58, bx + bw + 44, 110], radius=26, fill=(*AMBER, 255))
            draw.text((bx + 22, 67), cat_txt, font=f_badge, fill=(*ESPRESSO, 255))
        else:
            draw.rounded_rectangle([pad_x, start_y - 76, pad_x + bw + 40, start_y - 26], radius=25, fill=(*AMBER, 255))
            draw.text((pad_x + 20, start_y - 68), cat_txt, font=f_badge, fill=(*ESPRESSO, 255))

        end_hy = _draw_rich_lines(draw, h_lines, pad_x, start_y, f_head, line_mult=1.42)
        if s_lines:
            _draw_rich_lines(draw, s_lines, pad_x, end_hy + 20, f_sub, line_mult=1.48, base_col=(224, 218, 210, 255))

        _draw_footer(bg, bible, idx, total_slides, reg_font_path, bold_font_path, slide=slide)
        return bg

    # 2. 상하 분할 본문 카드 (split_numbered)
    if layout == "split_numbered":
        canvas = Image.new("RGB", (CARD_W, CARD_H), ESPRESSO)
        top_img = _load_top_image(slide, CARD_W, SPLIT_Y, idx, bible_dir, is_cover=False)
        canvas.paste(top_img, (0, 0))
        draw = ImageDraw.Draw(canvas, "RGBA")

        # 상단/하단 경계 얇은 선
        draw.line([(0, SPLIT_Y), (CARD_W, SPLIT_Y)], fill=(*RULE_COL, 180), width=1)

        # 번호 (01, 02, ...) + 오른쪽 1px #5C4332 가로선
        num_str = slide.get("number") or f"{max(1, idx - 1):02d}"
        f_num = ImageFont.truetype(str(bold_font_path), 46)
        ny = SPLIT_Y + 48
        draw.text((pad_x, ny), num_str, font=f_num, fill=(*AMBER, 255))
        nw = draw.textlength(num_str, font=f_num)
        line_y = ny + 31
        draw.line([(pad_x + nw + 22, line_y), (CARD_W - pad_x, line_y)], fill=(*RULE_COL, 255), width=1)

        # 본문 (약 3줄 내외, 줄간격 1.5배)
        body_text = slide.get("headline", "")
        if slide.get("subtext"):
            body_text = f"{body_text}\n{slide['subtext']}"
        f_body = ImageFont.truetype(str(bold_font_path if len(body_text) < 42 else reg_font_path), 41)
        b_lines = _wrap_rich_lines(draw, body_text, f_body, max_w)
        _draw_rich_lines(draw, b_lines, pad_x, ny + 88, f_body, line_mult=1.5)

        _draw_footer(canvas, bible, idx, total_slides, reg_font_path, bold_font_path, slide=slide)
        return canvas

    # 3. 쟁점 정리 카드 (issue_vertical_bar)
    if layout == "issue_vertical_bar":
        canvas = Image.new("RGB", (CARD_W, CARD_H), ESPRESSO)
        draw = ImageDraw.Draw(canvas, "RGBA")
        badge_lbl = slide.get("kicker") or "쟁점"
        f_badge = ImageFont.truetype(str(bold_font_path), 26)
        bw = draw.textlength(badge_lbl, font=f_badge)
        draw.rounded_rectangle([pad_x, 120, pad_x + bw + 40, 170], radius=25, fill=(0, 0, 0, 0), outline=(*AMBER, 255), width=2)
        draw.text((pad_x + 20, 129), badge_lbl, font=f_badge, fill=(*AMBER, 255))

        # 4px 주황 세로 막대 + 굵은 주황 소제목
        f_title = ImageFont.truetype(str(bold_font_path), 50)
        t_lines = _wrap_rich_lines(draw, slide["headline"], f_title, max_w - 30)
        bar_y = 240
        bar_h = max(62, len(t_lines) * int(round(f_title.size * 1.38)))
        draw.rectangle([pad_x, bar_y + 4, pad_x + 5, bar_y + bar_h - 4], fill=(*AMBER, 255))
        end_ty = _draw_rich_lines(draw, t_lines, pad_x + 26, bar_y, f_title, line_mult=1.38, base_col=(*AMBER, 255))

        # 5~6줄 깊이 있는 요약 본문
        f_body = ImageFont.truetype(str(reg_font_path), 37)
        s_lines = _wrap_rich_lines(draw, slide.get("subtext", ""), f_body, max_w)
        _draw_rich_lines(draw, s_lines, pad_x, end_ty + 46, f_body, line_mult=1.62, base_col=(*CREAM, 255))

        _draw_footer(canvas, bible, idx, total_slides, reg_font_path, bold_font_path, slide=slide)
        return canvas

    # 4. 여론·시각 정리 카드 (reaction_boxes)
    canvas = Image.new("RGB", (CARD_W, CARD_H), ESPRESSO)
    draw = ImageDraw.Draw(canvas, "RGBA")
    badge_lbl = slide.get("kicker") or "댓글 반응"
    f_badge = ImageFont.truetype(str(bold_font_path), 26)
    bw = draw.textlength(badge_lbl, font=f_badge)
    draw.rounded_rectangle([pad_x, 86, pad_x + bw + 40, 136], radius=25, fill=(*AMBER, 255))
    draw.text((pad_x + 20, 95), badge_lbl, font=f_badge, fill=(*ESPRESSO, 255))

    meta_txt = (slide.get("reaction_meta") or "").strip()
    if meta_txt:
        f_meta = ImageFont.truetype(str(reg_font_path), 23)
        draw.text((pad_x + bw + 60, 97), meta_txt, font=f_meta, fill=(*WARM_GRAY, 255))

    f_title = ImageFont.truetype(str(bold_font_path), 54)
    draw.text((pad_x, 160), slide.get("headline", "네티즌 반응은"), font=f_title, fill=(*CREAM, 255))

    reactions = (slide.get("reactions") or [])[:6]
    compact = len(reactions) >= 6
    f_item = ImageFont.truetype(str(reg_font_path), 28 if compact else 31)
    ry = 256 if compact else 274
    gap = 16 if compact else 22
    min_h = 92 if compact else 108
    pad_v = 18 if compact else 22
    for item in reactions:
        r_lines = _wrap_rich_lines(draw, item, f_item, max_w - 64)
        box_h = max(min_h, len(r_lines) * int(round(f_item.size * 1.44)) + pad_v * 2)
        if ry + box_h > 1255:
            break
        draw.rounded_rectangle([pad_x, ry, CARD_W - pad_x, ry + box_h], radius=14, fill=(*BOX_BG, 255), outline=(92, 67, 50, 90), width=1)
        # 왼쪽 주황색 세로 줄
        draw.rounded_rectangle([pad_x, ry + 12, pad_x + 6, ry + box_h - 12], radius=3, fill=(*AMBER, 255))
        _draw_rich_lines(draw, r_lines, pad_x + 30, ry + pad_v, f_item, line_mult=1.44, base_col=(*CREAM, 255))
        ry += box_h + gap

    _draw_footer(canvas, bible, idx, total_slides, reg_font_path, bold_font_path, slide=slide)
    return canvas
