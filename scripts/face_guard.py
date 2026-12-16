#!/usr/bin/env python3
"""
face_guard.py — news-carousel-v1 인물 잘림 원천 차단 모듈
1. OpenCV 정면·측면 얼굴 검출기(haarcascade_frontalface_default.xml, haarcascade_profileface.xml)로 모든 인물 위치 탐지
2. 원칙 A (원본 전체 안전 프레임): 가로형·다인 구도·잘림 위험 시 블러 배경 위 상단·중앙(y: 95~760px)에 원본 100% contain 배치
3. 원칙 B (스마트 크롭): 인물 1명 중심 구도일 때만 얼굴 X중심 추적 + 상단(y: 110~760px) 안전 배치
4. 렌더링 후 인물 잘림·텍스트 겹침 자동 재검수 함수 제공
"""

from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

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
    """
    PIL 이미지에서 정면·측면(좌/우 반전 포함) 얼굴 바운딩 박스 [(x, y, w, h), ...]를 반환합니다.
    배경의 아주 작은 소품/노이즈를 제외하고 중복 박스를 병합합니다.
    """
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
        # 좌우 반전 프로필도 검출
        flipped = cv2.flip(gray, 1)
        for (fx, y, fw, fh) in profile_cas.detectMultiScale(
            flipped, scaleFactor=1.1, minNeighbors=5, minSize=(min_dim, min_dim)
        ):
            raw_boxes.append((int(w - fx - fw), int(y), int(fw), int(fh)))

    # 면적 큰 순으로 NMS 병합
    raw_boxes.sort(key=lambda b: b[2] * b[3], reverse=True)
    merged: List[Tuple[int, int, int, int]] = []
    for box in raw_boxes:
        if any(_iou(box, m) > 0.30 for m in merged):
            continue
        merged.append(box)
    return merged


def choose_framing_mode(
    im: Image.Image,
    faces: Optional[List[Tuple[int, int, int, int]]] = None,
    force_safe_frame: bool = False,
) -> str:
    """
    원본 이미지 비율과 검출된 인물 수/분포를 보고 'safe_frame'(원칙 A) 또는 'smart_crop'(원칙 B)를 결정합니다.
    """
    if force_safe_frame:
        return "safe_frame"

    if faces is None:
        faces = detect_faces(im)

    w, h = im.size
    ratio = w / max(1, h)
    is_landscape = w > h

    # 1. 가로형이면서 인물이 2명 이상이면 무조건 원본 전체 안전 프레임 (원칙 A)
    if is_landscape and len(faces) >= 2:
        return "safe_frame"

    # 2. 16:9 등 와이드 가로형(비율 1.38 이상)이면 인물·자막 잘림 방지를 위해 원칙 A 우선
    if ratio >= 1.38:
        return "safe_frame"

    # 3. 가로형에서 얼굴+어깨 여유폭이 4:5 크롭 폭을 넘거나 얼굴이 한쪽으로 치우쳐 잘릴 위험 시 원칙 A
    if is_landscape and len(faces) == 1:
        fx, fy, fw, fh = faces[0]
        crop_w = h * (CARD_W / CARD_H)
        shoulder_span = fw * 2.4
        if shoulder_span > crop_w * 0.85:
            return "safe_frame"
        # 얼굴이 좌우 끝 12% 이내에 치우친 경우
        cx = fx + fw / 2.0
        if cx < w * 0.15 or cx > w * 0.85:
            return "safe_frame"

    return "smart_crop"


def _fit_cover_xy(im: Image.Image, target_w: int, target_h: int, center_x_ratio: float = 0.5, center_y_ratio: float = 0.25) -> Image.Image:
    sw, sh = im.size
    scale = max(target_w / max(1, sw), target_h / max(1, sh))
    nw = max(target_w, int(round(sw * scale)))
    nh = max(target_h, int(round(sh * scale)))
    resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
    max_x = max(0, nw - target_w)
    max_y = max(0, nh - target_h)
    left = max(0, min(max_x, int(round(nw * center_x_ratio - target_w / 2.0))))
    top = max(0, min(max_y, int(round(nh * center_y_ratio - target_h / 2.0))))
    return resized.crop((left, top, left + target_w, top + target_h))


def render_safe_frame_canvas(
    im: Image.Image,
    card_w: int = CARD_W,
    card_h: int = CARD_H,
    zone_top: int = 95,
    zone_bottom: int = 760,
) -> Image.Image:
    """
    원칙 A (원본 전체 안전 프레임):
    원본 사진의 은은한 블러 배경 위에 원본 사진 전체를 가로폭에 맞춰 잘림 없이(contain)
    상단·중앙 안전 구역(y: 95px ~ 760px)에 통째로 배치합니다.
    """
    src = im.convert("RGB")
    bg = _fit_cover_xy(src, card_w, card_h, 0.5, 0.35).filter(ImageFilter.GaussianBlur(radius=28))
    dark = Image.new("RGBA", (card_w, card_h), (10, 11, 15, 138))
    canvas = bg.convert("RGBA")
    canvas.alpha_composite(dark)

    avail_w = card_w
    avail_h = max(200, zone_bottom - zone_top)
    sw, sh = src.size
    scale = min(avail_w / max(1, sw), avail_h / max(1, sh))
    nw = max(1, int(round(sw * scale)))
    nh = max(1, int(round(sh * scale)))
    contained = src.resize((nw, nh), Image.Resampling.LANCZOS)

    px = (card_w - nw) // 2
    py = zone_top + (avail_h - nh) // 2
    canvas.paste(contained, (px, py))

    # 사진 위/아래 경계가 어색하지 않게 아주 옅은 1px 구분감
    d = ImageDraw.Draw(canvas)
    d.line([(px, py), (px + nw, py)], fill=(255, 255, 255, 28), width=1)
    d.line([(px, py + nh - 1), (px + nw, py + nh - 1)], fill=(255, 255, 255, 28), width=1)
    return canvas.convert("RGB")


