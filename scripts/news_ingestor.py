#!/usr/bin/env python3
"""
news_ingestor.py — news-carousel-v1 최신 뉴스 수집기
모드 A: --auto-trend --category <cat> [--query "키워드"]  (Gemini + Google Search 그라운딩)
모드 B: --input-text <파일경로 또는 텍스트> / --capture-img <이미지경로> (Gemini Vision 사실 추출)
모드 C: --input-url "기사URL"  (trafilatura + Gemini url_context 추출 → 다른 언론사 1~2건 google_search 교차 수집)
"""

import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path
from typing import List

from dotenv import load_dotenv

SKILL_DIR = Path(__file__).resolve().parent.parent
load_dotenv(SKILL_DIR / ".env")

CATEGORY_DESC = {
    "politics": "한국 정치·국회·정부 정책 주요 뉴스",
    "economy": "한국 경제·금리·환율·물가·부동산·증시 주요 뉴스",
    "society": "한국 사회·사건·생활·교육·노동 주요 뉴스",
    "culture": "한국 문화·전시·도서·공연·사회 트렌드 주요 뉴스",
    "entertainment": "한국 연예·영화·드라마 공식 발표 뉴스",
    "variety": "한국 예능·방송·OTT 화제 뉴스",
    "sports": "한국 스포츠·프로야구·축구·국제경기 결과 뉴스",
}

OUTLET_DOMAIN_MAP = {
    "yna.co.kr": "연합뉴스",
    "yonhapnewstv.co.kr": "연합뉴스TV",
    "news1.kr": "뉴스1",
    "newsis.com": "뉴시스",
    "news.kbs.co.kr": "KBS",
    "kbs.co.kr": "KBS",
    "imnews.imbc.com": "MBC",
    "news.sbs.co.kr": "SBS",
    "ytn.co.kr": "YTN",
    "news.jtbc.co.kr": "JTBC",
    "mbn.co.kr": "MBN",
    "asiae.co.kr": "아시아경제",
    "mt.co.kr": "머니투데이",
    "sedaily.com": "서울경제",
    "mk.co.kr": "매일경제",
    "hankyung.com": "한국경제",
    "edaily.co.kr": "이데일리",
    "fnnews.com": "파이낸셜뉴스",
    "heraldcorp.com": "헤럴드경제",
    "chosun.com": "조선일보",
    "joongang.co.kr": "중앙일보",
    "donga.com": "동아일보",
    "hani.co.kr": "한겨레",
    "khan.co.kr": "경향신문",
    "hankookilbo.com": "한국일보",
    "seoul.co.kr": "서울신문",
    "kmib.co.kr": "국민일보",
    "segye.com": "세계일보",
    "munhwa.com": "문화일보",
    "nocutnews.co.kr": "노컷뉴스",
    "ohmynews.com": "오마이뉴스",
    "pressian.com": "프레시안",
    "biz.chosun.com": "조선비즈",
    "news.mt.co.kr": "머니투데이",
    "view.asiae.co.kr": "아시아경제",
    "xportsnews.com": "엑스포츠뉴스",
    "osen.co.kr": "OSEN",
    "sports.chosun.com": "스포츠조선",
    "sports.donga.com": "스포츠동아",
    "sports.khan.co.kr": "스포츠경향",
    "sports.hankooki.com": "스포츠한국",
    "starnewskorea.com": "스타뉴스",
    "mydaily.co.kr": "마이데일리",
    "sportalkorea.com": "스포탈코리아",
    "spochoo.com": "스포츠춘추",
    "isplus.com": "일간스포츠",
    "sportsseoul.com": "스포츠서울",
    "mhnse.com": "MHN스포츠",
    "spotvnews.co.kr": "스포티비뉴스",
    "bntnews.co.kr": "bnt뉴스",
    "slist.kr": "싱글리스트",
    "newsen.com": "뉴스엔",
    "heraldpop.com": "헤럴드POP",
    "tenasia.hankyung.com": "텐아시아",
    "tenasia.co.kr": "텐아시아",
    "joynews24.com": "조이뉴스24",
    "tvreport.co.kr": "TV리포트",
    "celuvmedia.com": "셀럽미디어",
    "stoo.com": "스포츠투데이",
    "etoday.co.kr": "이투데이",
    "enews.imbc.com": "iMBC연예",
    "ent.sbs.co.kr": "SBS연예뉴스",
    "m.entertain.naver.com": "네이버엔터",
    "entertain.naver.com": "네이버엔터",
    "n.news.naver.com": "네이버뉴스",
    "m.sports.naver.com": "네이버스포츠",
    "sports.news.naver.com": "네이버스포츠",
    "v.daum.net": "다음뉴스",
}

BAD_IMAGE_PATTERNS = (
    "ssl.pstatic.net/static/news",
    "static.news.naver.net",
    "nnews_og",
    "og_default",
    "naver_og",
    "newsstand",
    "favicon",
    "daum_logo",
    "daumtop",
    "kakao_og",
    "t1.daumcdn.net/news/201701",
    "watermark",
    "noimage",
    "no_img",
    "no-img",
    "default_img",
    "default_og",
    "placeholder",
    "/logo",
    "_logo",
    "-logo",
    "logo.",
    "/icon",
    "_icon",
    "icon.",
    "/banner",
    "_banner",
    "banner.",
    "avatar",
    "profile",
    "symbol",
    "/ci_",
    "/bi_",
    "btn_",
    "badge",
    "emoji",
    "blank.",
    ".svg",
    ".gif",
    "1x1",
)

PRESS_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
}


def get_gemini_client():
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "여기에_키_입력":
        raise RuntimeError(
            "GEMINI_API_KEY가 설정되지 않았습니다. "
            f"'{SKILL_DIR / '.env'}' 파일에 GEMINI_API_KEY=실제키 형태로 입력해 주세요."
        )
    from google import genai
    return genai.Client(api_key=api_key)


def _generate_with_retry(client, contents, config=None, models=("gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.5-flash")):
    import time
    last_err = None
    for model_name in models:
        for wait_s in (0, 3, 6):
            if wait_s:
                print(f"  [재시도] {model_name} 일시 혼잡 -> {wait_s}초 후 다시 요청합니다...")
                time.sleep(wait_s)
            try:
                kwargs = {"model": model_name, "contents": contents}
                if config is not None:
                    kwargs["config"] = config
                return client.models.generate_content(**kwargs)
            except Exception as e:
                last_err = e
                msg = str(e).upper()
                if "503" in msg or "UNAVAILABLE" in msg or "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                    continue
                break
    raise last_err


def _extract_json_block(text: str) -> dict:
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S)
    raw = m.group(1) if m else text[text.find("{"):text.rfind("}") + 1]
    return json.loads(raw)


def _fetch_google_news_rss(query: str, max_items: int = 4) -> list:
    """Google Search 그라운딩 쿼터가 없을 때 무료 Google News 한국 RSS에서 실제 최신 기사 수집."""
    import urllib.parse
    import urllib.request
    import xml.etree.ElementTree as ET

    q = urllib.parse.quote(query)
    url = f"https://news.google.com/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        xml_data = resp.read()
    root = ET.fromstring(xml_data)
    items = []
    for it in root.findall(".//item")[:max_items]:
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        pub = (it.findtext("pubDate") or "").strip()
        src_el = it.find("source")
        outlet = (src_el.text if src_el is not None and src_el.text else "한국 뉴스").strip()
        if title:
            items.append({"outlet": outlet, "title": title, "url": link, "published_at": pub})
    return items


def ingest_auto_trend(category: str, query: str = "") -> dict:
    from google.genai import types

    client = get_gemini_client()
    today = datetime.date.today().strftime("%Y년 %m월 %d일")
    topic_hint = f"특히 '{query}' 주제로" if query else f"{CATEGORY_DESC[category]} 중 오늘 가장 화제인 이슈 1건을 골라"
    prompt = f"""오늘은 {today}입니다.
{topic_hint} Google 검색을 통해 최신 사실만 확인하고, 최소 2개 이상의 서로 다른 언론사 또는 공식 기관 출처를 포함해 아래 JSON 형식으로만 답하세요.
기자의 주관적 논평은 빼고 확인된 육하원칙·수치·공식 입장만 정리하세요.

```json
{{
  "topic": "이슈 한 줄 제목",
  "category": "{category}",
  "date": "{datetime.date.today().strftime('%Y%m%d')}",
  "source_excerpt": "검색으로 확인한 핵심 사실 요약문(중립적)",
  "facts": ["사실 1 (수치·날짜 포함)", "사실 2", "사실 3"],
  "sources": [
    {{"outlet": "언론사/기관명1", "title": "기사 제목1", "url": "https://...", "published_at": "{datetime.date.today().isoformat()}"}},
    {{"outlet": "언론사/기관명2", "title": "기사 제목2", "url": "https://...", "published_at": "{datetime.date.today().isoformat()}"}}
  ]
}}
```"""
    try:
        resp = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt,
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                temperature=0.2,
            ),
        )
        data = _extract_json_block(resp.text or "")
        # 그라운딩 메타데이터에 실제 URL이 있으면 보조 보강
        try:
            chunks = resp.candidates[0].grounding_metadata.grounding_chunks or []
            existing_urls = {s.get("url") for s in data.get("sources", [])}
            for ch in chunks:
                web = getattr(ch, "web", None)
                if web and getattr(web, "uri", None) and web.uri not in existing_urls:
                    if len(data.get("sources", [])) < 4:
                        data.setdefault("sources", []).append({
                            "outlet": getattr(web, "title", "검색 출처"),
                            "title": getattr(web, "title", "관련 보도"),
                            "url": web.uri,
                            "published_at": datetime.date.today().isoformat(),
                        })
                        existing_urls.add(web.uri)
        except Exception:
            pass
        data["ingest_mode"] = "auto_trend" if not query else "query_search"
        return data
    except Exception as e:
        print(f"[안내] Google Search 그라운딩 한도 초과/오류 -> Google News RSS 자동 전환 ({str(e)[:80]})")
        rss_q = query if query else f"한국 {CATEGORY_DESC[category].split(' ')[1].split('·')[0]}"
        rss_items = _fetch_google_news_rss(rss_q, max_items=5)
        if not rss_items:
            raise RuntimeError("최신 뉴스 RSS 수집 결과가 비어 있습니다.")
        rss_prompt = f"""아래는 방금 수집한 오늘 실제 한국 뉴스 목록입니다.
이 중 가장 핵심적인 단일 이슈 1건과 관련 기사 2건 이상을 골라, 논평 없이 확인되는 사실과 수치만 아래 JSON으로 정리하세요.
주의: 목록에 없는 URL이나 수치는 절대 지어내지 마세요.

[수집 기사]
{json.dumps(rss_items, ensure_ascii=False)}

```json
{{
  "topic": "핵심 이슈 한 줄 제목",
  "category": "{category}",
  "date": "{datetime.date.today().strftime('%Y%m%d')}",
  "source_excerpt": "선정한 기사 제목들의 사실 요약",
  "facts": ["확인된 사실 1", "확인된 사실 2", "확인된 사실 3"],
  "sources": [
    {{"outlet": "언론사명", "title": "실제 제목", "url": "실제 URL", "published_at": "{datetime.date.today().isoformat()}"}}
  ]
}}
```"""
        resp2 = _generate_with_retry(client, rss_prompt)
        data = _extract_json_block(resp2.text or "")
        if len(data.get("sources", [])) < 2:
            data["sources"] = rss_items[:3]
        data["ingest_mode"] = "google_news_rss_fallback"
        return data


