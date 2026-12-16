#!/usr/bin/env python3
"""
exif_utils.py — news-carousel-v1 인스타그램·갤러리 순차 정렬용 EXIF / 파일 시간 주입 도구
- 순수 Pillow `Image.Exif()`만 사용하여 외부 라이브러리 오류 없이 작동한다.
- slide_01.jpg를 가장 최신 시각(T)으로 두고, slide_02.jpg = T-10초, slide_03.jpg = T-20초 ...
  형태로 10초씩 이전 시각을 기록해 최신순 갤러리에서 왼쪽 위부터 1 -> 2 -> 3 순서로 정렬되게 한다.
"""

import datetime
import os
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image

TAG_DATETIME = 0x0132
TAG_EXIF_IFD = 0x8769
TAG_DATETIME_ORIGINAL = 0x9003
TAG_DATETIME_DIGITIZED = 0x9004


def slide_datetime(base_dt: datetime.datetime, slide_index_1based: int, step_seconds: int = 10) -> datetime.datetime:
    """1번 카드는 base_dt, 2번은 -10초, 3번은 -20초 ..."""
    offset = max(0, int(slide_index_1based) - 1) * int(step_seconds)
    return base_dt - datetime.timedelta(seconds=offset)


def build_exif_bytes(dt: datetime.datetime) -> bytes:
    """DateTime(0x0132), DateTimeOriginal(0x9003), DateTimeDigitized(0x9004) EXIF 바이트 생성."""
    dt_str = dt.strftime("%Y:%m:%d %H:%M:%S")
    exif = Image.Exif()
    exif[TAG_DATETIME] = dt_str
    # 표준 EXIF IFD (0x8769) 내부에 Original / Digitized 기록 (iOS/Android/Windows/Instagram 호환)
    exif_ifd = exif.get_ifd(TAG_EXIF_IFD)
    exif_ifd[TAG_DATETIME_ORIGINAL] = dt_str
    exif_ifd[TAG_DATETIME_DIGITIZED] = dt_str
    # 단순 루트 태그 조회 리더 호환을 위해 상위에도 병기
    exif[TAG_DATETIME_ORIGINAL] = dt_str
    exif[TAG_DATETIME_DIGITIZED] = dt_str
    return exif.tobytes()


def set_file_mtime(filepath: Path, dt: datetime.datetime) -> None:
    """OS 파일 접근/수정 시각을 EXIF 촬영 일시와 동일하게 동기화."""
    ts = dt.timestamp()
    os.utime(str(filepath), (ts, ts))


def save_jpg_with_exif(img: Image.Image, dst: Path, dt: datetime.datetime, quality: int = 94) -> Path:
    """JPEG 저장 시 순차 EXIF 바이트와 OS 파일 시간을 동시에 주입."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    exif_bytes = build_exif_bytes(dt)
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False, dir=str(dst.parent)) as tf:
        tmp_path = Path(tf.name)
    try:
        img.convert("RGB").save(
            tmp_path,
            "JPEG",
            quality=quality,
            subsampling=0,
            exif=exif_bytes,
        )
        try:
            os.replace(str(tmp_path), str(dst))
        except OSError:
            import shutil
            shutil.copyfile(str(tmp_path), str(dst))
        set_file_mtime(dst, dt)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
    return dst


def stamp_slides_in_dir(
    out_dir: Path,
    base_dt: Optional[datetime.datetime] = None,
    step_seconds: int = 10,
) -> List[Tuple[str, str]]:
    """폴더 내 slide_01.jpg ~ slide_0N.jpg 파일에 순차 EXIF 및 OS 파일 시간을 주입."""
    base = base_dt or datetime.datetime.now().replace(microsecond=0)
    slide_paths = sorted(p for p in out_dir.glob("slide_*.jpg") if p.is_file())
    results: List[Tuple[str, str]] = []
    for i, sp in enumerate(slide_paths, 1):
        dt = slide_datetime(base, i, step_seconds=step_seconds)
        with Image.open(sp) as im:
            im.load()
            save_jpg_with_exif(im, sp, dt, quality=94)
        results.append((sp.name, dt.strftime("%Y:%m:%d %H:%M:%S")))
    return results
