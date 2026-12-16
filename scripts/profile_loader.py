#!/usr/bin/env python3
"""
profile_loader.py — news-carousel-v1 개인 프로필/로고 로더
우선순위:
1. local_profile/profile.json (각 PC 전용, GitHub 업로드 제외)
2. local_profile.example/profile.example.json (견본 기본값)
3. 내장 안전 기본값
"""

import json
from pathlib import Path
from typing import Dict, Optional

SKILL_DIR = Path(__file__).resolve().parent.parent
LOCAL_PROFILE_DIR = SKILL_DIR / "local_profile"
LOCAL_PROFILE_JSON = LOCAL_PROFILE_DIR / "profile.json"
EXAMPLE_PROFILE_JSON = SKILL_DIR / "local_profile.example" / "profile.example.json"

DEFAULT_PROFILE: Dict[str, str] = {
    "channel_handle": "@your_instagram_id",
    "brand_label": "your_brand_name",
    "channel_name_ko": "내 채널 한글 이름",
    "wordmark_left": "your",
    "wordmark_right": "mag",
    "initials": "YM",
    "logo_path": "local_profile/channel_logo.png",
    "logo_dark_path": "local_profile/channel_logo_dark.png",
}


def load_local_profile() -> Dict[str, str]:
    """local_profile/profile.json을 우선 읽고, 없으면 견본/기본값을 반환합니다."""
    prof = dict(DEFAULT_PROFILE)
    for candidate in (EXAMPLE_PROFILE_JSON, LOCAL_PROFILE_JSON):
        if candidate.exists():
            try:
                data = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    for k, v in data.items():
                        if v is not None and str(v).strip() != "":
                            prof[k] = str(v).strip()
            except Exception:
                pass
    return prof


def get_profile_logo_path(dark: bool = False) -> Optional[Path]:
    """local_profile/ 폴더의 채널 로고 PNG 경로를 반환합니다. 없으면 None."""
    prof = load_local_profile()
    key = "logo_dark_path" if dark else "logo_path"
    filename = "channel_logo_dark.png" if dark else "channel_logo.png"

    candidates = []
    raw = (prof.get(key) or "").strip()
    if raw:
        p = Path(raw)
        candidates.append(p if p.is_absolute() else SKILL_DIR / p)
    candidates.append(LOCAL_PROFILE_DIR / filename)
    candidates.append(SKILL_DIR / "assets" / "logos" / filename)

    for c in candidates:
        if c.exists():
            return c
    return None