def ingest_text(category: str, text_or_path: str) -> dict:
    client = get_gemini_client()
    p = Path(text_or_path)
    raw_text = p.read_text(encoding="utf-8") if p.exists() and p.is_file() else text_or_path
    prompt = f"""아래 기사/메모 원문에서 기자의 감정·논평·추측은 모두 제거하고, 객관적으로 확인되는 육하원칙·수치·공식 발언만 뽑아 아래 JSON 형식으로만 답하세요.

[원문]
{raw_text[:8000]}

```json
{{
  "topic": "이슈 한 줄 제목",
  "category": "{category}",
  "date": "{datetime.date.today().strftime('%Y%m%d')}",
  "source_excerpt": "핵심 사실 요약",
  "facts": ["사실 1", "사실 2", "사실 3"],
  "sources": [
    {{"outlet": "사용자 제공 원문", "title": "제공 기사 요약", "url": "", "published_at": "{datetime.date.today().isoformat()}"}}
  ]
}}
```"""
    resp = client.models.generate_content(model="gemini-3.5-flash-lite", contents=prompt)
    data = _extract_json_block(resp.text or "")
    data["ingest_mode"] = "input_text"
    return data


def ingest_image(category: str, img_path: str) -> dict:
    from PIL import Image
    client = get_gemini_client()
    im = Image.open(img_path).convert("RGB")
    prompt = f"""이 캡처 이미지에 적힌 뉴스 내용에서 객관적으로 확인되는 사실(누가/언제/어디서/무엇을/수치/공식 입장)만 추출해 아래 JSON 형식으로만 답하세요.
추측이나 의견은 적지 마세요.

```json
{{
  "topic": "이슈 한 줄 제목",
  "category": "{category}",
  "date": "{datetime.date.today().strftime('%Y%m%d')}",
  "source_excerpt": "이미지에서 확인된 핵심 사실 요약",
  "facts": ["사실 1", "사실 2", "사실 3"],
  "sources": [
    {{"outlet": "사용자 제공 캡처 이미지", "title": "{Path(img_path).name}", "url": "", "published_at": "{datetime.date.today().isoformat()}"}}
  ]
}}
```"""
    resp = client.models.generate_content(model="gemini-3.5-flash-lite", contents=[prompt, im])
    data = _extract_json_block(resp.text or "")
    data["ingest_mode"] = "capture_img"
    return data


def _extract_domain(url: str) -> str:
    from urllib.parse import urlparse
    try:
        host = (urlparse(url).netloc or "").lower()
        return host.removeprefix("www.")
    except Exception:
        return ""


def _is_blocked_or_login_html(html: str) -> str:
    """차단·봇 확인·로그인 요구 페이지 여부를 휴리스틱으로 감지해 안내 문구를 반환."""
    if not html:
        return ""
    low = html.lower()
    if any(k in low for k in ("cf-turnstile", "challenges.cloudflare.com", "verify you are human", "g-recaptcha", "hcaptcha")):
        return "보안 확인(CAPTCHA/봇 차단)이 걸린 페이지입니다."
    if any(k in low for k in ("just a moment...", "attention required! | cloudflare")):
        return "웹 방화벽(Cloudflare)으로 자동 접근이 차단된 페이지입니다."
    return ""


def _fetch_article_with_trafilatura(url: str) -> dict:
    """
    trafilatura로 기사 HTML 텍스트(제목·작성일·언론사·본문)만 추출.
    기사 내 보도사진·언론사 이미지는 절대 다운로드하거나 사용하지 않음.
    """
    import urllib.error
    import urllib.request
    import trafilatura

    result = {
        "ok": False,
        "title": "",
        "outlet": _extract_domain(url),
        "published_at": "",
        "text": "",
        "blocked_reason": "",
    }

    downloaded = None
    try:
        downloaded = trafilatura.fetch_url(url)
    except Exception as e:
        result["blocked_reason"] = f"trafilatura 요청 오류: {e}"

    # trafilatura가 빈 응답이면 텍스트 HTML만 안전하게 1회 재시도 (이미지 URL 금지)
    if not downloaded:
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
                    ),
                    "Accept": "text/html,application/xhtml+xml",
                    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
                },
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if "html" not in ctype and "text" not in ctype:
                    result["blocked_reason"] = f"HTML 기사 페이지가 아닙니다 (Content-Type: {ctype})."
                    return result
                raw_bytes = resp.read()
                charset = resp.headers.get_content_charset() or "utf-8"
                downloaded = raw_bytes.decode(charset, errors="replace")
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                result["blocked_reason"] = f"로그인이 필요하거나 접근이 차단된 페이지입니다 (HTTP {e.code})."
            elif e.code == 429:
                result["blocked_reason"] = "요청이 너무 많아 일시 차단된 페이지입니다 (HTTP 429)."
            else:
                result["blocked_reason"] = f"웹페이지 응답 오류 (HTTP {e.code})."
            return result
        except Exception as e:
            if not result["blocked_reason"]:
                result["blocked_reason"] = f"웹페이지에 접속하지 못했습니다: {e}"
            return result

    blocked = _is_blocked_or_login_html(downloaded)
    if blocked:
        result["blocked_reason"] = blocked
        return result

    try:
        extracted_raw = trafilatura.extract(
            downloaded,
            url=url,
            output_format="json",
            with_metadata=True,
            include_images=False,
            include_links=False,
            include_comments=False,
            favor_recall=True,
        )
        if not extracted_raw:
            result["blocked_reason"] = "본문 텍스트를 추출하지 못했습니다 (로그인/유료 구독 전용 또는 동적 페이지일 수 있음)."
            return result
        parsed = json.loads(extracted_raw)
        text = (parsed.get("text") or "").strip()
        if len(text) < 80:
            result["blocked_reason"] = "추출된 본문이 너무 짧습니다 (로그인/유료 구독/차단 페이지 가능성)."
            return result
        result["ok"] = True
        result["title"] = (parsed.get("title") or "").strip()
        result["outlet"] = (parsed.get("sitename") or parsed.get("hostname") or result["outlet"]).strip()
        result["published_at"] = (parsed.get("date") or "").strip()
        result["text"] = text[:10000]
        result["blocked_reason"] = ""
    except Exception as e:
        result["blocked_reason"] = f"trafilatura 본문 파싱 오류: {e}"
    return result


def _search_other_outlets(client, topic: str, keywords: str, primary_url: str, max_add: int = 2) -> list:
    """
    저작권 안전 교차 검증용으로 google_search 그라운딩을 사용해
    원본 기사와 다른 언론사 기사 1~2건을 추가 수집한다. (실패 시 Google News RSS 자동 폴백)
    """
    from google.genai import types

    primary_domain = _extract_domain(primary_url)
    search_q = (keywords or topic or "").strip()
    if not search_q:
        return []

    def _filter_others(candidates: list) -> list:
        picked = []
        seen_urls = {primary_url}
        seen_domains = {primary_domain} if primary_domain else set()
        for item in candidates:
            u = (item.get("url") or "").strip()
            dom = _extract_domain(u)
            if not u or u in seen_urls:
                continue
            if dom and dom in seen_domains:
                continue
            picked.append({
                "outlet": (item.get("outlet") or dom or "언론사").strip(),
                "title": (item.get("title") or "").strip() or topic,
                "url": u,
                "published_at": (item.get("published_at") or datetime.date.today().isoformat()).strip(),
            })
            seen_urls.add(u)
            if dom:
                seen_domains.add(dom)
            if len(picked) >= max_add:
                break
        return picked

    prompt = f"""다음 사건/이슈와 동일한 내용을 다룬 **서로 다른 언론사 기사 2건**을 Google 검색으로 찾아 아래 JSON 형식으로만 답하세요.
- 원본 URL과 같은 언론사/도메인({primary_domain or '없음'})은 제외하세요.
- 실제 검색된 URL·언론사명·제목만 적고, 없는 내용은 지어내지 마세요.

[이슈 제목]: {topic}
[검색 키워드]: {search_q}

```json
{{
  "related_sources": [
    {{"outlet": "언론사명", "title": "기사 제목", "url": "https://...", "published_at": "{datetime.date.today().isoformat()}"}}
  ]
}}
```"""
    try:
        resp = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt,
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                temperature=0.1,
            ),
        )
        cands = []
        try:
            parsed = _extract_json_block(resp.text or "")
            cands.extend(parsed.get("related_sources", []) or [])
        except Exception:
            pass
        # 그라운딩 메타데이터의 실제 URL 보조 보강
        try:
            chunks = resp.candidates[0].grounding_metadata.grounding_chunks or []
            for ch in chunks:
                web = getattr(ch, "web", None)
                if web and getattr(web, "uri", None):
                    cands.append({
                        "outlet": getattr(web, "title", "검색 출처"),
                        "title": getattr(web, "title", topic),
                        "url": web.uri,
                        "published_at": datetime.date.today().isoformat(),
                    })
        except Exception:
            pass
        picked = _filter_others(cands)
        if picked:
            return picked
    except Exception as e:
        print(f"  [안내] google_search 추가 검색 오류/한도 -> Google News RSS 자동 전환 ({str(e)[:80]})")

    # RSS 폴백
    try:
        rss_items = _fetch_google_news_rss(search_q, max_items=6)
        return _filter_others(rss_items)
    except Exception as e:
        print(f"  [안내] Google News RSS 보조 검색 실패: {e}")
        return []


