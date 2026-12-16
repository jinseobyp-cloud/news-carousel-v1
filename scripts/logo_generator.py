#!/usr/bin/env python3
"""
logo_generator.py — news-carousel-v1 (@daytripper_mag / 데이트리퍼 매거진) 브랜드 로고 자동 생성기
channel_config.json의 채널 설정을 읽어 Pillow 4배 슈퍼샘플링(LANCZOS 축소)으로
투명 배경 PNG 로고 3종을 assets/logos/에 생성합니다.
- monogram_symbol.png : 부드러운 W자 물결 + 우측 상단 45도 화살표(↗) 흰색 라인 심볼
- profile_badge.png   : 검은 원형 배경 + 흰색 링 테두리 + 물결 화살표 심볼
- wordmark_badge.png  : [daytripper] mag 가로형 박스 워드마크
"""

import hashlib
import json
import math
from pathlib import Path
from typing import Dict, List, Tuple

from PIL import Image, ImageDraw, ImageFont

SKILL_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = SKILL_DIR / "channel_config.json"
FONTS_DIR = SKILL_DIR / "assets" / "fonts"
LOGOS_DIR = SKILL_DIR / "assets" / "logos"
CHANNEL_LOGO_PATH = LOGOS_DIR / "channel_logo.png"
WORDMARK_PATH = LOGOS_DIR / "wordmark_badge.png"
MONOGRAM_PATH = LOGOS_DIR / "monogram_symbol.png"
PROFILE_BADGE_PATH = LOGOS_DIR / "profile_badge.png"
META_PATH = LOGOS_DIR / ".logo_meta.json"

DEFAULT_CONFIG: Dict[str, str] = {
    "wordmark_left": "daytripper",
    "wordmark_right": "mag",
    "channel_name_ko": "데이트리퍼 매거진",
    "initials": "DT",
    "logo_style": "custom_image",
    "logo_path": "assets/logos/channel_logo.png",
    "channel_handle": "@daytripper_mag",
    "default_keyword": "daytripper_mag",
    "default_category_label": "news",
}


def get_official_logo_path() -> Path:
    """공식 원형 채널 로고 이미지(assets/logos/channel_logo.png) 경로를 반환합니다."""
    cfg = load_channel_config()
    raw = (cfg.get("logo_path") or "").strip()
    if raw:
        p = Path(raw)
        if not p.is_absolute():
            p = SKILL_DIR / p
        if p.exists():
            return p
    if CHANNEL_LOGO_PATH.exists():
        return CHANNEL_LOGO_PATH
    if PROFILE_BADGE_PATH.exists():
        return PROFILE_BADGE_PATH
    return MONOGRAM_PATH


