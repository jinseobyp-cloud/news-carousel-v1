#!/usr/bin/env python3
"""
face_guard.py — news-carousel-v1 4:5 (1080x1350) 전용 인물 보호 풀블리드 모듈
- 캔버스 규격 1080x1350 (4:5) 절대 고정 (3:2 / 1:1 / 블러 액자 / 검은 여백 완전 금지)
- 3가지 풀블리드 배치:
  1. 단일 이미지 (세로 사진 또는 1인 단독 사진): 1080x1350 얼굴 X중심 추적 + 머리 위 여백 확보 풀블리드
  2. 세로 인물 사진 2장 조합: 좌우 2분할 (540x1350 좌 + 540x1350 우, 가운데 3px 흰색 세로선)
  3. 가로 와이드/2인 사진 2장 조합: 상하 2단 분할 (1080x675 상 + 1080x675 하, 가운데 3px 흰색 가로선)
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


def render_face_aware_cover(
    im: Image.Image,
    target_w: int = CARD_W,
    target_h: int = CARD_H,
) -> Image.Image:
    """
    100% 풀블리드(cover) 크롭:
    - OpenCV 얼굴 인식으로 검출된 얼굴의 X좌표를 가로 중심으로 맞추고,
      머리 위 여백이 확보되도록 세로 위치를 상단 기준으로 보정합니다.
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

    if faces:
        # 2명 이상이면 전체 얼굴 union 중심, 1명이면 가장 큰 얼굴 중심
        if len(faces) == 1:
            fx, fy, fw, fh = faces[0]
            cx = (fx + fw / 2.0) * scale
            min_fy = fy * scale
            max_fy2 = (fy + fh) * scale
            max_fh = fh * scale
        else:
            min_fx = min(f[0] for f in faces) * scale
            max_fx2 = max(f[0] + f[2] for f in faces) * scale
            cx = (min_fx + max_fx2) / 2.0
            min_fy = min(f[1] for f in faces) * scale
            max_fy2 = max(f[1] + f[3] for f in faces) * scale
            max_fh = max(f[3] for f in faces) * scale

        left = max(0, min(max_x, int(round(cx - target_w / 2.0))))
        head_top = max(0.0, min_fy - max_fh * 0.42)
        top = int(round(head_top - target_h * 0.08))
        if (max_fy2 - top) > target_h * 0.72:
            top = min(int(round(max_fy2 - target_h * 0.72)), int(round(head_top)))
        top = max(0, min(max_y, top))
    else:
        left = max_x // 2
        top = min(max_y, int(round(max_y * 0.12)))

    return resized.crop((left, top, left + target_w, top + target_h))


def render_split_pair_4x5(
    im1: Image.Image,
    im2: Image.Image,
    split_mode: str = "auto",
) -> Image.Image:
    """
    2장의 사진을 1080x1350 (4:5) 풀블리드 분할 카드로 합성합니다.
    - 두 사진이 가로 와이드(w > h)이거나 split_mode == 'horizontal':
      상하 2단 분할 (1080x675 상단 + 1080x675 하단, 가운데 3px 흰색 가로선)
    - 세로 사진이거나 split_mode == 'vertical':
      좌우 2분할 (540x1350 좌측 + 540x1350 우측, 가운데 3px 흰색 세로선)
    """
    w1, h1 = im1.size
    w2, h2 = im2.size
    if split_mode == "auto":
        use_horizontal = (w1 > h1) and (w2 > h2)
    else:
        use_horizontal = (split_mode == "horizontal")

    canvas = Image.new("RGB", (CARD_W, CARD_H))
    d = ImageDraw.Draw(canvas)

    if use_horizontal:
        half_h = CARD_H // 2  # 675
        top_im = render_face_aware_cover(im1, CARD_W, half_h)
        bot_im = render_face_aware_cover(im2, CARD_W, CARD_H - half_h)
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