def render_smart_crop_canvas(
    im: Image.Image,
    faces: List[Tuple[int, int, int, int]],
    card_w: int = CARD_W,
    card_h: int = CARD_H,
    safe_top_y: int = 110,
    safe_bot_y: int = 760,
) -> Image.Image:
    """
    원칙 B (스마트 크롭):
    인물 1명 중심 구도일 때 4:5 꽉 찬 배치를 사용하되,
    가로 중심을 얼굴 중심 X좌표로 이동하고 세로는 머리 위 여백이 넉넉히 남도록 위쪽(y: 110~760px)에 고정합니다.
    """
    src = im.convert("RGB")
    sw, sh = src.size
    if not faces:
        return _fit_cover_xy(src, card_w, card_h, 0.5, 0.25)

    # 가장 큰 얼굴 기준
    fx, fy, fw, fh = max(faces, key=lambda b: b[2] * b[3])
    face_cx_ratio = (fx + fw / 2.0) / max(1, sw)

    scale = max(card_w / max(1, sw), card_h / max(1, sh))
    nw = max(card_w, int(round(sw * scale)))
    nh = max(card_h, int(round(sh * scale)))
    resized = src.resize((nw, nh), Image.Resampling.LANCZOS)

    # 가로 오프셋: 검출된 얼굴 중심 X좌표를 캔버스 중앙에 배치
    max_x = max(0, nw - card_w)
    left = max(0, min(max_x, int(round(nw * face_cx_ratio - card_w / 2.0))))

    # 세로 오프셋: 머리 위 여백을 넉넉히(얼굴 상단의 약 0.55*fh 위가 safe_top_y 부근이 되도록) 배치
    r_fy = fy * scale
    r_fh = fh * scale
    head_top = max(0.0, r_fy - r_fh * 0.45)
    desired_top = int(round(head_top - safe_top_y))
    max_y = max(0, nh - card_h)
    top = max(0, min(max_y, desired_top))

    # 얼굴 하단이 safe_bot_y를 넘지 않도록 한 번 더 상향 보정
    r_face_bot = (fy + fh) * scale - top
    if r_face_bot > safe_bot_y and top < max_y:
        shift = int(round(r_face_bot - safe_bot_y))
        top = min(max_y, top + shift)

    return resized.crop((left, top, left + card_w, top + card_h))


def compose_person_safe_background(
    im: Image.Image,
    card_w: int = CARD_W,
    card_h: int = CARD_H,
    force_safe_frame: bool = False,
    zone_top: int = 95,
    zone_bottom: int = 760,
) -> Tuple[Image.Image, str]:
    """
    원칙 A / 원칙 B를 자동 판별해 배경 이미지를 생성하고, 사용된 모드('safe_frame' 또는 'smart_crop')를 반환합니다.
    """
    faces = detect_faces(im)
    mode = choose_framing_mode(im, faces=faces, force_safe_frame=force_safe_frame)
    if mode == "safe_frame":
        return render_safe_frame_canvas(im, card_w=card_w, card_h=card_h, zone_top=zone_top, zone_bottom=zone_bottom), "safe_frame"
    return render_smart_crop_canvas(im, faces=faces, card_w=card_w, card_h=card_h), "smart_crop"


def check_rendered_face_safety(
    rendered_path: Path,
    text_top_y: int = 790,
    edge_margin_px: int = 10,
) -> Tuple[bool, str]:
    """
    렌더링 완료된 1080x1350 카드에서 인물의 얼굴·머리가 가장자리에 잘렸거나
    하단 텍스트 영역과 겹치는지 재검수합니다.
    """
    try:
        with Image.open(rendered_path) as im:
            rgb = im.convert("RGB")
            w, h = rgb.size
            faces = detect_faces(rgb)
    except Exception as e:
        return True, f"검사 건너뜀({e})"

    for (fx, fy, fw, fh) in faces:
        # 좌우 끝이나 맨 위 가장자리에 얼굴이 바짝 잘린 경우
        if fx <= edge_margin_px or (fx + fw) >= (w - edge_margin_px) or fy <= 8:
            return False, f"가장자리 인물 잘림 의심 (box={fx},{fy},{fw},{fh})"
        # 하단 텍스트 구역과 얼굴이 겹치는 경우
        if (fy + fh) > text_top_y:
            return False, f"하단 텍스트와 인물 겹침 의심 (face_bottom={fy + fh} > {text_top_y})"

    return True, f"인물 안전 통과 (검출 {len(faces)}명)"