SNS_OUTLET_KO_MAP = {
    "@topstarnews": "톱스타뉴스",
    "topstarnews": "톱스타뉴스",
    "@insight_co_kr": "인사이트",
    "insight_co_kr": "인사이트",
    "@wikitree": "위키트리",
    "wikitree": "위키트리",
    "@dispatch_sns": "디스패치",
    "@koreadispatch": "디스패치",
}


def _clean_outlet_name(raw_name: str) -> str:
    s = (raw_name or "").strip()
    low = s.lower()
    if low in SNS_OUTLET_KO_MAP:
        return SNS_OUTLET_KO_MAP[low]
    if s.startswith("@"):
        return s.lstrip("@").strip()
    return s


def _guess_outlet_name(url: str, fallback: str = "") -> str:
    dom = _extract_domain(url)
    for k, v in OUTLET_DOMAIN_MAP.items():
        if dom == k or dom.endswith("." + k):
            if v not in ("네이버뉴스", "다음뉴스"):
                return _clean_outlet_name(v)
    if fallback:
        fb = fallback.strip()
        fb = re.sub(r"\s*[-|·]\s*.*$", "", fb).strip()
        if fb and fb not in ("네이버", "네이버뉴스", "다음", "다음뉴스", "NAVER"):
            return _clean_outlet_name(fb)
    return _clean_outlet_name(dom or "언론사")


def _is_bad_press_image_url(img_url: str) -> bool:
    if not img_url or not re.match(r"^https?://", img_url, flags=re.I):
        return True
    low = img_url.lower()
    if any(pat in low for pat in BAD_IMAGE_PATTERNS):
        return True
    # 기자 프로필, 배너, 광고, SNS 공유 버튼, 추적 픽셀 추가 차단
    extra_bad = (
        "journalist", "reporter", "profile", "author", "avatar", "sns", "share",
        "btn_", "button", "banner", "pixel", "tracking", "adimg", "/ads/", "/ad/",
        "1x1", "blank.", "spacer", "/thumb/", "promotion", "promo_", "doubleclick",
        "criteo", "taboola", "dable", "mobon", "related_", "hot_news", "card_thumb",
    )
    if any(pat in low for pat in extra_bad):
        return True
    # 네이버 기본 뉴스 아이콘/로고 (mimgnews.pstatic.net/image/news/ogtag 등) 차단
    if "pstatic.net" in low and ("/ogtag/" in low or "/office_logo/" in low or "/press/" in low or "default" in low):
        return True
    return False


