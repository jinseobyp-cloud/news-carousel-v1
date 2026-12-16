#!/usr/bin/env python3
"""
face_guard.py — news-carousel-v1 무잘림·무블러 1:1 / 4:5 자동 선택 및 상단 밀착 배치 모듈
- 블러 배경·축소 액자 프레임 완전 금지 (블러 0%, 액자 0%, 인물·사진 잘림 0%)
- 가로 사진 과반수 기사: 1080x1080 (1:1) 캔버스 + 딥블랙(#0B0C0F) 바탕 + 상단(y=0) 풀폭 밀착 + 하단 110px 자연 그라데이션
- 세로 사진 과반수 기사: 1080x1350 (4:5) 캔버스 + 상단 기준(Top-Anchor) 인물 보호 배치
"""

from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw

CARD_W = 1080
CARD_H_SQUARE = 1080
CARD_H_PORTRAIT = 1350
DEEP_BLACK = (11, 12, 15)  # #0B0C0F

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
    min_dim = max(32, int(round(min(w, h) * 0.055)))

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
    게시물에 포함된 고유 사진들의 가로·세로 비율을 검사합니다.
    - 가로 사진(width > height)이 과반수이면 (1080, 1080) [1:1]
    - 세로 사진(height >= width)이 과반수이면 (1080, 1350) [4:5]
    """
    landscape_cnt = 0
    portrait_cnt = 0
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
                if w > h:
                    landscape_cnt += 1
                else:
                    portrait_cnt += 1
            except Exception:
                pass

    if landscape_cnt > portrait_cnt:
        return CARD_W, CARD_H_SQUARE
    return CARD_W, CARD_H_PORTRAIT


def render_top_bleed_with_gradient(
    im: Image.Image,
    card_w: int = CARD_W,
    card_h: int = CARD_H_SQUARE,
    bg_color: Tuple[int, int, int] = DEEP_BLACK,
    fade_height: int = 110,
    max_photo_h_ratio: float = 1.0,
) -> Tuple[Image.Image, int]:
    """
    경우 A (무잘림 상단 밀착 + 하단 자연 그라데이션):
    - 캔버스 바탕을 딥블랙(#0B0C0F) 단색으로 채운 뒤,
    - 원본 사진을 위쪽 끝(y=0)과 좌우 끝(x=0~card_w)에 여백 없이 100% 원본 비율 그대로 밀착 배치합니다.
    - 사진 맨 아래쪽 끝부분(fade_height px)에만 투명 -> #0B0C0F 부드러운 그라데이션을 입혀 경계선을 자연스럽게 연결합니다.
    반환값: (합성된 RGB 이미지, 사진 하단 Y좌표)
    """
    src = im.convert("RGB")
    sw, sh = src.size

    # 가로폭(card_w)에 100% 맞춰 원본 비율 유지
    nw = card_w
    nh = max(1, int(round(sh * (card_w / max(1, sw)))))

    # 만약 사진 높이가 캔버스 높이를 넘을 경우(예: 1:1 캔버스에 세로 사진)에는
    # 가로 사진이 아니므로 상단 기준(Top-Anchor) 꽉 찬 배치로 처리
    if nh > int(round(card_h * max_photo_h_ratio)):
        cropped = render_top_anchor_cover(src, card_w=card_w, card_h=card_h)
        return cropped, card_h

    resized = src.resize((nw, nh), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", (card_w, card_h), (*bg_color, 255))
    canvas.paste(resized.convert("RGBA"), (0, 0))

    # 사진 맨 아래쪽 fade_height px에만 투명 -> #0B0C0F 그라데이션 적용
    fh = min(fade_height, max(40, nh // 3))
    fade_start = max(0, nh - fh)
    strip = Image.new("RGBA", (1, nh), (0, 0, 0, 0))
    spx = strip.load()
    for y in range(fade_start, nh):
        t = (y - fade_start) / max(1, nh - 1 - fade_start)
        eased = t ** 1.35
        a = int(round(255 * min(1.0, max(0.0, eased))))
        spx[0, y] = (*bg_color, a)
    grad = strip.resize((card_w, nh), Image.Resampling.NEAREST)
    canvas.alpha_composite(grad, (0, 0))

    return canvas.convert("RGB"), nh


def render_top_anchor_cover(
    im: Image.Image,
    card_w: int = CARD_W,
    card_h: int = CARD_H_PORTRAIT,
) -> Image.Image:
    """
    경우 B (세로 사진 Top-Anchor 풀블리드):
    정중앙 크롭을 금지하고 사진 맨 위(머리·얼굴 상단)를 기준으로 맞추며,
    얼굴이 있을 경우 가로 중심을 얼굴 X좌표로 이동시켜 절대 머리/얼굴이 잘리지 않게 합니다.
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
        fx, fy, fw, fh = max(faces, key=lambda b: b[2] * b[3])
        face_cx_ratio = (fx + fw / 2.0) / max(1, sw)
        left = max(0, min(max_x, int(round(nw * face_cx_ratio - card_w / 2.0))))
        # 머리 위 여백이 넉넉하도록 상단 기준(Top-Anchor) 배치
        head_top = max(0.0, fy * scale - fh * scale * 0.45)
        top = max(0, min(max_y, int(round(head_top - 90))))
    else:
        left = max_x // 2
        top = 0  # Top-Anchor: 무조건 맨 위 기준

    return resized.crop((left, top, left + card_w, top + card_h))


def compose_magazine_background(
    im: Image.Image,
    card_w: int,
    card_h: int,
    is_cover_blur_only: bool = False,
) -> Tuple[Image.Image, str, int]:
    """
    블러 0%, 액자 0%, 잘림 0% 배경 생성:
    - 가로 사진(width > height)은 무조건 y=0 상단 풀폭 밀착 + 하단 110px #0B0C0F 자연 그라데이션('top_bleed')
    - 세로 사진(height >= width)은 Top-Anchor 풀블리드('top_anchor')
    반환값: (RGB 이미지, 모드 문자열, 사진 하단 Y좌표)
    """
    if is_cover_blur_only:
        return render_top_anchor_cover(im, card_w=card_w, card_h=card_h), "top_anchor", card_h

    sw, sh = im.size
    if sw > sh:
        bg, photo_bot = render_top_bleed_with_gradient(im, card_w=card_w, card_h=card_h, fade_height=110)
        return bg, "top_bleed", photo_bot

    return render_top_anchor_cover(im, card_w=card_w, card_h=card_h), "top_anchor", card_h
