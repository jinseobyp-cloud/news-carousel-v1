#!/usr/bin/env python3
"""
face_guard.py — news-carousel-v1 4:5 (1080x1350) 전용 인물 보호 풀블리드 모듈
- 캔버스 규격 1080x1350 (4:5) 절대 고정 (3:2 / 1:1 / 블러 액자 / 검은 여백 완전 금지)
- 3가지 풀블리드 배치:
  1. 단일 이미지 (세로 사진 또는 1인 단독 사진): 1080x1350 얼굴 X중심 추적 + 안전 여백(x: 10%~90%) 자동 보정
  2. 좌우 2분할 컷 (split_h): 540x1350 좌 + 540x1350 우, 가운데 3px 흰색 세로선
  3. 상하 2단 시네마 컷 (split_v): 1080x675 상 + 1080x675 하, 가운데 3px 흰색 가로선
"""

from typing import List, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw

CARD_W = 1080
CARD_H = 1350

_FRONTAL_CASCADE = None
_PROFILE_CASCADE = None


def _get_cascades():
    global _FRONTAL_CASCADE, _PROFILE_CASCADE
    if _FRONTAL_CASCADE is None:
        _FRONTAL_CASCADE = cv2.CascadeClassifier(
            cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        )
    if _PROFILE_CASCADE is None:
        _PROFILE_CASCADE = cv2.CascadeClassifier(
            cv2.data.haarcascades + "haarcascade_profileface.xml"
        )
    return _FRONTAL_CASCADE, _PROFILE_CASCADE


def _iou(a: Tuple[int, int, int, int], b: Tuple[int, int, int, int]) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1 = max(ax, bx)
    y1 = max(ay, by)
    x2 = min(ax + aw, bx + bw)
    y2 = min(ay + ah, by + bh)
    if x2 <= x1 or y2 <= y1:
        return 0.0
    inter = (x2 - x1) * (y2 - y1)
    union = aw * ah + bw * bh - inter
    return inter / max(1, union)


def detect_faces(image: Image.Image) -> List[Tuple[int, int, int, int]]:
    """PIL 이미지에서 정면·측면 얼굴 바운딩 박스 [(x, y, w, h), ...]를 반환합니다."""
    rgb = np.array(image.convert("RGB"))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape[:2]
    min_dim = max(28, int(round(min(w, h) * 0.05)))

    frontal_cas, profile_cas = _get_cascades()
    raw_boxes: List[Tuple[int, int, int, int]] = []

    if not frontal_cas.empty():
        for (x, y, fw, fh) in frontal_cas.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=5, minSize=(min_dim, min_dim)
        ):
            raw_boxes.append((int(x), int(y), int(fw), int(fh)))

    if not profile_cas.empty():
        for (x, y, fw, fh) in profile_cas.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=5, minSize=(min_dim, min_dim)
        ):
            raw_boxes.append((int(x), int(y), int(fw), int(fh)))
        flipped = cv2.flip(gray, 1)
        for (fx, y, fw, fh) in profile_cas.detectMultiScale(
            flipped, scaleFactor=1.1, minNeighbors=5, minSize=(min_dim, min_dim)
        ):
            raw_boxes.append((int(w - fx - fw), int(y), int(fw), int(fh)))

    raw_boxes.sort(key=lambda b: b[2] * b[3], reverse=True)
    merged: List[Tuple[int, int, int, int]] = []
    for box in raw_boxes:
        if any(_iou(box, m) > 0.30 for m in merged):
            continue
        merged.append(box)
    return merged