def load_channel_config() -> Dict[str, str]:
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text(
            json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return dict(DEFAULT_CONFIG)
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        cfg = dict(DEFAULT_CONFIG)
        cfg.update({k: str(v) for k, v in data.items() if v is not None})
        return cfg
    except Exception:
        return dict(DEFAULT_CONFIG)


def _config_signature(left: str, right: str, initials: str, logo_style: str) -> str:
    payload = json.dumps(
        {"left": left, "right": right, "initials": initials, "style": logo_style, "v": 3},
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _load_font(weight_name: str, size: int) -> ImageFont.FreeTypeFont:
    candidates = [
        FONTS_DIR / f"Pretendard-{weight_name}.otf",
        FONTS_DIR / "Pretendard-Bold.otf",
        Path(r"C:\Windows\Fonts\arialbd.ttf"),
        Path(r"C:\Windows\Fonts\malgunbd.ttf"),
    ]
    for p in candidates:
        if p.exists():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()


def _cubic_bezier(
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    p3: Tuple[float, float],
    steps: int = 80,
) -> List[Tuple[float, float]]:
    pts: List[Tuple[float, float]] = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = (mt**3) * p0[0] + 3 * (mt**2) * t * p1[0] + 3 * mt * (t**2) * p2[0] + (t**3) * p3[0]
        y = (mt**3) * p0[1] + 3 * (mt**2) * t * p1[1] + 3 * mt * (t**2) * p2[1] + (t**3) * p3[1]
        pts.append((x, y))
    return pts


def _draw_round_polyline(
    draw: ImageDraw.ImageDraw,
    points: List[Tuple[float, float]],
    width: int,
    color: Tuple[int, int, int, int],
) -> None:
    """각 점에 둥근 원 캡을 더해 곡선/꺾임 부위가 완전히 매끄러운 스트로크를 그립니다."""
    if not points:
        return
    r = width / 2.0
    if len(points) >= 2:
        draw.line(points, fill=color, width=width, joint="curve")
    for x, y in points:
        draw.ellipse([x - r, y - r, x + r, y + r], fill=color)


def _draw_wave_arrow_symbol(
    draw: ImageDraw.ImageDraw,
    canvas_size: int,
    color: Tuple[int, int, int, int] = (255, 255, 255, 255),
    stroke_ratio: float = 0.068,
    content_scale: float = 1.0,
) -> None:
    """
    정규화 좌표(0~1)를 기반으로 둥글게 두 번 굽이치는 부드러운 W자 물결 곡선과
    오른쪽 위(45도)를 향하는 깔끔한 화살표(↗)를 그립니다.
    """
    s = float(canvas_size)
    stroke_w = max(2, int(round(s * stroke_ratio * content_scale)))

    # content_scale로 원형 배지 내부 등 여백 조정
    def pt(nx: float, ny: float) -> Tuple[float, float]:
        cx, cy = 0.5, 0.5
        return (
            (cx + (nx - cx) * content_scale) * s,
            (cy + (ny - cy) * content_scale) * s,
        )

    # 1) 둥글게 두 번 굽이치는 부드러운 W자 물결 곡선 (좌 -> 하단1 -> 중앙봉 -> 하단2 -> 우상단 화살표 진입)
    # 45도 방향(dx = +d, dy = -d)으로 자연스럽게 이어지도록 끝점과 접선 정렬
    p_start = pt(0.11, 0.37)
    p_trough1 = pt(0.28, 0.72)
    p_crest = pt(0.47, 0.43)
    p_trough2 = pt(0.64, 0.70)
    p_tip = pt(0.865, 0.255)

    seg1 = _cubic_bezier(
        p_start,
        pt(0.155, 0.62),
        pt(0.205, 0.72),
        p_trough1,
        steps=64,
    )
    seg2 = _cubic_bezier(
        p_trough1,
        pt(0.355, 0.72),
        pt(0.40, 0.43),
        p_crest,
        steps=64,
    )
    seg3 = _cubic_bezier(
        p_crest,
        pt(0.54, 0.43),
        pt(0.565, 0.70),
        p_trough2,
        steps=64,
    )
    # 마지막 상승 곡선은 우측 상단 45도 화살표 방향으로 힘차게 뻗음
    seg4 = _cubic_bezier(
        p_trough2,
        pt(0.715, 0.70),
        pt(0.765, 0.355),
        p_tip,
        steps=64,
    )

    wave_pts = seg1 + seg2[1:] + seg3[1:] + seg4[1:]
    _draw_round_polyline(draw, wave_pts, stroke_w, color)

    # 2) 곡선의 끝 접선 방향(우상단 약 45도)과 정확히 일치하는 깔끔한 화살표 머리 (↗)
    dx = wave_pts[-1][0] - wave_pts[-6][0]
    dy = wave_pts[-1][1] - wave_pts[-6][1]
    angle = math.atan2(dy, dx)
    wing_len = s * 0.16 * content_scale
    spread = math.radians(40.0)

    tip_x, tip_y = p_tip
    a1 = angle + math.pi - spread
    a2 = angle + math.pi + spread
    wing1 = (tip_x + math.cos(a1) * wing_len, tip_y + math.sin(a1) * wing_len)
    wing2 = (tip_x + math.cos(a2) * wing_len, tip_y + math.sin(a2) * wing_len)

    _draw_round_polyline(draw, [wing1, p_tip, wing2], stroke_w, color)


def generate_wordmark_badge(left_text: str, right_text: str, out_path: Path) -> Path:
    """
    가로형 매거진 워드마크 배지 ([daytripper] mag):
    - 앞 단어(daytripper): 흰색 사각 박스 안에 짙은 검은색 굵은 글씨(Pretendard ExtraBold)
    - 뒷 단어(mag): 투명 배경 위 흰색 글씨
    4배 슈퍼샘플링 후 LANCZOS 축소로 가장자리를 매끄럽게 유지합니다.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    scale = 4
    base_font_size = 76
    font_size = base_font_size * scale
    font_left = _load_font("ExtraBold", font_size)
    font_right = _load_font("ExtraBold", font_size)

    tmp = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    td = ImageDraw.Draw(tmp)

    bbox_l = td.textbbox((0, 0), left_text, font=font_left)
    lw = bbox_l[2] - bbox_l[0]
    lh = bbox_l[3] - bbox_l[1]

    bbox_r = td.textbbox((0, 0), right_text, font=font_right)
    rw = bbox_r[2] - bbox_r[0]
    rh = bbox_r[3] - bbox_r[1]

    pad_x = 24 * scale
    pad_y = 16 * scale
    gap = 18 * scale
    outer_pad = 8 * scale

    box_w = lw + pad_x * 2
    box_h = max(lh, rh) + pad_y * 2

    hi_w = outer_pad + box_w + gap + rw + outer_pad
    hi_h = outer_pad + box_h + outer_pad

    img = Image.new("RGBA", (hi_w, hi_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 앞 단어 흰색 사각 박스
    bx0, by0 = outer_pad, outer_pad
    bx1, by1 = bx0 + box_w, by0 + box_h
    draw.rectangle([bx0, by0, bx1, by1], fill=(255, 255, 255, 255))

    # 앞 단어(짙은 검은 글씨) 수직 중앙 정렬
    lx = bx0 + pad_x - bbox_l[0]
    ly = by0 + (box_h - lh) / 2 - bbox_l[1]
    draw.text((lx, ly), left_text, font=font_left, fill=(14, 16, 20, 255))

    # 뒷 단어(투명 배경 위 흰색 글씨) 수직 중앙 정렬
    rx = bx1 + gap - bbox_r[0]
    ry = by0 + (box_h - rh) / 2 - bbox_r[1]
    draw.text((rx, ry), right_text, font=font_right, fill=(255, 255, 255, 255))

    final_w = max(1, round(hi_w / scale))
    final_h = max(1, round(hi_h / scale))
    final_img = img.resize((final_w, final_h), Image.Resampling.LANCZOS)
    final_img.save(out_path, "PNG")
    return out_path


def generate_monogram_symbol(out_path: Path, size_px: int = 240) -> Path:
    """
    투명 배경 위 흰색 W자 물결 + 우측 상단 45도 화살표(↗) 라인 심볼.
    4배 슈퍼샘플링 후 LANCZOS 축소로 계단 현상을 제거합니다.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    scale = 4
    hi = size_px * scale
    img = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    _draw_wave_arrow_symbol(
        draw,
        canvas_size=hi,
        color=(255, 255, 255, 245),
        stroke_ratio=0.072,
        content_scale=0.96,
    )

    final_img = img.resize((size_px, size_px), Image.Resampling.LANCZOS)
    final_img.save(out_path, "PNG")
    return out_path


def generate_profile_badge(out_path: Path, size_px: int = 512) -> Path:
    """
    원형 검은 배경 + 흰색 링 테두리 + 중앙 물결 화살표 심볼 프로필 배지.
    4배 슈퍼샘플링 후 LANCZOS 축소로 완벽한 원형 곡선을 유지합니다.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    scale = 4
    hi = size_px * scale
    img = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = int(round(hi * 0.03))
    ring_w = max(4, int(round(hi * 0.032)))

    # 검은 원형 배경
    draw.ellipse([pad, pad, hi - pad, hi - pad], fill=(14, 15, 18, 255))
    # 흰색 링 테두리
    draw.ellipse(
        [pad, pad, hi - pad, hi - pad],
        outline=(255, 255, 255, 245),
        width=ring_w,
    )
    # 중앙 W 물결 화살표 심볼
    _draw_wave_arrow_symbol(
        draw,
        canvas_size=hi,
        color=(255, 255, 255, 255),
        stroke_ratio=0.070,
        content_scale=0.68,
    )

    final_img = img.resize((size_px, size_px), Image.Resampling.LANCZOS)
    final_img.save(out_path, "PNG")
    return out_path


def ensure_logos(
    wordmark_left: str = "",
    wordmark_right: str = "",
    initials: str = "",
    force: bool = False,
) -> Tuple[Path, Path]:
    """
    channel_config.json 기준으로 브랜드 로고를 확인합니다.
    공식 실제 로고 이미지(assets/logos/channel_logo.png)가 존재하거나 logo_style이
    custom_image이면 코드로 새로 그려 덮어쓰지 않고 실제 PNG 이미지를 그대로 사용합니다.
    기존 호출부 호환을 위해 (wordmark_badge.png, channel_logo.png) 2튜플을 반환합니다.
    """
    cfg = load_channel_config()
    left = (wordmark_left or cfg.get("wordmark_left") or "daytripper").strip()
    right = (wordmark_right or cfg.get("wordmark_right") or "mag").strip()
    ini = (initials or cfg.get("initials") or "DT").strip().upper()
    logo_style = (cfg.get("logo_style") or "custom_image").strip().lower()
    official_logo = get_official_logo_path()

    use_custom = (logo_style == "custom_image") or CHANNEL_LOGO_PATH.exists()

    sig = _config_signature(left, right, ini, logo_style)
    prev_sig = ""
    if META_PATH.exists():
        try:
            prev_sig = json.loads(META_PATH.read_text(encoding="utf-8")).get("sig", "")
        except Exception:
            prev_sig = ""

    need_wordmark = force or (prev_sig != sig) or (not WORDMARK_PATH.exists())
    if need_wordmark:
        generate_wordmark_badge(left, right, WORDMARK_PATH)

    if use_custom and official_logo.exists():
        # 공식 실제 원형 로고 이미지 보호 (절대 코드로 덮어쓰지 않음)
        import shutil
        for target in (MONOGRAM_PATH, PROFILE_BADGE_PATH):
            if official_logo.resolve() != target.resolve() and not target.exists():
                shutil.copy2(official_logo, target)
        LOGOS_DIR.mkdir(parents=True, exist_ok=True)
        META_PATH.write_text(
            json.dumps(
                {
                    "sig": sig,
                    "wordmark_left": left,
                    "wordmark_right": right,
                    "initials": ini,
                    "logo_style": logo_style,
                    "logo_path": "assets/logos/channel_logo.png",
                    "channel_handle": cfg.get("channel_handle", "@daytripper_mag"),
                    "channel_name_ko": cfg.get("channel_name_ko", "데이트리퍼 매거진"),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return WORDMARK_PATH, official_logo

    need_regen = (
        force
        or (prev_sig != sig)
        or (not MONOGRAM_PATH.exists())
        or (not PROFILE_BADGE_PATH.exists())
    )
    if need_regen:
        generate_monogram_symbol(MONOGRAM_PATH, size_px=240)
        generate_profile_badge(PROFILE_BADGE_PATH, size_px=512)
        LOGOS_DIR.mkdir(parents=True, exist_ok=True)
        META_PATH.write_text(
            json.dumps(
                {
                    "sig": sig,
                    "wordmark_left": left,
                    "wordmark_right": right,
                    "initials": ini,
                    "logo_style": logo_style,
                    "channel_handle": cfg.get("channel_handle", "@daytripper_mag"),
                    "channel_name_ko": cfg.get("channel_name_ko", "데이트리퍼 매거진"),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    return WORDMARK_PATH, MONOGRAM_PATH


if __name__ == "__main__":
    wm, mg = ensure_logos(force=True)
    print(f"[로고 생성 완료 (@daytripper_mag)]\n  - 워드마크:   {wm}\n  - 심볼:       {mg}\n  - 프로필배지: {PROFILE_BADGE_PATH}")