def _extract_article_and_photo(url: str) -> dict:
    """
    press_photo 모드 전용: 기사 제목·언론사·작성일·본문 텍스트와
    대표 보도사진 후보 URL(og:image / twitter:image / 본문 첫 이미지)을 함께 추출한다.
    """
    import urllib.parse
    import requests
    import trafilatura
    from bs4 import BeautifulSoup

    out = {
        "ok": False,
        "url": url,
        "outlet": _guess_outlet_name(url),
        "title": "",
        "published_at": datetime.date.today().isoformat(),
        "text": "",
        "photo_candidates": [],
        "photo_captions": {},
        "photo_meta_map": {},
    }
    try:
        resp = requests.get(url, headers=PRESS_HEADERS, timeout=12, allow_redirects=True)
        if resp.status_code != 200:
            return out
        out["url"] = resp.url
        resp.encoding = resp.apparent_encoding or resp.encoding or "utf-8"
        html = resp.text
    except Exception:
        return out

    if _is_blocked_or_login_html(html):
        return out

    soup = BeautifulSoup(html, "html.parser")

    # 언론사명 추출 (네이버·다음 뉴스 등 포털 경유 기사 대응)
    meta_outlet = ""
    for sel in [
        ("meta", {"property": "og:article:author"}),
        ("meta", {"name": "twitter:creator"}),
        ("meta", {"property": "og:site_name"}),
    ]:
        tag = soup.find(sel[0], attrs=sel[1])
        if tag and tag.get("content"):
            val = tag["content"].strip()
            # Daum | 조선일보 -> 조선일보
            if "|" in val and val.split("|", 1)[0].strip().lower() in ("daum", "다음", "다음뉴스"):
                val = val.split("|", 1)[1].strip()
            meta_outlet = val
            break
    # 네이버 뉴스 언론사 로고 alt
    if not meta_outlet or meta_outlet in ("네이버 뉴스", "네이버", "다음뉴스", "Daum", "다음"):
        logo_img = soup.select_one("img.media_end_head_top_logo_img, .media_end_head_top_logo img")
        if logo_img and logo_img.get("alt"):
            meta_outlet = logo_img["alt"].strip()
    # 다음 뉴스 언론사 링크/이미지 alt
    if not meta_outlet or meta_outlet in ("네이버 뉴스", "네이버", "다음뉴스", "Daum", "다음"):
        cp_img = soup.select_one(".info_cp img, .link_cp img")
        if cp_img and cp_img.get("alt"):
            meta_outlet = cp_img["alt"].strip()
    out["outlet"] = _guess_outlet_name(out["url"], meta_outlet)

    # 제목 추출
    og_title = soup.find("meta", attrs={"property": "og:title"})
    if og_title and og_title.get("content"):
        out["title"] = og_title["content"].strip()
    elif soup.title and soup.title.string:
        out["title"] = soup.title.string.strip()

    # 날짜 추출
    for sel in [
        ("meta", {"property": "article:published_time"}),
        ("meta", {"name": "pubdate"}),
    ]:
        tag = soup.find(sel[0], attrs=sel[1])
        if tag and tag.get("content"):
            out["published_at"] = tag["content"].strip()[:10]
            break

    # 보도사진 후보 추출: 엄격한 본문 컨테이너(#dic_area, #article-body 등) 우선 탐색 -> 관련기사/사이드바 이미지 100% 차단
    cands = []
    strict_body_selectors = [
        "#dic_area",
        "#newsct_article",
        "#articles_detail",
        ".detail_body",
        "#article-view-content-div",
        "#textBody",
        "#article-body",
        ".article-body",
        ".article_body",
        "#articeBody",
        "#articleBody",
        ".news_cnt_detail_wrap",
        ".art_txt",
        ".article_txt",
        ".article-text",
        ".story-news",
        ".news_view",
        ".view_con",
        ".article_view",
        ".view_body",
        "#contentArea",
    ]
    exclude_ancestor_pat = re.compile(
        r"(related|rel[_-]|recommend|recommand|popular|ranking|most|top[-_]?news|"
        r"sidebar|aside|banner|footer|header|comment|share|sns|ad[-_]|promotion|"
        r"hot[-_]?news|issue[-_]?box|series|more[-_]?news|link[-_]?news|"
        r"thumb[-_]?list|photo[-_]?list|gallery[-_]?list|best[-_]?news|widget|"
        r"journalist|reporter|byline|profile|author|news[-_]?list|art[-_]?list|"
        r"sub[-_]?news|pick[-_]?news|today[-_]?news|click[-_]?news)",
        re.I,
    )
    exclude_img_attr_pat = re.compile(r"(related|recommend|banner|thumb|promo|ad[-_]|관련기사|추천|많이\s*본)", re.I)
    cur_parsed = urllib.parse.urlparse(out["url"])
    cur_path = cur_parsed.path.rstrip("/")

    def _is_in_excluded_box(el) -> bool:
        img_cls = " ".join(el.get("class") or [])
        img_id = el.get("id") or ""
        img_alt = el.get("alt") or ""
        if exclude_img_attr_pat.search(img_cls) or exclude_img_attr_pat.search(img_id) or exclude_img_attr_pat.search(img_alt):
            return True
        for p in el.parents:
            if p.name in ("aside", "nav", "footer", "header"):
                return True
            if p.name == "a":
                href = (p.get("href") or "").strip()
                if href and not href.startswith("#") and not href.startswith("javascript"):
                    joined = urllib.parse.urljoin(out["url"], href)
                    jp = urllib.parse.urlparse(joined)
                    if "contentImg" in (p.get("class") or []) or "/attach/imageView" in jp.path:
                        continue
                    # 다른 기사/외부 페이지로 연결되는 링크 내부 이미지는 관련기사/광고 썸네일로 간주해 차단
                    if jp.netloc == cur_parsed.netloc and jp.path.rstrip("/") != cur_path and re.search(r"(article|news|view|read|entertain|sports)", jp.path, re.I):
                        return True
                    if jp.netloc != cur_parsed.netloc and not re.search(r"\.(?:jpe?g|png|webp)(?:\?|$)", jp.path, re.I) and "pann.com" not in jp.netloc:
                        return True
            cls = " ".join(p.get("class") or [])
            pid = p.get("id") or ""
            if exclude_ancestor_pat.search(cls) or exclude_ancestor_pat.search(pid):
                return True
        return False

    body_imgs = []
    for sel in strict_body_selectors:
        container = soup.select_one(sel)
        if container:
            found = [im for im in container.find_all("img") if not _is_in_excluded_box(im)]
            if found:
                body_imgs = found
                break

    if not body_imgs:
        art_el = soup.select_one("article")
        if art_el:
            body_imgs = [im for im in art_el.find_all("img") if not _is_in_excluded_box(im)]

    photo_captions = {}
    photo_meta_map = {}

    def _clean_snippet(s: str, limit: int = 160) -> str:
        return re.sub(r"\s+", " ", str(s or "")).strip()[:limit]

    def _extract_img_context(img_el) -> dict:
        alt_txt = _clean_snippet(img_el.get("alt") or "", 200)
        img_desc_txt = ""
        # 1) figure > figcaption / em.img_desc
        container = img_el.find_parent(["figure", "span", "div", "p"])
        for _ in range(3):
            if not container:
                break
            desc_el = container.select_one("em.img_desc, figcaption, .img_desc, .photo_desc, .caption, .img_caption, .photo_caption")
            if desc_el:
                cand_d = _clean_snippet(desc_el.get_text(" ", strip=True), 220)
                if cand_d:
                    img_desc_txt = cand_d
                    break
            # 네이버 뉴스 등 span.end_photo_org 바로 뒤 em.img_desc 형제 탐색
            nxt_em = container.find_next_sibling("em", class_="img_desc")
            if nxt_em:
                cand_d = _clean_snippet(nxt_em.get_text(" ", strip=True), 220)
                if cand_d:
                    img_desc_txt = cand_d
                    break
            container = container.parent

        # 2) 직전 / 직후 문단 텍스트 추출
        prev_txt = ""
        next_txt = ""
        anchor_block = img_el.find_parent(["figure", "p", "div"]) or img_el
        for prev_el in anchor_block.find_all_previous(["p", "div", "em", "figcaption", "span"], limit=6):
            t_p = _clean_snippet(prev_el.get_text(" ", strip=True), 140)
            if len(t_p) >= 6 and t_p != img_desc_txt and t_p != alt_txt:
                prev_txt = t_p
                break
        for next_el in anchor_block.find_all_next(["em", "figcaption", "p", "div", "span"], limit=6):
            t_n = _clean_snippet(next_el.get_text(" ", strip=True), 140)
            if len(t_n) >= 6 and t_n != img_desc_txt and t_n != alt_txt:
                next_txt = t_n
                break

        best_cap = img_desc_txt or alt_txt
        return {
            "alt": alt_txt,
            "img_desc": img_desc_txt,
            "caption": best_cap,
            "prev_text": prev_txt,
            "next_text": next_txt,
        }

    def _add_candidate(raw_url: str, caption: str = "", meta_ctx: dict = None) -> None:
        if not raw_url:
            return
        src_u = urllib.parse.urljoin(out["url"], str(raw_url).strip())
        if _is_bad_press_image_url(src_u):
            return
        if src_u not in cands and len(cands) < 16:
            cands.append(src_u)
        cap_clean = re.sub(r"\s+", " ", str(caption or "")).strip()
        if cap_clean and src_u not in photo_captions:
            photo_captions[src_u] = cap_clean
        if src_u not in photo_meta_map:
            ctx = dict(meta_ctx or {})
            if cap_clean and not ctx.get("caption"):
                ctx["caption"] = cap_clean
            ctx.setdefault("alt", "")
            ctx.setdefault("img_desc", "")
            ctx.setdefault("prev_text", "")
            ctx.setdefault("next_text", "")
            ctx["article_title"] = out.get("title", "")
            ctx["article_url"] = out.get("url", "")
            ctx["outlet"] = out.get("outlet", "")
            photo_meta_map[src_u] = ctx

    for img_el in body_imgs:
        src = (
            img_el.get("data-org-src")
            or img_el.get("data-original")
            or img_el.get("data-lazy-src")
            or img_el.get("data-src")
            or img_el.get("src")
            or ""
        ).strip()
        ctx = _extract_img_context(img_el)
        _add_candidate(src, ctx.get("caption", ""), meta_ctx=ctx)

    # 조선일보(chosun.com) 등 Fusion.globalContent / 내부 스크립트 JSON에서 본문 보도사진 + 캡션 추출
    def _walk_json_images(node):
        if isinstance(node, dict):
            if node.get("type") == "image" and node.get("url"):
                _add_candidate(node.get("url"), node.get("caption") or node.get("subtitle") or "")
            elif node.get("content_type") == "image" and (node.get("url") or node.get("src")):
                _add_candidate(node.get("url") or node.get("src"), node.get("caption") or "")
            elif isinstance(node.get("additional_properties"), dict) and node.get("url"):
                u_val = str(node.get("url"))
                if re.search(r"\.(?:jpe?g|png|webp)(?:\?|$)", u_val, re.I):
                    _add_candidate(u_val, node.get("caption") or node.get("subtitle") or "")
            for v in node.values():
                if isinstance(v, (dict, list)):
                    _walk_json_images(v)
        elif isinstance(node, list):
            for item in node:
                if isinstance(item, (dict, list)):
                    _walk_json_images(item)

    fusion_match = re.search(r"Fusion\.globalContent\s*=\s*(\{.*?\})\s*;\s*(?:Fusion\.|</script>)", html, re.S)
    if fusion_match:
        try:
            fusion_obj = json.loads(fusion_match.group(1))
            _walk_json_images(fusion_obj)
        except Exception:
            pass

    if not cands:
        for sc_tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
            raw_ld = (sc_tag.string or "").strip()
            if not raw_ld:
                continue
            try:
                ld_obj = json.loads(raw_ld)
                items = ld_obj if isinstance(ld_obj, list) else [ld_obj]
                for it in items:
                    if not isinstance(it, dict):
                        continue
                    img_field = it.get("image")
                    if isinstance(img_field, str):
                        _add_candidate(img_field)
                    elif isinstance(img_field, dict) and img_field.get("url"):
                        _add_candidate(img_field["url"], img_field.get("caption") or "")
                    elif isinstance(img_field, list):
                        for entry in img_field:
                            if isinstance(entry, str):
                                _add_candidate(entry)
                            elif isinstance(entry, dict) and entry.get("url"):
                                _add_candidate(entry["url"], entry.get("caption") or "")
            except Exception:
                pass

    # 본문 컨테이너에서 1장도 못 찾았을 때만 og:image / twitter:image 보조 사용
    if not cands:
        for meta_attr in [
            {"property": "og:image"},
            {"name": "twitter:image"},
            {"property": "twitter:image"},
        ]:
            for t in soup.find_all("meta", attrs=meta_attr):
                _add_candidate(t.get("content") or "")
    out["photo_candidates"] = cands
    out["photo_captions"] = photo_captions
    out["photo_meta_map"] = photo_meta_map

    # 본문 텍스트 추출 (trafilatura 우선, 실패 시 BeautifulSoup fallback)
    try:
        ext = trafilatura.extract(
            html,
            url=out["url"],
            output_format="json",
            with_metadata=True,
            include_images=False,
            include_links=False,
            include_comments=False,
            favor_recall=True,
        )
        if ext:
            parsed = json.loads(ext)
            out["text"] = (parsed.get("text") or "").strip()[:5000]
            if not out["title"] and parsed.get("title"):
                out["title"] = parsed["title"].strip()
            if parsed.get("date"):
                out["published_at"] = parsed["date"].strip()[:10]
    except Exception:
        pass

    if len(out["text"]) < 80:
        body_el = soup.select_one("#dic_area, article, .article_body, .news_view, .view_con")
        if body_el:
            out["text"] = re.sub(r"\s+", " ", body_el.get_text(" ", strip=True))[:5000]

    out["ok"] = bool(out["title"] and len(out["text"]) >= 60)
    return out


def _compute_dhash(im) -> int:
    """Pillow 이미지의 64비트 dHash(지각적 차이 해시)를 계산합니다."""
    from PIL import Image
    gray = im.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    px = list(gray.getdata())
    bits = 0
    for row in range(8):
        base = row * 9
        for col in range(8):
            if px[base + col] > px[base + col + 1]:
                bits |= 1 << (row * 8 + col)
    return bits


def _is_near_duplicate_dhash(dhash_val: int, seen_hashes: set, max_dist: int = 8) -> bool:
    """동일 장면·다른 해상도·재압축 이미지를 dHash 해밍 거리로 판별합니다."""
    for item in seen_hashes:
        if isinstance(item, str) and item.startswith("dhash:"):
            try:
                prev = int(item[6:])
                if bin(dhash_val ^ prev).count("1") <= max_dist:
                    return True
            except Exception:
                pass
    return False


def _expand_highres_image_urls(img_url: str) -> list:
    """네이버엔터(?type=w647 등) 및 언론사 썸네일 파라미터를 제거한 고해상도 원본 URL 후보를 우선순위로 반환."""
    import urllib.parse

    candidates = []
    if not img_url:
        return candidates
    parsed = urllib.parse.urlparse(img_url)
    host = (parsed.netloc or "").lower()
    qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

    # 1) 네이버 뉴스 이미지 CDN: ?type=w647, ?type=nf... 제거 시 원본 고해상도 반환
    if "pstatic.net" in host and parsed.query:
        if "type" in qs:
            clean_url = urllib.parse.urlunparse(parsed._replace(query="", fragment=""))
            candidates.append(clean_url)
            # 일부 경로에서 query 제거가 403/404일 경우 w2000 시도
            qs_hi = dict(qs)
            qs_hi["type"] = ["w2000"]
            hi_query = urllib.parse.urlencode(qs_hi, doseq=True)
            candidates.append(urllib.parse.urlunparse(parsed._replace(query=hi_query, fragment="")))

    # 2) 일반 언론사 리사이즈 쿼리 (?w=640, ?width=640, ?resize=...) 제거 시도
    resize_keys = {"w", "width", "h", "height", "resize", "thumb", "size"}
    if parsed.query and any(k.lower() in resize_keys for k in qs):
        kept = {k: v for k, v in qs.items() if k.lower() not in resize_keys}
        new_q = urllib.parse.urlencode(kept, doseq=True)
        stripped_url = urllib.parse.urlunparse(parsed._replace(query=new_q, fragment=""))
        if stripped_url not in candidates:
            candidates.append(stripped_url)

    if img_url not in candidates:
        candidates.append(img_url)
    return candidates