def check_split_v_bottom_face_safe(bot_im: Image.Image) -> Tuple[bool, str]:
    """
    상하 2단 컷(split_v) 아래 칸(1080x675, 캔버스 y=675~1350)의 얼굴-텍스트 충돌 검사:
    - 얼굴 높이가 패널 높이(675px)의 50%를 넘는 클로즈업이면 불합격
    - 얼굴 눈·코·입 중심(y_canvas = 675 + fy + fh*0.5)이 하단 본문 글씨 영역(y=950~1250)을 침범하면 불합격
    """
    bw, bh = bot_im.size
    faces = detect_faces(bot_im)
    for (fx, fy, fw, fh) in faces:
        if (fh / max(1, bh)) > 0.50:
            return False, f"split_v 아래 칸 클로즈업 얼굴 과대(높이 비율 {fh / max(1, bh):.0%} > 50%)"
        cy_canvas = (CARD_H // 2) + fy + (fh * 0.5)
        if 950 <= cy_canvas <= 1250 and fx < int(bw * 0.88):
            return False, f"split_v 아래 칸 얼굴 중심(y={cy_canvas:.0f})이 본문 글씨 영역(950~1250)과 겹침"
    return True, ""


def compute_upscale_check(
    sw: int,
    sh: int,
    target_w: int = CARD_W,
    target_h: int = CARD_H,
    max_upscale: float = 1.8,
    min_crop_w: int = 600,
) -> Tuple[float, float, bool]:
    """원본 크기 대비 타겟 캔버스 확대 배율과 크롭 원본 가로폭을 계산해 1.8x·600px 물리 한계를 검증."""
    scale = max(target_w / max(1, sw), target_h / max(1, sh))
    crop_w = target_w / scale
    ok = (sw >= min_crop_w) and (crop_w >= float(min_crop_w)) and (scale <= max_upscale + 1e-6)
    return scale, crop_w, ok


def check_face_safe_crop(
    im: Image.Image,
    target_w: int = CARD_W,
    target_h: int = CARD_H,
    margin_ratio: float = 0.10,
    prefer_upper_shift: bool = False,
) -> Tuple[Image.Image, bool]:
    """
    100% 풀블리드(cover) 크롭 + 얼굴 안전 여백(x: 10% ~ 90%) 검증:
    - 검출된 모든 얼굴 바운딩 박스가 [margin_ratio, 1 - margin_ratio] 가로 구간에
      100% 들어오도록 크롭 위치를 자동 보정합니다.
    - 얼굴 간격이 너무 넓어 단일 풀블리드에서 좌우 잘림이 불가피하면 (crop, False)를 반환합니다.
    """
    src = im.convert("RGB")
    sw, sh = src.size
    faces = detect_faces(src)

    scale = max(target_w / max(1, sw), target_h / max(1, sh))
    nw = max(target_w, int(round(sw * scale)))
    nh = max(target_h, int(round(sh * scale)))
    resized = src.resize((nw, nh), Image.Resampling.LANCZOS)

    max_x = max(0, nw - target_w)
    max_y = max(0, nh - target_h)
    safe_min_x = target_w * margin_ratio
    safe_max_x = target_w * (1.0 - margin_ratio)
    safe_span_x = safe_max_x - safe_min_x

    is_safe = True
    if faces:
        min_fx = min(f[0] for f in faces) * scale
        max_fx2 = max(f[0] + f[2] for f in faces) * scale
        min_fy = min(f[1] for f in faces) * scale
        max_fy2 = max(f[1] + f[3] for f in faces) * scale
        max_fh = max(f[3] for f in faces) * scale
        cx = (min_fx + max_fx2) / 2.0

        left = int(round(cx - target_w / 2.0))
        if (max_fx2 - min_fx) <= safe_span_x:
            min_allowed_left = int(round(max_fx2 - safe_max_x))
            max_allowed_left = int(round(min_fx - safe_min_x))
            if left < min_allowed_left:
                left = min_allowed_left
            elif left > max_allowed_left:
                left = max_allowed_left
        else:
            is_safe = False
            fx0, _, fw0, _ = faces[0]
            cx0 = (fx0 + fw0 / 2.0) * scale
            left = int(round(cx0 - target_w / 2.0))

        left = max(0, min(max_x, left))

        for f in faces:
            fx_rel = f[0] * scale - left
            fx2_rel = (f[0] + f[2]) * scale - left
            if fx_rel < safe_min_x - 2 or fx2_rel > safe_max_x + 2:
                is_safe = False
                break

        head_top = max(0.0, min_fy - max_fh * 0.42)
        top = int(round(head_top - target_h * 0.08))
        if (max_fy2 - top) > target_h * 0.72:
            top = min(int(round(max_fy2 - target_h * 0.72)), int(round(head_top)))
        if prefer_upper_shift and max_y > 0:
            # split_v 아래 칸: 하단 텍스트(y_rel >= 285)와 얼굴이 겹치지 않도록 머리 위 여백을 최소한으로 두고 얼굴을 위로 끌어올림
            tight_head_top = max(0.0, min_fy - max_fh * 0.18)
            safe_upper_top = int(round(max(top, tight_head_top)))
            if (max_fy2 - safe_upper_top) > target_h * 0.45:
                top = safe_upper_top
        top = max(0, min(max_y, top))
    else:
        left = max_x // 2
        top = min(max_y, int(round(max_y * 0.12)))

    return resized.crop((left, top, left + target_w, top + target_h)), is_safe


def render_face_aware_cover(
    im: Image.Image,
    target_w: int = CARD_W,
    target_h: int = CARD_H,
    prefer_upper_shift: bool = False,
) -> Image.Image:
    """
    100% 풀블리드(cover) 크롭:
    - OpenCV 얼굴 인식으로 검출된 얼굴이 좌우 안전 여백(10% ~ 90%) 안에 들어오도록
      X좌표를 자동 보정하고, 머리 위 여백을 확보합니다.
    """
    cropped, _ = check_face_safe_crop(im, target_w=target_w, target_h=target_h, prefer_upper_shift=prefer_upper_shift)
    return cropped


def render_split_pair_4x5(
    im1: Image.Image,
    im2: Image.Image,
    split_mode: str = "auto",
) -> Image.Image:
    """
    2장의 사진을 1080x1350 (4:5) 풀블리드 분할 카드로 합성합니다.
    - 상하 2단 시네마 컷 ('split_v' / 'horizontal' / 가로 와이드 2장 auto):
      1080x675 상단 + 1080x675 하단, 가운데 3px 흰색 가로선
    - 좌우 2분할 컷 ('split_h' / 'vertical' / 세로 인물 2장 auto):
      540x1350 좌측 + 540x1350 우측, 가운데 3px 흰색 세로선
    """
    w1, h1 = im1.size
    w2, h2 = im2.size
    mode_norm = str(split_mode or "auto").strip().lower()
    if mode_norm in ("split_v", "horizontal", "top_bottom", "tb"):
        use_horizontal = True
    elif mode_norm in ("split_h", "vertical", "left_right", "lr"):
        use_horizontal = False
    else:
        if (w1 > h1) and (w2 > h2):
            use_horizontal = True
        else:
            _, safe1 = check_face_safe_crop(im1, CARD_W // 2, CARD_H)
            _, safe2 = check_face_safe_crop(im2, CARD_W // 2, CARD_H)
            use_horizontal = not (safe1 and safe2)

    canvas = Image.new("RGB", (CARD_W, CARD_H))
    d = ImageDraw.Draw(canvas)

    if use_horizontal:
        half_h = CARD_H // 2  # 675
        top_im = render_face_aware_cover(im1, CARD_W, half_h)
        bot_im = render_face_aware_cover(im2, CARD_W, CARD_H - half_h, prefer_upper_shift=True)
        canvas.paste(top_im, (0, 0))
        canvas.paste(bot_im, (0, half_h))
        d.line([(0, half_h), (CARD_W, half_h)], fill=(255, 255, 255), width=3)
    else:
        half_w = CARD_W // 2  # 540
        left_im = render_face_aware_cover(im1, half_w, CARD_H)
        right_im = render_face_aware_cover(im2, CARD_W - half_w, CARD_H)
        canvas.paste(left_im, (0, 0))
        canvas.paste(right_im, (half_w, 0))
        d.line([(half_w, 0), (half_w, CARD_H)], fill=(255, 255, 255), width=3)

    return canvas
