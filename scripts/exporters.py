#!/usr/bin/env python3
"""
exporters.py — news-carousel-v1 캡션·고정댓글·출처·권리 증빙 내보내기 모듈
"""

import argparse
import datetime
import json
import os
import shutil
import tempfile
from pathlib import Path
from profile_loader import get_profile_logo_path, load_local_profile

DEFAULT_OUTPUT_ROOT = Path(r"E:\인스타 카드뉴스\완성본")


def safe_write_text(text: str, dst: Path) -> Path:
    """OneDrive/Windows 파일 잠금 오류를 방지하는 안전 텍스트 저장."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False, dir=str(dst.parent)) as tf:
        tf.write(text)
        tmp = Path(tf.name)
    try:
        try:
            os.replace(tmp, dst)
        except PermissionError:
            shutil.copy2(tmp, dst)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return dst


def resolve_output_dir(bible: dict) -> Path:
    root = Path(bible.get("render", {}).get("output_root") or DEFAULT_OUTPUT_ROOT)
    folder = f"{bible['date']}_{bible['category']}_{bible['slug']}"
    return root / folder / "ko"


def export_all(bible_path: Path) -> Path:
    bible = json.loads(bible_path.read_text(encoding="utf-8"))
    out_dir = resolve_output_dir(bible)
    ev_dir = out_dir / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)

    # 1. 인스타그램 캡션
    caption = bible.get("caption", "").strip()
    tags = " ".join(h if h.startswith("#") else f"#{h}" for h in bible.get("hashtags", []))
    cap_body = f"{caption}\n\n{tags}".strip() + "\n" if tags else caption + "\n"
    safe_write_text(cap_body, out_dir / "instagram_caption_ko.txt")

    # 2. 고정 댓글
    pinned = bible.get("pinned_comment", "출처와 핵심 수치는 본문 마지막 장에서 다시 확인하실 수 있습니다.").strip() + "\n"
    safe_write_text(pinned, out_dir / "pinned_comment_ko.txt")

    # 3. 출처 증빙 (evidence/sources.json)
    sources_doc = {
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "project": f"{bible['date']}_{bible['category']}_{bible['slug']}",
        "title": bible["title"],
        "sources": bible.get("sources", []),
    }
    safe_write_text(json.dumps(sources_doc, ensure_ascii=False, indent=2), ev_dir / "sources.json")

    # 4. 시각 권리 증빙 (evidence/visual_rights.json)
    rights = []
    for sl in bible.get("slides", []):
        entry = {
            "index": sl["index"],
            "visual_mode": sl["visual_mode"],
            "image_path": sl.get("image_path", ""),
            "image_license": sl.get("image_license", "N/A (pure typography or AI editorial)"),
            "ai_prompt_present": bool(sl.get("ai_prompt")),
            "real_person_depiction": sl["visual_mode"] == "press_photo",
        }
        if sl["visual_mode"] == "press_photo":
            entry["photo_outlet"] = sl.get("photo_outlet", "")
            entry["photo_credit"] = sl.get("photo_credit", "")
            entry["photo_url"] = sl.get("photo_url", "")
            entry["photo_source_url"] = sl.get("photo_source_url", "")
            entry["original_filename"] = sl.get("original_filename", "")
        rights.append(entry)
    rights_doc = {
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "photo_mode": bible.get("photo_mode") or bible.get("render", {}).get("photo_mode", "ai_editorial"),
        "show_page_badge": bible.get("render", {}).get("show_page_badge", False),
        "slides": rights,
    }
    safe_write_text(json.dumps(rights_doc, ensure_ascii=False, indent=2), ev_dir / "visual_rights.json")

    # 5. 인스타그램 스타일 미리보기 HTML (더블클릭으로 페이지 넘기기 확인!)
    slide_imgs = sorted(p.name for p in out_dir.glob("slide_*.jpg"))
    if slide_imgs:
        # EXIF DateTimeOriginal이 누락된 슬라이드가 있으면 10초 간격으로 자동 보강 주입
        try:
            from PIL import Image as _PILImage
            from exif_utils import TAG_DATETIME_ORIGINAL, TAG_EXIF_IFD, stamp_slides_in_dir
            missing_exif = False
            for _nm in slide_imgs:
                with _PILImage.open(out_dir / _nm) as _im:
                    _ex = _im.getexif()
                    _ifd = _ex.get_ifd(TAG_EXIF_IFD) if _ex else {}
                    if not (_ifd.get(TAG_DATETIME_ORIGINAL) or _ex.get(TAG_DATETIME_ORIGINAL)):
                        missing_exif = True
                        break
            if missing_exif:
                stamp_slides_in_dir(out_dir, step_seconds=10)
        except Exception:
            pass
        import html as _html
        # local_profile/channel_logo.png 공식 원형 로고 이미지도 미리보기 폴더에 함께 복사하여 헤더에 표시
        official_logo_src = get_profile_logo_path(dark=False)
        head_brand_html = ""
        if official_logo_src is not None and official_logo_src.exists():
            shutil.copy2(official_logo_src, out_dir / "channel_logo.png")
            head_brand_html = '<img src="channel_logo.png" alt="로고" style="width:28px;height:28px;border-radius:50%;object-fit:contain;vertical-align:middle;margin-right:8px;">'
        slides_json = json.dumps(slide_imgs, ensure_ascii=False)
        cap_esc = _html.escape(cap_body.strip())
        pin_esc = _html.escape(pinned.strip())
        title_esc = _html.escape(bible.get("title", "인스타그램 카드뉴스 미리보기"))
        prof = load_local_profile()
        brand_esc = _html.escape(prof.get("brand_label") or prof.get("channel_handle", "").lstrip("@") or "your_brand_name")
        aspect_ratio_css = "4/5"
        first_slide = out_dir / "slide_01.jpg"
        if first_slide.exists():
            try:
                from PIL import Image as _PILImage
                with _PILImage.open(first_slide) as _im0:
                    _w0, _h0 = _im0.size
                if _w0 > 0 and _h0 > 0:
                    aspect_ratio_css = f"{_w0}/{_h0}"
            except Exception:
                pass
        preview_html = f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title_esc} — 인스타 미리보기</title>
<style>
  body {{ margin:0; padding:28px 16px; background:#0f1115; color:#f2f4f8; font-family:"Malgun Gothic","Apple SD Gothic Neo",sans-serif; display:flex; justify-content:center; }}
  .post {{ width:100%; max-width:460px; background:#181b22; border:1px solid #2c313d; border-radius:14px; overflow:hidden; box-shadow:0 18px 48px rgba(0,0,0,.45); }}
  .head {{ display:flex; align-items:center; justify-content:space-between; padding:12px 16px; font-weight:400; font-size:15px; border-bottom:1px solid #252a35; }}
  .badge {{ font-size:12px; color:#ffc947; font-weight:600; }}
  .stage {{ position:relative; width:100%; aspect-ratio:{aspect_ratio_css}; background:#0b0d11; overflow:hidden; }}
  .stage img {{ width:100%; height:100%; object-fit:cover; display:block; user-select:none; }}
  .counter {{ position:absolute; top:12px; right:12px; background:rgba(0,0,0,.62); color:#fff; font-size:12px; font-weight:700; padding:4px 10px; border-radius:999px; }}
  .nav {{ position:absolute; top:50%; transform:translateY(-50%); width:40px; height:40px; border-radius:50%; border:none; background:rgba(0,0,0,.55); color:#fff; font-size:20px; cursor:pointer; display:flex; align-items:center; justify-content:center; }}
  .nav:hover {{ background:rgba(0,0,0,.8); }}
  .prev {{ left:10px; }} .next {{ right:10px; }}
  .dots {{ display:flex; justify-content:center; gap:6px; padding:12px 0 6px; }}
  .dot {{ width:7px; height:7px; border-radius:50%; background:#434a59; cursor:pointer; }}
  .dot.on {{ background:#3b9dff; transform:scale(1.2); }}
  .body {{ padding:8px 16px 16px; font-size:14px; line-height:1.6; }}
  .label {{ font-size:12px; color:#9aa4b8; margin:12px 0 6px; display:flex; justify-content:space-between; align-items:center; }}
  .box {{ background:#11141a; border:1px solid #272c38; border-radius:10px; padding:10px 12px; white-space:pre-wrap; }}
  button.copy {{ background:#2a3140; color:#eef2f8; border:1px solid #3c465c; border-radius:8px; padding:4px 10px; font-size:12px; cursor:pointer; }}
  button.copy:hover {{ background:#384256; }}
  .hint {{ text-align:center; font-size:12px; color:#8691a6; padding:0 0 14px; }}
</style>
</head>
<body>
<div class="post">
  <div class="head"><span style="display:flex;align-items:center;">{head_brand_html}{brand_esc}</span><span class="badge">업로드 전 미리보기</span></div>
  <div class="stage">
    <img id="slide" src="{slide_imgs[0]}" alt="카드 이미지">
    <div class="counter" id="cnt">1 / {len(slide_imgs)}</div>
    <button class="nav prev" onclick="go(-1)" aria-label="이전">‹</button>
    <button class="nav next" onclick="go(1)" aria-label="다음">›</button>
  </div>
  <div class="dots" id="dots"></div>
  <div class="hint">← / → 화살표 키 또는 좌우 버튼으로 넘겨 보세요</div>
  <div class="body">
    <div class="label"><span>본문 캡션</span><button class="copy" onclick="copyText('cap', this)">복사하기</button></div>
    <div class="box" id="cap">{cap_esc}</div>
    <div class="label"><span>고정 댓글</span><button class="copy" onclick="copyText('pin', this)">복사하기</button></div>
    <div class="box" id="pin">{pin_esc}</div>
  </div>
</div>
<script>
const slides = {slides_json};
let idx = 0;
const img = document.getElementById('slide');
const cnt = document.getElementById('cnt');
const dots = document.getElementById('dots');
function render() {{
  img.src = slides[idx];
  cnt.textContent = (idx + 1) + ' / ' + slides.length;
  dots.innerHTML = '';
  slides.forEach((_, i) => {{
    const d = document.createElement('div');
    d.className = 'dot' + (i === idx ? ' on' : '');
    d.onclick = () => {{ idx = i; render(); }};
    dots.appendChild(d);
  }});
}}
function go(delta) {{
  idx = (idx + delta + slides.length) % slides.length;
  render();
}}
document.addEventListener('keydown', e => {{
  if (e.key === 'ArrowLeft') go(-1);
  if (e.key === 'ArrowRight') go(1);
}});
function copyText(id, btn) {{
  navigator.clipboard.writeText(document.getElementById(id).innerText).then(() => {{
    const old = btn.textContent;
    btn.textContent = '복사 완료!';
    setTimeout(() => btn.textContent = old, 1400);
  }});
}}
render();
</script>
</body>
</html>
"""
        safe_write_text(preview_html, out_dir / "preview.html")

    print(f"[내보내기 완료] 캡션·고정댓글·증빙·미리보기 파일 저장: {out_dir}")
    return out_dir


def main():
    ap = argparse.ArgumentParser(description="news-carousel-v1 캡션 및 증빙 내보내기")
    ap.add_argument("bible_json", help="news_bible.json 경로")
    args = ap.parse_args()
    export_all(Path(args.bible_json).resolve())


if __name__ == "__main__":
    main()