def _download_valid_press_photos(candidates: list, save_dir: Path, start_idx: int, seen_hashes: set, seen_urls: set, max_count: int = 9, referer: str = "") -> list:
    """
    후보 이미지 URL을 모두 순서대로 다운로드해 Pillow로 검증:
    - 불량/기본 아이콘·기자 프로필·배너·SNS 버튼·추적 픽셀 제외
    - 가로 500px 미만 / 세로 280px 미만 제외
    - 작은 정사각형 썸네일 아이콘(max(w,h) < 600 & 정사각형 근처) 제외
    - 극단적 배너 비율(3.0 초과 / 0.35 미만) 제외
    - URL 및 SHA-256 중복 이미지 제외
    최대 max_count장까지 유효한 사진 목록을 반환합니다.
    """
    import hashlib
    import io
    import urllib.parse
    import requests
    from PIL import Image

    save_dir.mkdir(parents=True, exist_ok=True)
    headers = dict(PRESS_HEADERS)
    if referer:
        headers["Referer"] = referer

    saved = []
    cur_idx = start_idx
    for img_url in candidates:
        if len(saved) >= max_count:
            break
        if _is_bad_press_image_url(img_url):
            continue
        norm_url = img_url.split("#")[0]
        if norm_url in seen_urls:
            continue
        try:
            r = None
            chosen_url = img_url
            im = None
            for cand_u in _expand_highres_image_urls(img_url):
                try:
                    resp_try = requests.get(cand_u, headers=headers, timeout=10)
                    if resp_try.status_code != 200 or len(resp_try.content) < 8_000:
                        continue
                    ctype = (resp_try.headers.get("Content-Type") or "").lower()
                    if ctype and "image" not in ctype and "octet-stream" not in ctype:
                        continue
                    im_try = Image.open(io.BytesIO(resp_try.content))
                    im_try.load()
                    r = resp_try
                    im = im_try
                    chosen_url = cand_u
                    break
                except Exception:
                    continue
            if r is None or im is None:
                continue
            w, h = im.size
            if w < 600 or h < 280:
                continue
            ratio = w / max(1, h)
            if ratio > 3.0 or ratio < 0.35:
                continue
            # 작은 정사각형 썸네일 아이콘 필터 (고해상도·대용량 정사각형 보도사진은 허용)
            if max(w, h) < 520 and len(r.content) < 25_000 and 0.85 <= ratio <= 1.15:
                continue
            digest = hashlib.sha256(r.content).hexdigest()
            if digest in seen_hashes:
                continue
            dhash_val = _compute_dhash(im)
            if _is_near_duplicate_dhash(dhash_val, seen_hashes, max_dist=8):
                continue
            seen_hashes.add(digest)
            seen_hashes.add(f"dhash:{dhash_val}")
            seen_urls.add(norm_url)

            orig_name = Path(urllib.parse.urlparse(chosen_url).path).name or f"press_{cur_idx:02d}.jpg"
            fname = f"press_{cur_idx:02d}.jpg"
            fpath = save_dir / fname
            im.convert("RGB").save(fpath, "JPEG", quality=92, subsampling=0)
            saved.append({
                "ok": True,
                "source_image_url": img_url,
                "image_url": chosen_url,
                "original_filename": orig_name,
                "local_path": str(fpath),
                "width": w,
                "height": h,
                "sha256": digest,
                "dhash": str(dhash_val),
            })
            cur_idx += 1
        except Exception:
            continue
    return saved


def _search_naver_news_urls(query: str, max_urls: int = 28) -> list:
    """네이버 뉴스 검색 결과에서 실제 국내 언론사 기사 URL(중복 도메인 최소화)을 수집."""
    import urllib.parse
    import requests
    from bs4 import BeautifulSoup

    encoded = urllib.parse.quote(query)
    search_url = f"https://search.naver.com/search.naver?where=news&sort=1&query={encoded}"
    urls = []
    seen = set()
    blocked_domains = (
        "search.naver.com", "nid.naver.com", "help.naver.com", "blog.naver.com",
        "cafe.naver.com", "kin.naver.com", "dict.naver.com", "shopping.naver.com",
        "media.naver.com", "newsstand.naver.com", "youtube.com", "youtu.be",
        "instagram.com", "facebook.com", "twitter.com", "x.com", "tistory.com",
        "google.com", "daum.net", "kakao.com",
    )
    try:
        resp = requests.get(search_url, headers=PRESS_HEADERS, timeout=12)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not re.match(r"^https?://", href):
                continue
            dom = _extract_domain(href)
            if not dom or any(dom == b or dom.endswith("." + b) for b in blocked_domains):
                continue
            parsed_u = urllib.parse.urlparse(href)
            if (parsed_u.path or "/") in ("", "/") and not parsed_u.query:
                continue
            is_naver_article = dom in ("n.news.naver.com", "news.naver.com", "m.entertain.naver.com", "entertain.naver.com") and "/article/" in href
            is_press_domain = any(dom == k or dom.endswith("." + k) for k in OUTLET_DOMAIN_MAP if k not in ("n.news.naver.com", "m.entertain.naver.com", "entertain.naver.com", "v.daum.net"))
            is_article_like = bool(re.search(r"/(article|news|view|read|ent|entertain|contents)/|idxno=|art_id=", href, re.I))
            if not (is_naver_article or is_press_domain or is_article_like):
                continue
            clean = href.split("#")[0]
            if clean in seen:
                continue
            seen.add(clean)
            urls.append(clean)
            if len(urls) >= max_urls:
                break
    except Exception as e:
        print(f"  [안내] 네이버 뉴스 검색 실패: {e}")
    return urls


def _resolve_dynamic_url_query(url: str) -> str:
    """MSN 슬라이드쇼(ss-...) 등 JS 동적 URL에서 슬러그 키워드를 추출하고 Gemini 검색으로 실제 기사 검색어를 복원."""
    import urllib.parse

    parsed = urllib.parse.urlparse(url)
    decoded_path = urllib.parse.unquote(parsed.path or "")
    segs = [s for s in decoded_path.split("/") if s and not re.match(r"^(?:ko-kr|en-us|entertainment|news|sports|lifestyle|money|ar-|ss-|vi-)", s, re.I)]
    slug_raw = max(segs, key=len) if segs else decoded_path
    slug_clean = re.sub(r"[^0-9A-Za-z가-힣\s]", " ", slug_raw)
    slug_words = [w for w in slug_clean.split() if len(w) >= 2]
    fallback_q = " ".join(slug_words[:6]).strip()
    if not fallback_q:
        return ""
    try:
        from google.genai import types
        client = get_gemini_client()
        prompt = (
            f"다음 뉴스 슬러그/제목 키워드에 해당하는 최신 한국 뉴스 기사의 핵심 인물 이름과 검색 키워드(4~6단어)만 한 줄로 답하세요.\n"
            f"키워드: {fallback_q}\n"
            f"예시 출력: 강타 정유미 결혼설 공식 입장"
        )
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())]),
        )
        raw_lines = [ln.strip() for ln in (resp.text or "").splitlines() if ln.strip()]
        for ln in raw_lines:
            ans = re.sub(r"[^0-9A-Za-z가-힣\s]", " ", ln).strip()
            if len(ans.split()) >= 2 and ans != fallback_q:
                return " ".join(ans.split()[:6])
    except Exception:
        pass
    return fallback_q


def _extract_protagonists_and_other_people(topic: str, query: str, body_text: str) -> tuple:
    """기사 제목·검색어·본문에서 진짜 주인공(main_protagonists)과 함께 언급된 타인(other_mentioned_people)을 분리 추출."""
    try:
        client = get_gemini_client()
        prompt = f"""아래 뉴스 제목, 검색어, 기사 본문을 보고 JSON으로만 답하세요.
1. main_protagonists: 이 기사의 '핵심 주인공' 인물 이름 목록 (예: ["이세영"], 커플 기사면 ["정유미", "강타"])
2. other_mentioned_people: 본문에 함께 언급되었지만 주인공이 아닌 다른 연예인/유명인 이름 목록 (예: 랭킹 1·2위나 비교 언급된 타인 ["김혜윤", "박은빈"], 없으면 [])

[검색어] {query}
[기사 제목] {topic}
[기사 본문]
{(body_text or '')[:2200]}

JSON만 출력:
{{"main_protagonists": ["이름1"], "other_mentioned_people": ["타인1", "타인2"]}}"""
        resp = _generate_with_retry(client, prompt, models=("gemini-3.1-flash-lite", "gemini-2.5-flash", "gemini-3.5-flash"))
        parsed = _extract_json_block(resp.text or "")
        mains = [str(x).strip() for x in (parsed.get("main_protagonists") or []) if str(x).strip()]
        others = [str(x).strip() for x in (parsed.get("other_mentioned_people") or []) if str(x).strip()]
        others = [o for o in others if o not in mains]
        return mains, others
    except Exception:
        return [], []


def _check_caption_hard_cut(
    meta: dict,
    article_title: str,
    main_protagonists: list,
    other_mentioned_people: list,
) -> tuple:
    """
    하드 컷 규칙:
    - 사진의 캡션(img_desc/figcaption)·alt에 타인 이름이 있고 주인공 이름이 없으면 즉시 탈락.
    - 캡션·alt에 주인공 이름이 없고 기사 제목에 타인 이름이 있고 주인공 이름이 없으면 즉시 탈락.
    - 캡션·alt가 비어 있고 직전/직후 문단(prev_text/next_text)이 타인 이름표로 보이면 탈락.
    반환: (is_rejected: bool, reason: str)
    """
    if not main_protagonists or not other_mentioned_people:
        return False, ""

    cap_alt = " ".join([
        str(meta.get("img_desc") or ""),
        str(meta.get("alt") or ""),
        str(meta.get("caption") or ""),
    ]).strip()
    title_str = str(article_title or "").strip()

    has_main_in_cap = any(mp in cap_alt for mp in main_protagonists)
    hit_other_in_cap = [op for op in other_mentioned_people if op in cap_alt]
    if hit_other_in_cap and not has_main_in_cap:
        return True, f"HTML 캡션·alt 이름표 타인 차단({', '.join(hit_other_in_cap)} 명시, 주인공 미포함)"

    has_main_in_title = any(mp in title_str for mp in main_protagonists)
    hit_other_in_title = [op for op in other_mentioned_people if op in title_str]
    if hit_other_in_title and not has_main_in_title and not has_main_in_cap:
        return True, f"기사 제목 타인 단독 차단({', '.join(hit_other_in_title)} 명시, 주인공 미포함)"

    # 캡션·alt가 전혀 없을 때는 직전/직후 문단 중 짧은 이름표 형태도 보조 확인
    if not cap_alt:
        near_txt = f"{meta.get('prev_text', '')} {meta.get('next_text', '')}".strip()
        has_main_near = any(mp in near_txt for mp in main_protagonists)
        hit_other_near = [op for op in other_mentioned_people if op in near_txt]
        if hit_other_near and not has_main_near and not has_main_in_title:
            return True, f"인접 문단 타인 이름표 차단({', '.join(hit_other_near)})"

    return False, ""


