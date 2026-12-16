#!/usr/bin/env python3
"""
face_guard.py — news-carousel-v1 3단계 비율 자동 선택 & 인물 우선 풀블리드 크롭 모듈
- 검은 빈 공간 0%, 블러 액자 0%, 인물 잘림 0%
- 고유 사진 평균 가로/세로 비율에 따라 1080x720(3:2) / 1080x1080(1:1) / 1080x1350(4:5) 자동 선택
- OpenCV 정면·측면 얼굴 검출기 기준으로 모든 사람의 얼굴·머리가 화면 상단 70% 안에 들도록 풀블리드 크롭
"""

from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image

CARD_W = 1080
CARD_H_LANDSCAPE = 720   # 3:2
CARD_H_SQUARE = 1080     # 1:1
CARD_H_PORTRAIT = 1350   # 4:5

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


def _resolve_photo_path(raw_path: str, base_dir: Path) -> Optional[Path]:
    if not raw_path:
        return None
    p = Path(raw_path)
    if p.exists():
        return p
    if not p.is_absolute():
        cand = base_dir / p
        if cand.exists():
            return cand
        skill_dir = Path(__file__).resolve().parent.parent
        cand2 = skill_dir / p
        if cand2.exists():
            return cand2
    return None


def determine_carousel_canvas_size(bible: dict, base_dir: Path) -> Tuple[int, int]:
    """
    고유 사진들의 가로/세로 비율 평균을 계산해 게시물 전체 캔버스 크기를 결정합니다:
    - 평균 비율 >= 1.25: 1080 x 720 (3:2 가로형)
    - 0.90 <= 평균 비율 < 1.25: 1080 x 1080 (1:1 정사각형)
    - 평균 비율 < 0.90: 1080 x 1350 (4:5 세로형)
    """
    ratios: List[float] = []
    seen = set()

    for sl in bible.get("slides", []):
        paths = []
        if isinstance(sl.get("image_paths"), list) and sl["image_paths"]:
            paths.extend(str(p) for p in sl["image_paths"] if p)
        elif sl.get("image_path"):
            paths.append(str(sl["image_path"]))
        for rp in paths:
            p = _resolve_photo_path(rp, base_dir)
            if not p:
                continue
            key = str(p.resolve())
            if key in seen:
                continue
            seen.add(key)
            try:
                with Image.open(p) as im:
                    w, h = im.size
                if h > 0:
                    ratios.append(w / h)
            except Exception:
                pass

    if not ratios:
        return CARD_W, CARD_H_PORTRAIT

    avg_ratio = sum(ratios) / len(ratios)
    if avg_ratio >= 1.25:
        return CARD_W, CARD_H_LANDSCAPE
    if avg_ratio >= 0.90:
        return CARD_W, CARD_H_SQUARE
    return CARD_W, CARD_H_PORTRAIT


def render_face_aware_cover(
    im: Image.Image,
    card_w: int = CARD_W,
    card_h: int = CARD_H_LANDSCAPE,
) -> Image.Image:
    """
    100% 풀블리드(cover) 크롭:
    - 사진 아래/사방에 검은 빈 공간이나 블러 액자 없이 위끝(y=0)~아래끝(y=card_h)까지 꽉 채웁니다.
    - OpenCV 얼굴 인식 좌표를 기준으로 모든 사람의 얼굴·머리 윗부분이 화면 상단 70% 안에
      온전히 들어가도록 가로·세로 크롭 위치를 자동 보정합니다.
    """
    src = im.convert("RGB")
    sw, sh = src.size
    faces = detect_faces(src)

    scale = max(card_w / max(1, sw), card_h / max(1, sh))
    nw = max(card_w, int(round(sw * scale)))
    nh = max(card_h, int(round(sh * scale)))
    resized = src.resize((nw, nh), Image.Resampling.LANCZOS)

    max_x = max(0, nw - card_w)
    max_y = max(0, nh - card_h)

    if faces:
        # 모든 검출 얼굴을 감싸는 전체 영역(union)
        min_fx = min(f[0] for f in faces) * scale
        min_fy = min(f[1] for f in faces) * scale
        max_fx2 = max(f[0] + f[2] for f in faces) * scale
        max_fy2 = max(f[1] + f[3] for f in faces) * scale
        max_fh = max(f[3] for f in faces) * scale

        # 가로 중심: 모든 얼굴 union의 중심을 캔버스 가로 중앙에 맞춤
        union_cx = (min_fx + max_fx2) / 2.0
        left = max(0, min(max_x, int(round(union_cx - card_w / 2.0))))

        # 세로 위치: 머리 위 여백(0.45*fh)이 상단에 잘리지 않고,
        # 얼굴 하단(max_fy2)이 화면 상단 70% 안에 들도록 보정
        head_top = max(0.0, min_fy - max_fh * 0.45)
        target_head_y = card_h * 0.08
        top = int(round(head_top - target_head_y))

        # 만약 얼굴 하단이 0.70 * card_h 아래로 내려가면 위로 끌어올림(단, head_top이 잘리지 않는 선에서)
        if (max_fy2 - top) > card_h * 0.70:
            needed_top = int(round(max_fy2 - card_h * 0.70))
            top = min(needed_top, int(round(head_top)))

        top = max(0, min(max_y, top))
    else:
        left = max_x // 2
        # 얼굴 미검출 시에도 상단 기준(Top-Anchor: 12%)으로 머리 잘림 방지
        top = min(max_y, int(round(max_y * 0.12)))

    return resized.crop((left, top, left + card_w, top + card_h))