def ingest_press_photo(category: str, query: str = "", input_url: str = "", work_dir: Path = None, max_articles: int = 10) -> dict:
    """
    --photo-mode press_photo 전용 수집기:
    1) --query 또는 --input-url로 같은 사건을 다룬 국내 언론사 기사 5~12건 수집
    2) 언론사명, 제목, 날짜, 본문 텍스트, 대표 보도사진 URL(og:image / 본문 첫 이미지) 추출
    3) 불량/기본 아이콘·가로 500px 미만 필터 적용 후 temp_press_photos/ 다운로드
    4) evidence/visual_rights.json 자동 기록
    """
    if work_dir is None:
        work_dir = SKILL_DIR / "work" / f"run_{category}"
    photo_dir = work_dir / "temp_press_photos"
    rejected_dir = work_dir / "rejected_photos"
    ev_dir = work_dir / "evidence"
    photo_dir.mkdir(parents=True, exist_ok=True)
    rejected_dir.mkdir(parents=True, exist_ok=True)
    ev_dir.mkdir(parents=True, exist_ok=True)
    # 이전 실행의 임시 보도사진 및 격리 폴더 정리 (새 기사와 섞임 방지)
    for pat in ("press_*.jpg", "split_*.jpg", "split2_*.jpg", "split2v_*.jpg", "clean_*.jpg", "anchor_*.jpg"):
        for old_p in photo_dir.glob(pat):
            try:
                old_p.unlink()
            except OSError:
                pass
    for old_r in rejected_dir.glob("*"):
        try:
            if old_r.is_file():
                old_r.unlink()
        except OSError:
            pass

    today_ymd = datetime.date.today().strftime("%Y%m%d")
    today_iso = datetime.date.today().isoformat()
    candidate_urls = []
    search_q = query.strip()

    prefetched = {}
    if input_url:
        print(f"  [1/4] 대표 기사 URL 분석 중: {input_url}")
        u0 = input_url.strip()
        is_dynamic_portal = any(d in u0.lower() for d in ("msn.com/", "zum.com/"))
        first_art = _extract_article_and_photo(u0)
        t_chk = (first_art.get("title") or "").strip().upper()
        b_chk = (first_art.get("text") or "").strip()
        if is_dynamic_portal or t_chk in ("", "MSN", "NAVER", "DAUM") or len(b_chk) < 120:
            print("  [동적/포털 URL 우회] URL 슬러그 + 검색으로 원본 기사 키워드 복원 중...")
            resolved_q = _resolve_dynamic_url_query(u0)
            if not search_q and resolved_q:
                search_q = resolved_q
        else:
            candidate_urls.append(u0)
            prefetched[u0] = first_art
        if not search_q:
            # 제목에서 핵심 검색어 추출 + 본문 첫 3문장의 주요 인물명/키워드 보강
            raw_t = re.sub(r"\|\s*[^|]+$", " ", first_art.get("title", ""))
            raw_t = re.sub(r"\[[^\]]*\]|\([^)]*\)|\"[^\"]*\"|'[^']*'", " ", raw_t)
            raw_t = re.sub(r"[^0-9A-Za-z가-힣\s]", " ", raw_t)
            toks = [t for t in raw_t.split() if len(t) >= 2 and t not in ("뉴스", "기사", "종합", "포토")][:4]
            # 본문 앞부분에서 출연진/프로그램명 등 핵심 고유명사 보강 (최대 5단어)
            body_head = re.sub(r"[^0-9A-Za-z가-힣\s]", " ", first_art.get("text", "")[:350])
            for bt in body_head.split():
                if len(bt) >= 2 and bt not in toks and bt not in ("오늘", "오는", "이날", "방송", "공개", "출연", "모습", "예정", "기자", "사진"):
                    if any(bt.endswith(sf) for sf in ("진", "나", "규", "석", "호", "수", "민", "희", "영", "준", "원", "우")):
                        toks.append(bt)
                        if len(toks) >= 5:
                            break
            search_q = " ".join(toks[:5])
    if not search_q:
        # 최신 키워드 자동 선택
        rss_defaults = {
            "society": "오늘 사회 뉴스",
            "economy": "오늘 경제 뉴스",
            "politics": "오늘 정치 뉴스",
            "culture": "오늘 문화 뉴스",
            "entertainment": "오늘 연예 뉴스",
            "variety": "오늘 방송 예능",
            "sports": "오늘 스포츠 뉴스",
        }
        rss_seed = _fetch_google_news_rss(rss_defaults.get(category, "오늘 한국 뉴스"), max_items=3)
        if rss_seed:
            t0 = re.sub(r"[-|·].*$", "", rss_seed[0]["title"])
            t0 = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", t0)
            search_q = " ".join([w for w in re.sub(r"[^0-9A-Za-z가-힣\s]", " ", t0).split() if len(w) >= 2][:3])
        else:
            search_q = rss_defaults.get(category, "한국 뉴스")

    print(f"  [2/4] 다중 언론사 기사 검색 중 (키워드: '{search_q}')...")
    # 주인공 및 타인 목록 사전 추출 (제목 고정 검색 + HTML 캡션 하드 컷용)
    seed_title = ""
    seed_text = ""
    if prefetched:
        first_pre = next(iter(prefetched.values()))
        seed_title = first_pre.get("title", "")
        seed_text = first_pre.get("text", "")
    main_protagonists, other_mentioned_people = _extract_protagonists_and_other_people(
        seed_title or search_q, search_q, seed_text
    )
    if main_protagonists:
        print(f"  [인물 잠금] 주인공: {main_protagonists} | 함께 언급된 타인(차단 대상): {other_mentioned_people or ['(없음)']}")
        # 검색 키워드에 주인공 이름이 빠져 있으면 강제 고정
        if main_protagonists[0] not in search_q:
            search_q = f"{main_protagonists[0]} {search_q}".strip()

    naver_urls = _search_naver_news_urls(search_q, max_urls=28)
    for u in naver_urls:
        if u not in candidate_urls:
            candidate_urls.append(u)

    # 검색 결과가 8건 미만이면 짧은 3단어 키워드로 2차 확장 검색 (반드시 주인공 이름 고정)
    if len(candidate_urls) < 8 and len(search_q.split()) > 3:
        short_q = " ".join(search_q.split()[:3])
        if main_protagonists and main_protagonists[0] not in short_q:
            short_q = f"{main_protagonists[0]} {short_q}".strip()
        for u in _search_naver_news_urls(short_q, max_urls=20):
            if u not in candidate_urls:
                candidate_urls.append(u)

    # 주인공 단독 보도사진이 부족할 수 있으므로 '주인공 포토' 보조 검색도 1회 추가
    if main_protagonists:
        for u in _search_naver_news_urls(f"{main_protagonists[0]} 포토", max_urls=10):
            if u not in candidate_urls:
                candidate_urls.append(u)

    # 네이버 검색 결과가 적으면 Google News RSS 보조
    if len(candidate_urls) < 6:
        try:
            rss_items = _fetch_google_news_rss(search_q, max_items=8)
            for it in rss_items:
                if it.get("url") and it["url"] not in candidate_urls:
                    candidate_urls.append(it["url"])
        except Exception:
            pass

    print(f"  [3/4] 기사 본문 + 보도사진 추출 및 필터링 중 (후보 {len(candidate_urls)}건)...")
    sources = []
    visual_rights = []
    photo_meta_records = []
    seen_hashes = set()
    seen_urls = set()
    seen_titles = set()
    body_excerpts = []
    photo_count = 0
    max_total_photos = 24
    max_articles = max(max_articles, 12)

    for u in candidate_urls:
        if len(sources) >= max_articles:
            break
        art = prefetched.get(u) or _extract_article_and_photo(u)
        if not art["ok"]:
            continue

        # 첫 번째 수집 기사에서 아직 주인공/타인 추출이 안 된 경우 보완 추출
        if not main_protagonists and art.get("text"):
            main_protagonists, other_mentioned_people = _extract_protagonists_and_other_people(
                art.get("title", ""), search_q, art.get("text", "")
            )
            if main_protagonists:
                print(f"  [인물 잠금 보완] 주인공: {main_protagonists} | 타인 차단 대상: {other_mentioned_people or ['(없음)']}")

        # 교차 검색 기사 제목 잠금: 대표 기사가 아닌 추가 기사는 반드시 제목에 주인공 이름이 포함되고 타인 단독 기사가 아니어야 사진 수집
        is_primary_article = (input_url and u == input_url.strip()) or (len(sources) == 0 and not input_url)
        skip_photos_by_title = False
        if not is_primary_article and main_protagonists:
            title_t = art.get("title", "")
            has_main_t = any(mp in title_t for mp in main_protagonists)
            has_other_t = any(op in title_t for op in other_mentioned_people)
            if not has_main_t:
                skip_photos_by_title = True
                print(f"    -> [교차검색 제목 차단] {art['outlet']} | '{title_t[:36]}' (주인공 이름 미포함)")
            elif has_other_t and len(main_protagonists) == 1 and "스타랭킹" not in title_t and "랭킹" not in title_t and not title_t.startswith(main_protagonists[0]):
                # 타인과 함께 제목에 걸렸는데 주인공 중심 기사가 아닌 경우 주의 표시(캡션 하드컷으로 정밀 판정)
                pass

        norm_title = re.sub(r"[^0-9A-Za-z가-힣]+", "", art["title"])[:28]
        if norm_title and norm_title in seen_titles:
            continue
        if norm_title:
            seen_titles.add(norm_title)
        saved_list = []
        remaining = max_total_photos - photo_count
        if art["photo_candidates"] and remaining > 0 and not skip_photos_by_title:
            saved_list = _download_valid_press_photos(
                art["photo_candidates"],
                photo_dir,
                start_idx=photo_count + 1,
                seen_hashes=seen_hashes,
                seen_urls=seen_urls,
                max_count=remaining,
                referer=art["url"],
            )
        kept_saved_list = []
        meta_map = art.get("photo_meta_map") or {}
        for p_info in saved_list:
            src_u_key = p_info.get("source_image_url") or p_info["image_url"]
            m_ctx = meta_map.get(src_u_key) or meta_map.get(p_info["image_url"]) or {}
            cap_text = m_ctx.get("caption") or (art.get("photo_captions") or {}).get(src_u_key, "") or (art.get("photo_captions") or {}).get(p_info["image_url"], "")
            hard_cut, hc_reason = _check_caption_hard_cut(
                m_ctx,
                art.get("title", ""),
                main_protagonists,
                other_mentioned_people,
            )
            lp_path = Path(p_info["local_path"])
            meta_entry = {
                "filename": lp_path.name,
                "local_path": str(lp_path),
                "outlet": art["outlet"],
                "article_title": art["title"],
                "article_url": art["url"],
                "image_url": p_info["image_url"],
                "alt": m_ctx.get("alt", ""),
                "img_desc": m_ctx.get("img_desc", ""),
                "caption": cap_text,
                "prev_text": m_ctx.get("prev_text", ""),
                "next_text": m_ctx.get("next_text", ""),
                "caption_hard_cut": hard_cut,
                "caption_rejection_reason": hc_reason,
            }
            if hard_cut:
                import shutil
                rej_dst = rejected_dir / lp_path.name
                if lp_path.exists():
                    shutil.move(str(lp_path), str(rej_dst))
                meta_entry["quarantine_path"] = str(rej_dst)
                photo_meta_records.append(meta_entry)
                print(f"    -> [캡션 하드컷 탈락] {lp_path.name} | {hc_reason} | 캡션='{cap_text[:40]}'")
                continue

            photo_meta_records.append(meta_entry)
            kept_saved_list.append(p_info)
            photo_count += 1
            visual_rights.append({
                "photo_index": photo_count,
                "outlet": art["outlet"],
                "article_title": art["title"],
                "article_url": art["url"],
                "image_url": p_info["image_url"],
                "original_filename": p_info["original_filename"],
                "local_path": p_info["local_path"],
                "caption": cap_text,
                "alt": m_ctx.get("alt", ""),
                "img_desc": m_ctx.get("img_desc", ""),
                "width": p_info["width"],
                "height": p_info["height"],
                "sha256": p_info["sha256"],
                "rights_note": "Press photo for editorial news commentary (outlet attribution required, no commercial ad use).",
            })
        saved_list = kept_saved_list
        first_photo = saved_list[0] if saved_list else {}
        sources.append({
            "outlet": art["outlet"],
            "title": art["title"],
            "url": art["url"],
            "published_at": art["published_at"] or today_iso,
            "body_text": art["text"][:8000] if len(sources) == 0 else art["text"][:2000],
            "image_url": first_photo.get("image_url", ""),
            "local_photo_path": first_photo.get("local_path", ""),
            "original_filename": first_photo.get("original_filename", ""),
            "photo_count": len(saved_list),
        })
        if art["text"]:
            cap_len = 5500 if len(sources) == 1 else 700
            body_excerpts.append(f"[{art['outlet']}] {art['title']}: {art['text'][:cap_len]}")
        tag = f"사진 {len(saved_list)}장 OK" if saved_list else "사진 제외/없음"
        print(f"    -> [{len(sources):02d}] {art['outlet']} | {art['title'][:36]} | {tag}")

    if not sources:
        raise RuntimeError(
            f"'{search_q}' 키워드로 유효한 국내 언론사 기사를 수집하지 못했습니다. 다른 키워드나 --input-url을 입력해 주세요."
        )

    # photo_meta.json 저장 (HTML 캡션·alt·직전/직후 문단·기사 제목·하드컷 이력)
    photo_meta_path = work_dir / "photo_meta.json"
    photo_meta_doc = {
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "query": search_q,
        "main_protagonists": main_protagonists,
        "other_mentioned_people": other_mentioned_people,
        "photos": photo_meta_records,
    }
    photo_meta_path.write_text(json.dumps(photo_meta_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # evidence/visual_rights.json 즉시 저장
    vr_path = ev_dir / "visual_rights.json"
    vr_doc = {
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "photo_mode": "press_photo",
        "query": search_q,
        "total_articles": len(sources),
        "total_valid_photos": photo_count,
        "filter_rules": {
            "min_width_px": 500,
            "min_height_px": 280,
            "blocked_patterns": ["naver default icon", "daum logo", "watermark", "banner", "logo", "icon"],
        },
        "photos": visual_rights,
    }
    recommended_cards = 1 if photo_count <= 1 else min(9, photo_count + 1)
    vr_path.write_text(json.dumps(vr_doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  [4/4] 고유 보도사진 {photo_count}장 저장 완료 (중복 제외) -> 추천 카드 장수: {recommended_cards}장")
    print(f"        저장 경로: {photo_dir} | 시각 권리 증빙: {vr_path}")

    return {
        "topic": sources[0]["title"] if sources else search_q,
        "category": category,
        "date": today_ymd,
        "ingest_mode": "press_photo",
        "photo_mode": "press_photo",
        "unique_photo_count": photo_count,
        "recommended_cards": recommended_cards,
        "search_keywords": search_q,
        "primary_url": input_url or sources[0].get("url", ""),
        "source_excerpt": "\n".join(body_excerpts)[:8000],
        "facts": [s["title"] for s in sources[:8]],
        "sources": sources,
        "press_photos": [
            {
                "outlet": p["outlet"],
                "article_title": p.get("article_title", ""),
                "url": p["article_url"],
                "image_url": p["image_url"],
                "local_photo_path": p["local_path"],
                "original_filename": p["original_filename"],
                "caption": p.get("caption", ""),
                "alt": p.get("alt", ""),
                "img_desc": p.get("img_desc", ""),
                "width": p["width"],
                "height": p["height"],
            }
            for p in visual_rights
        ],
        "main_protagonists": main_protagonists,
        "other_mentioned_people": other_mentioned_people,
        "photo_meta_path": str(photo_meta_path),
        "visual_rights_path": str(vr_path),
        "temp_photo_dir": str(photo_dir),
    }


def ingest_url(category: str, url: str) -> dict:
    """
    URL 기반 최신 기사 수집:
      1) trafilatura로 기사 텍스트(제목/작성일/본문) 추출 (보도사진·언론사 이미지 절대 미수집)
      2) Gemini API url_context 도구로 웹페이지 내용 보강 추출 및 핵심 사실·검색 키워드 생성
      3) google_search 그라운딩으로 동일 이슈의 다른 언론사 기사 1~2건 추가 검색 -> raw_sources.json 병합
    """
    from google.genai import types

    url = url.strip()
    if not re.match(r"^https?://", url, flags=re.I):
        raise RuntimeError(
            "올바른 인터넷 주소(URL) 형식이 아닙니다. 'https://' 또는 'http://'로 시작하는 기사 주소를 입력해 주세요."
        )

    client = get_gemini_client()
    today_iso = datetime.date.today().isoformat()

    # 1) trafilatura 추출
    print(f"  [1/3] 기사 본문 텍스트 추출 중 (trafilatura, 이미지 미수집)...")
    traf = _fetch_article_with_trafilatura(url)
    if traf["ok"]:
        print(f"    -> trafilatura 추출 성공: '{traf['title'][:50]}' ({len(traf['text'])}자)")
    else:
        print(f"    -> trafilatura 추출 제한: {traf['blocked_reason']}")

    # 2) Gemini url_context 도구 병행 추출
    print(f"  [2/3] Gemini url_context 도구로 기사 내용 확인 및 핵심 사실·키워드 추출 중...")
    traf_block = ""
    if traf["ok"]:
        traf_block = (
            f"\n[trafilatura로 추출한 기사 텍스트 참고]\n"
            f"- 제목: {traf['title']}\n"
            f"- 언론사: {traf['outlet']}\n"
            f"- 작성일: {traf['published_at'] or today_iso}\n"
            f"- 본문:\n{traf['text'][:6500]}\n"
        )

    extract_prompt = f"""다음 기사 URL의 내용을 확인해 아래 JSON 형식으로만 답하세요.
중요 규칙:
- 기사 웹페이지의 이미지/사진 URL은 절대 추출하거나 사용하지 마세요.
- 기자의 감정·논평·추측은 빼고 확인된 육하원칙·수치·공식 입장만 객관적으로 정리하세요.
- 만약 로그인이 필요하거나 유료 구독·봇 차단으로 내용을 읽을 수 없다면 "access_blocked": true 와 "block_reason"을 적으세요.
- 같은 사건을 다른 언론사에서 검색할 수 있도록 핵심 사건 키워드 2~3개("search_keywords")를 함께 뽑으세요.

[기사 URL]: {url}
{traf_block}

```json
{{
  "access_blocked": false,
  "block_reason": "",
  "topic": "이슈 한 줄 제목",
  "category": "{category}",
  "date": "{datetime.date.today().strftime('%Y%m%d')}",
  "outlet": "언론사명",
  "title": "기사 원제목",
  "published_at": "{today_iso}",
  "search_keywords": "핵심 사건 검색 키워드 2~3개",
  "source_excerpt": "확인된 핵심 사실 중립 요약(2~3문장)",
  "facts": ["사실 1 (수치·날짜 포함)", "사실 2", "사실 3", "사실 4"]
}}
```"""

    url_ctx_ok = False
    parsed_ai = None
    url_ctx_err = ""
    try:
        resp = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=extract_prompt,
            config=types.GenerateContentConfig(
                tools=[types.Tool(url_context=types.UrlContext())],
                temperature=0.1,
            ),
        )
        parsed_ai = _extract_json_block(resp.text or "")
        url_ctx_ok = not bool(parsed_ai.get("access_blocked", False))
        if not url_ctx_ok:
            url_ctx_err = parsed_ai.get("block_reason") or "로그인·차단 등으로 URL 본문에 접근할 수 없습니다."
    except Exception as e:
        url_ctx_err = str(e)[:120]
        print(f"    -> url_context 호출 실패/제한: {url_ctx_err}")
        # trafilatura가 성공했다면 텍스트만으로 팩트·키워드 정리 (이미지 미사용)
        if traf["ok"]:
            try:
                fallback_resp = client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=extract_prompt,
                    config=types.GenerateContentConfig(temperature=0.1),
                )
                parsed_ai = _extract_json_block(fallback_resp.text or "")
            except Exception as e2:
                print(f"    -> 텍스트 보조 분석 오류: {str(e2)[:120]}")

    # 둘 다 실패하거나 차단된 페이지인 경우 친절한 한국어 안내
    if not traf["ok"] and (not parsed_ai or not url_ctx_ok):
        reason = url_ctx_err or traf["blocked_reason"] or "원인 불명"
        raise RuntimeError(
            "기사 페이지를 읽을 수 없습니다. 로그인이 필요하거나 유료·차단된 페이지일 수 있습니다.\n"
            f"  - 상세 사유: {reason}\n"
            "  - 해결 방법: 기사 본문을 복사해 `--input-text`로 넣거나, 캡처 이미지를 `--capture-img`로 전달해 주세요."
        )

    if not parsed_ai:
        parsed_ai = {
            "topic": traf["title"] or "최신 뉴스",
            "outlet": traf["outlet"],
            "title": traf["title"],
            "published_at": traf["published_at"] or today_iso,
            "search_keywords": traf["title"],
            "source_excerpt": traf["text"][:400],
            "facts": [line.strip() for line in traf["text"].splitlines() if len(line.strip()) > 20][:4],
        }

    # 메타데이터 병합 (trafilatura 우선 + Gemini 보완)
    topic = (parsed_ai.get("topic") or traf["title"] or "최신 뉴스").strip()
    primary_source = {
        "outlet": (traf["outlet"] or parsed_ai.get("outlet") or _extract_domain(url) or "언론사").strip(),
        "title": (traf["title"] or parsed_ai.get("title") or topic).strip(),
        "url": url,
        "published_at": (traf["published_at"] or parsed_ai.get("published_at") or today_iso).strip(),
    }
    raw_kw = parsed_ai.get("search_keywords") or topic
    if isinstance(raw_kw, list):
        search_keywords = " ".join(str(x).strip() for x in raw_kw if str(x).strip()) or topic
    else:
        search_keywords = str(raw_kw).strip() or topic

    # 3) 저작권 안전 교차 검증: 다른 언론사 1~2건 추가 검색
    print(f"  [3/3] 다른 언론사 기사 1~2건 추가 검색 중 (키워드: '{search_keywords}')...")
    related_sources = _search_other_outlets(client, topic, search_keywords, url, max_add=2)
    print(f"    -> 추가 언론사 출처 {len(related_sources)}건 확보")

    sources = [primary_source] + related_sources
    method = (
        "trafilatura+url_context" if (traf["ok"] and url_ctx_ok)
        else ("trafilatura" if traf["ok"] else "url_context")
    )

    return {
        "topic": topic,
        "category": category,
        "date": datetime.date.today().strftime("%Y%m%d"),
        "ingest_mode": "input_url",
        "extraction_method": method,
        "primary_url": url,
        "search_keywords": search_keywords,
        "source_excerpt": (parsed_ai.get("source_excerpt") or "").strip(),
        "facts": parsed_ai.get("facts") or [],
        "sources": sources,
    }


def ingest_viral_remake(category: str, text_or_path: str = "", img_path: str = "") -> dict:
    """
    해외 바이럴 게시물(외국어 텍스트 또는 캡처 이미지)을
    원문 문장 직역·원본 사진 재사용 없이 핵심 줄거리/분위기/등장 대상만 담은
    story_concept JSON으로 추출한다.
    """
    client = get_gemini_client()
    today_iso = datetime.date.today().isoformat()
    today_ymd = datetime.date.today().strftime("%Y%m%d")

    base_instruction = f"""당신은 해외 온라인 커뮤니티 사연을 저작권 안전하게 재구성하기 위한 스토리 기획자입니다.
아래 입력 자료를 읽되 **절대 원문 문장을 그대로 직역하거나 옮겨 적지 마세요.**
저작권 보호 대상인 구체적 문장 표현과 특정 인물 신원은 버리고, 오직 사건의 **핵심 줄거리·분위기·등장 대상(일반화된 묘사)·배경·감정선**만 추려서 `story_concept` JSON으로 추출하세요.

중요 규칙:
- 원본 사진/이미지 자체를 재사용하거나 구도를 그대로 묘사하지 마세요 (참고 파악 후 폐기).
- 등장인물은 실명/특정 얼굴 특징 대신 일반적 대상(예: "주인을 기다리는 골든리트리버", "동네 제빵사")으로 적으세요.
- `story_type`은 반드시 `"animal"`, `"heartwarming"`, `"trivia_humor"` 중 가장 어울리는 하나를 고르세요.
- `art_direction`은 `"warm 3D illustration"`, `"storybook watercolor illustration"`, `"cinematic stylized illustration"` 중 어울리는 하나를 고르세요.

아래 JSON만 출력하세요:
```json
{{
  "topic": "사연의 핵심 아이디어를 담은 짧은 한국어 제목",
  "category": "{category}",
  "date": "{today_ymd}",
  "story_concept": {{
    "story_type": "animal",
    "core_plot": "원문 표현 없이 핵심 줄거리만 1~2문장으로 중립 요약",
    "mood": "따뜻하고 뭉클한 분위기",
    "subjects": ["일반화된 등장 대상 1", "일반화된 등장 대상 2"],
    "setting": "사건이 벌어지는 배경/장소",
    "emotional_arc": "기(호기심)-승(전개)-전(반전/감동)-결(여운)",
    "art_direction": "warm 3D illustration",
    "key_beats": ["장면 아이디어 1", "장면 아이디어 2", "장면 아이디어 3", "장면 아이디어 4"]
  }},
  "source_excerpt": "원문 직역 없는 1문장 개념 요약",
  "facts": ["상황 요소 1", "상황 요소 2", "상황 요소 3"],
  "sources": [
    {{"outlet": "해외 온라인 커뮤니티 사연 (재구성 참고용)", "title": "사연 컨셉 메모", "url": "", "published_at": "{today_iso}"}}
  ]
}}
```"""

    if img_path:
        from PIL import Image
        im = Image.open(img_path).convert("RGB")
        # 원본 이미지는 메모리에서만 Vision 분석용으로 읽고 어디에도 복사/저장하지 않음
        prompt = f"이 해외 게시글 캡처 이미지는 상황 파악용 참고 자료로만 읽고 폐기합니다.\n\n{base_instruction}"
        resp = _generate_with_retry(client, [prompt, im])
        im.close()
        input_kind = "capture_img"
    elif text_or_path:
        p = Path(text_or_path)
        raw_text = p.read_text(encoding="utf-8") if p.exists() and p.is_file() else text_or_path
        prompt = f"[참고용 외국어 게시글 원문 — 직역 금지]\n{raw_text[:8000]}\n\n{base_instruction}"
        resp = _generate_with_retry(client, prompt)
        input_kind = "input_text"
    else:
        raise RuntimeError("--viral-remake 모드에서는 --input-text 또는 --capture-img 중 하나가 필요합니다.")

    data = _extract_json_block(resp.text or "")
    data["ingest_mode"] = "viral_remake"
    data["input_kind"] = input_kind
    data["original_media_discarded"] = True
    # story_type 정규화
    sc = data.setdefault("story_concept", {})
    if sc.get("story_type") not in ("animal", "heartwarming", "trivia_humor"):
        sc["story_type"] = "heartwarming"
    return data


def main():
    ap = argparse.ArgumentParser(description="news-carousel-v1 뉴스 소스 수집기")
    ap.add_argument("--category", choices=list(CATEGORY_DESC.keys()), default="")
    ap.add_argument("--photo-mode", choices=["press_photo", "ai_editorial"], default="press_photo", help="press_photo(기본, 실제 보도사진 수집) 또는 ai_editorial(AI 일러스트)")
    ap.add_argument("--viral-remake", action="store_true", help="해외 바이럴 사연을 원본 복제 없이 새 스토리·AI 일러스트로 재구성")
    ap.add_argument("--auto-trend", action="store_true")
    ap.add_argument("--query", default="")
    ap.add_argument("--input-url", default="")
    ap.add_argument("--input-text", default="")
    ap.add_argument("--capture-img", default="")
    ap.add_argument("--out", default="raw_sources.json")
    args = ap.parse_args()

    category = args.category or ("culture" if args.viral_remake else "")
    if not category:
        ap.error("--category는 필수입니다 (단, --viral-remake 모드에서는 생략 시 culture로 자동 지정).")

    out_p = Path(args.out).resolve()
    try:
        if args.photo_mode == "press_photo":
            data = ingest_press_photo(
                category,
                query=args.query,
                input_url=args.input_url,
                work_dir=out_p.parent,
                max_articles=12,
            )
        elif args.viral_remake:
            data = ingest_viral_remake(category, text_or_path=args.input_text, img_path=args.capture_img)
        elif args.input_url:
            data = ingest_url(category, args.input_url)
        elif args.capture_img:
            data = ingest_image(category, args.capture_img)
        elif args.input_text:
            data = ingest_text(category, args.input_text)
        else:
            data = ingest_auto_trend(category, query=args.query)
    except Exception as e:
        print(f"[수집 오류] {e}", file=sys.stderr)
        sys.exit(2)

    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[수집 완료] '{data.get('topic', '')}' (출처 {len(data.get('sources', []))}건) -> {out_p}")


if __name__ == "__main__":
    main()
