---
name: news-carousel-v1
description: 인스타그램 4:5(1080×1350) 뉴스 카드뉴스 및 9:16 릴스 커버를 순수 Python(Pillow + fonttools + jsonschema)만으로 자동 제작·검수하는 독립형 스킬. 정치·경제·문화·연예·예능·스포츠 6대 카테고리, 3가지 비주얼 모드(ai_editorial, typo_data_card, verified_public), 저작권 3중 방어, 12대 QA 게이트를 제공한다. 기존 artwork-shorts-v6.2 스킬은 절대 수정하지 않는다.
---

# news-carousel-v1 (인스타그램 뉴스 카드뉴스 자동 제작 스킬)

> **[최우선 영구 고정 규칙 — 예외 없음]**
> 어떤 뉴스(URL, 본문, 보도사진, 해외사연, 1~9장 가변)를 만들든 **예외 없이 `magazine_fullbleed` 단일 기본 테마**와 **`local_profile/` 폴더의 공식 원형 로고(`channel_logo.png`)·채널 계정명(`profile.json`)**, **`Pretendard` Bold/Light 폰트 대비**를 사용한다.
> - `channel_config.json`의 `"default_theme"`은 `"magazine_fullbleed"`로 영구 고정한다.
> - 개인 계정명과 로고는 `local_profile/profile.json`, `local_profile/channel_logo.png`, `local_profile/channel_logo_dark.png`에서 읽어오며, `local_profile/`은 `.gitignore`로 GitHub 업로드에서 제외된다. (다른 PC에서는 `local_profile.example/profile.example.json`을 참고해 각자 `local_profile/`을 설정한다.)
> - 1~9장 모든 장수에서 반드시 **`1장 표지(magazine_cover) + 중간 본문들(magazine_body) + 마지막 장 엔딩(magazine_ending)`** 구조로 생성한다.
>   - `1장`: `magazine_cover`
>   - `2장`: `magazine_cover` + `magazine_ending`
>   - `3장`: `magazine_cover` + `magazine_body` + `magazine_ending`
>   - `4~9장`: `magazine_cover` + 중간 `magazine_body`들 + 마지막 `magazine_ending`
> - 표지·엔딩 하단에는 반드시 **`[brand_label] ···· [channel_logo.png] ···· [소문자 카테고리]`** 대칭 점선 바를 유지한다. (예: `your_brand_name ···· [로고] ···· entertainment`)
> **[중복 사진 제외 & 1카드 1고유 사진 원칙 — 영구 고정]**:
>   - 기사를 수집할 때 동일 장면·다른 언론사 재사용·해상도만 다른 중복 이미지(SHA-256 + 지각적 해시 dHash 검사)를 제외하고, 실제로 서로 다른 **고유 사진 장수**만 카운트한다.
>   - **이미 사용한 사진을 다른 페이지에 절대 재사용하지 않으며**, 사진 없는 단색 카드(`typo_data_card`)로 억지로 장수를 늘리지 않는다.
>   - 기사에서 확보된 **고유 사진 장수에 맞춰 처음부터 카드 장수를 추천하고 제작**한다. (고유 사진 `K`장 확보 시: `1장` 단독 표지 또는 표지 1 + 본문 `K-1` + 엔딩 1 = `min(9, K+1)`장)
> - **[`4:5 (1080×1350)` 절대 고정 & 3가지 풀블리드 배치 원칙 — 영구 고정 (`face_guard.py`)]**:
>   - 모든 출력 카드와 `preview.html`의 비율은 예외 없이 **`1080×1350` (`4:5`)**으로 영구 고정하며(`3:2`/`1:1` 전환·블러 액자·하단 검은 빈 벽 완전 금지), 1장이라도 `1080×1350`이 아니면 QA 게이트에서 무조건 불합격(FAIL) 처리한다.
>   - **① 세로 사진 또는 1인 단독 사진**: OpenCV 얼굴 인식으로 얼굴 X좌표를 가로 중심으로 맞추고 머리 위 여백을 확보해 `1080×1350` 풀블리드 배치.
>   - **② 세로 인물 사진 2장 조합**: 좌우 2분할(`540×1350` 좌 + `540×1350` 우, 가운데 3px 흰색 세로선) 풀블리드 배치.
>   - **③ 가로 16:9 2인·와이드 사진 2장 조합**: 상하 2단 분할(`1080×675` 상 + `1080×675` 하, 가운데 3px 흰색 가로선) 풀블리드 배치. (원본 자막이 있는 방송 캡처는 가급적 위쪽 칸에 배치해 하단 텍스트와 겹치지 않게 한다.)
>   - **엔딩 카드**: `4:5` 45% 반투명 실루엣 배경 + 중앙 안쪽 투명 + 얇은 흰색 테두리(`transparent_outline`) 팔로우 배지(`[흰색 로고] 흰색 계정명 [파란 팔로우 버튼 + 흰색 커서]`).
> - 예전 기본 레이아웃(`default`)이나 상하 분할(`editorial_split`)로 되돌아가는 fallback 분기는 비활성화한다.

기존 `artwork-shorts-v6.2` 폴더와 완전히 독립되어 작동하는 **순수 파이썬(Pillow + fonttools + jsonschema)** 기반 뉴스 카드뉴스 제작 도구입니다.

## 0. [최우선 규칙] 제작 전 '고유 사진 기반 장수 추천 및 사용자 확인' 대화 규칙 (1~9장 가변 지원)
- 사용자가 기사 URL, 기사 본문, 또는 주제를 주면서 **몇 장으로 만들지 숫자를 말하지 않은 경우**, 바로 이미지를 렌더링하지 말고 반드시 다음 3단계로 진행한다:
  1. **1단계 (수집·중복 사진 제외)**: 기사를 먼저 수집·분석하고, 동일 장면·다른 언론사 재사용·해상도만 다른 중복 이미지를 제외한 **실제 고유 사진 장수(`unique_photo_count`)**를 카운트한다.
  2. **2단계 (고유 사진 수 기준 추천 및 질문)**: 쉬운 한국어로 ① 기사 핵심 요약 1줄, ② **확보된 고유 사진 장수**와 그에 맞춘 추천 장수(예: 고유 사진 1장 → **1~2장**, 고유 사진 3장 → **4장**, 고유 사진 5장 → **6장**, 최대 **9장**; 단, 사진 재사용이나 단색 카드 억지 연장 없음), ③ **"몇 장으로 만들어 드릴까요?"**라고 먼저 묻고 답변을 기다린다.
  3. **3단계 (맞춤 생성)**: 사용자가 숫자를 알려주면 해당 장수로 제작하되, 확보된 고유 사진 장수를 초과할 경우 **1카드 1고유 사진 원칙**에 따라 중복 없이 가능한 최대 장수로 자동 조정해 생성한다.
- 사용자가 처음부터 `"이 기사로 3장짜리 만들어 줘"`처럼 **장수를 함께 지정한 경우**에도 고유 사진 장수 한도 내에서 곧바로 제작한다.

### 장수별 자동 카드 역할 배분 (`1장 ~ 9장`, 1카드 1고유 사진)
| 장수 | 구성 |
| --- | --- |
| **1장 (`--cards 1`)** | 단독 1장 표지(`magazine_cover`, 고유 사진 1장 사용) |
| **2장 (`--cards 2`)** | `1장` 표지(`magazine_cover`, 고유 사진 1장) + `2장` 엔딩(`magazine_ending`, 표지 블러 실루엣 배경) |
| **3~9장 (`--cards 3`~`9`)** | `1장` 표지(고유 사진 1번) + `2~(N-1)장` 본문(각 장마다 서로 다른 고유 사진 1장씩) + `N장` 엔딩(`magazine_ending`, 표지 블러 실루엣 배경) |

## 1. 지원 카테고리 (6대 분야)
- `politics` (정치): 중립·사실 중심, 단정적 명예훼손 표현 자동 차단
- `economy` (경제): 숫자·금리·지수 강조형 데이터 카드 권장, 투자 권유 문구(`매수 추천`, `무조건 오른다`) 자동 차단
- `culture` (문화): 전시·도서·공연·사회 트렌드
- `entertainment` (연예): 확인된 공식 발표 중심, 루머·명예훼손 표현 자동 차단
- `variety` (예능): 방송·OTT 화제 요약
- `sports` (스포츠): 경기 결과·기록·스코어 데이터 카드 권장

## 2. 비주얼 모드 (기본값: `press_photo` 영구 고정)
- 기사 URL이나 뉴스 주제를 주면 **항상 실제 언론사 보도사진(`press_photo`)을 1순위로 수집**해 사용한다.
- 기사에 쓸 만한 사진이 전혀 없거나 사용자가 `"AI 그림으로 그려줘"`라고 직접 요청할 때만 `ai_editorial`을 사용한다.

| 모드 | 설명 |
| --- | --- |
| `press_photo` **(기본)** | 기사 본문(일반 `<img>` 및 조선일보 `Fusion.globalContent` 등 내부 JSON)에서 실제 보도사진(최대 9장)과 사진 설명(캡션)을 자동 추출·배정하고, 우측 상단에 `©사진 언론사명`을 자동 표기 |
| `ai_editorial` | Gemini Developer API `generate_content` 최신 이미지 모델(`gemini-2.5-flash-image`, `gemini-3.1-flash-image`, `gemini-3.1-flash-lite-image`, `gemini-nano-banana-2.1` 등)로 생성한 비실존 일러스트 배경 위에 제목·본문을 합성 *(기사 사진이 없거나 사용자가 명시 요청 시에만 사용)* |
| `typo_data_card` | 사진 없이 다크/네이비/웜페이퍼 고급 배경 위에 큰 숫자(금리, 주가, 스코어)나 핵심 인용구를 배치 |
| `verified_public` | 공공누리 1유형, CC0 또는 사용자가 직접 검증한 이미지 파일만 예외적으로 사용 |

## 3. 텍스트 강조 문법 및 가독성 보호
- `{단어}` 또는 `{g:단어}` → **골드 (`#FFC947`)**
- `{r:단어}` → **레드 (`#FF6B63`)** *(배경이 붉은 계열이면 자동으로 골드 `#FFC947`로 전환해 가독성 보호)*
- `{b:단어}` → **블루 (`#7EC8FF`)**
- 줄바꿈이 일어나도 강조 색상이 중간에 깨지지 않습니다.
- 카드 하단이 밝거나 복잡하면 각진 네모 박스 대신 부드러운 암부 그라데이션(`bottom_scrim`)을 자동 합성합니다.
- 우측 상단 페이지 배지(`1/8`)는 인스타그램 UI와 겹치므로 무조건 꺼 둡니다(`show_page_badge: false`).
- 우측 하단 스와이프 화살표(`→`)는 `1장 ~ (N-1)장`에만 넣고 마지막 `N장`에서는 자동으로 뺍니다.

## 4. 저작권 3중 방어 & 13대 QA 게이트 (`pipeline.py`) + 5단계 강제 파이프라인
1. **본문 전용 크롤링 (`news_ingestor.py`)**: 언론사 기사 본문 컨테이너 내부의 이미지만 수집하고, 사이드바·많이 본 기사·하단 관련기사·다른 기사로 연결되는 링크(`<a>`) 내부 썸네일은 DOM/URL 단계에서 100% 차단한다.
2. **Gemini Vision 사진 감별사 (`photo_auditor.py`)**: 모든 후보 사진을 OpenCV 경계선 검출(다단 합성이미지 자동 분리/탈락) + Gemini Vision 1장씩 판독(`is_relevant`, `is_collage`, `scene_desc`, `cover_score`, `duplicate_group`)으로 걸러 `photo_manifest.json`을 생성하고, 탈락 사진은 `rejected_photos/`로 격리한다.
3. **사진 우선 스토리보드 매칭 (`news_bible_builder.py`)**: `photo_manifest.json`의 `scene_desc`를 입력으로 받아 각 장의 글이 배정된 사진(`photo_id`)과 100% 일치하도록 작성한다. 표지 자격(`cover_score >= 8`) 사진이 0장이거나 검증 통과 고유 사진이 3장 미만이면 즉시 제작을 중단한다.
4. **1사진 1사용 코드 강제 잠금 (`card_renderer.py`, `pipeline.py` Gate 13)**: `used_photo_ids`로 한 번 사용된 사진의 재사용·억지 2단 짝맞추기를 예외(Error)로 차단한다.
5. **엔딩 카드 투명 테두리 배지 영구 고정 (`magazine_fullbleed_renderer.py`)**: `cover_score` 최고점 단일 컷 45% 실루엣 배경 + 엔딩 팔로우 배지는 반드시 **'안쪽 투명 + 얇은 흰색 테두리(2px) + 흰색 로고(`channel_logo.png`)·흰색 계정명'**(`transparent_outline`)으로 영구 고정한다.

### 프로 매거진 에디터 4대 편집 원칙 (영구 강제)
1. **필수 팩트·직접 인용구 추출 (`mandatory_facts` Fact Lock)**: 슬라이드 집필 전 기사 원문에서 ① 핵심 사건과 원인, ② 결정적 디테일·물증, ③ 당사자 직접 인용구(`"..."`), ④ 핵심 시점·수치를 먼저 추출해 잠근다.
2. **표지 카피 길이 압축 & 스포일러 금지 & 호기심 훅(Curiosity Gap) → 2번 카드 즉시 회수 (`Hook-Payoff`)**: `scene_desc`는 사진 매칭 참고용일 뿐 본문·소제목에 옷차림·자세·표정·옆모습 등 시각 묘사 문장을 절대 쓰지 않는다. **1번 표지 제목은 기사 원문을 그대로 쓰지 말고 수식어·직함을 과감히 덜어내(예: `"브랜드 컨설턴트 노희영의 새로운 도전"` → `"노희영의 새로운 도전"`) 한 줄당 공백 포함 10~12자 이내, 기본 2줄 구성(고유명사 등으로 불가피할 경우 최대 3줄)으로 시선이 바로 꽂히는 매거진 스타일로 압축 작성**하며, `"사실무근"`, `"부인"`, `"해프닝"` 등 최종 결론 스포일러를 절대 적지 않고 사건 발단 + 궁금증만 던진 뒤 **2번 카드**에서 즉시 결론과 공식 입장을 시원하게 밝힌다.
3. **뉴스 물증 사진 우선권 (`evidence_score >= 8`)**: 사건의 결정적 물증(예: 이마 반창고, 현장 증거)을 직접 보여주는 사진은 본문 카드에 최우선 배정한다.
4. **편집국장 최종 팩트 검수 게이트 (`Gate 14`)**: 필수 팩트/인용구 누락, 2번 카드 떡밥 회수 실패, Alt-Text 금지 표현, **사족 감상 카드**, **인용구 발언자 오보(원문 `발언자 + 대사` 대조)**, **방송 일시·발매일 중복 안내(마지막 본문 카드 1회만 허용)** 발견 시 렌더링을 차단하고 원고를 자동 재작성한다.
   - **사족 감상 카드 금지 & 탄력적 5~6장 완결**: 구체적 사건·에피소드·대사가 본문 3장으로 완결되면 억지로 장수를 늘리지 않고 **5장(표지 1 + 본문 3 + 엔딩 1)**으로 완결한다. 본문 마지막 카드는 조연·게스트 단독 클로즈업으로 끝내지 않고 주인공 또는 전체 현장 컷으로 마무리한다.
   - **좌우 2분할 안쪽 시선 법칙 (`Inward Gaze Rule`, `photo_auditor.py`, `news_bible_builder.py`)**: 모든 인물 사진의 시선(`gaze_direction`: `left`/`right`/`front`)을 판독해, `split_h` 왼쪽 칸은 `right` 또는 `front`만, 오른쪽 칸은 `left` 또는 `front`만 허용하며, 어긋나면 좌우 칸 위치만 맞바꾼다(**좌우 반전 `mirror/flip`은 팩트 왜곡 방지를 위해 절대 금지**).
   - **인물 본인 식별 확실성 (`identity_confidence >= 8`, `photo_auditor.py`)**: 기사 속 인물 본인임이 정면/반측면에서 누구나 한눈에 알아볼 수 있을 만큼 확실한(`identity_confidence >= 8`) 사진만 허용하며, 8점 미만은 표지·본문 모두에서 즉시 탈락시킨다. 좌우 2분할 표지는 밝기·색감 톤이 어울리는 공식 행사·보도사진끼리 우선 매칭한다.
   - **본문 하단 얼굴-텍스트 침범 방지 & 출처 표기 정제 (`face_guard.py`, `magazine_fullbleed_renderer.py`, `news_ingestor.py`)**: `split_v` 아래 칸은 얼굴이 본문 텍스트(`y: 960px` 부근)를 침범하지 않도록 상단 여백을 줄여 얼굴을 위로 끌어올려 크롭하며, 우상단 출처 표기(`©사진 ...`)의 `@topstarnews` 등 SNS 아이디는 `톱스타뉴스` 등 깔끔한 한글 언론사명으로 자동 정제한다.
5. **배치 모음판 중복 제거 & 하단 원문 글씨 오염 차단 (`photo_auditor.py`)**: 통과 사진 전체를 Contact Sheet 모음판으로 묶어 Gemini Vision 배치 비교를 한 번 더 수행하고, 동일 원본 컷·크롭 변형은 그룹당 깨끗한(`has_bottom_text=false`) 1장만 남긴다. 하단 35%에 SNS/방송 자막이 남은 컷은 상단 클린 크롭 또는 탈락시켜 본문과 글씨 겹침을 원천 차단한다.
6. **단일 이슈 6~7장 매거진 리듬 & 4대 업그레이드 (`news_ingestor.py`, `photo_auditor.py`, `face_guard.py`, `magazine_fullbleed_renderer.py`)**:
   - **기사 성격별 사진 필터 유연화 (`photo_auditor.py`)**: 기사를 **유형 A(`scene_report`: 방송 회차 예고·현장 르포)**와 **유형 B(`person_issue`: 열애설·결혼설·공식 입장·컴백·근황 등 인물 이슈)**로 자동 분류한다. 유형 A는 해당 회차 현장 스틸컷만 허용(과거 자료사진 차단)하고, 유형 B는 주인공 및 상대방의 깨끗한 공식석상·보도 프로필 사진을 정상 허용하며 커플 이슈는 **좌우 2분할(`split_h`)** 구성을 적극 활용한다.
   - **MSN 등 동적 링크 우회 수집 & 4~5장 완결 보장 (`news_ingestor.py`)**: `msn.com` 슬라이드쇼(`ss-...`) 등 JS 동적 URL 입력 시 URL 슬러그와 검색 그라운딩으로 실제 기사 키워드를 복원해 네이버엔터·주요 언론사 4~6곳을 교차 검색하고, 고유 사진 최소 3~4장을 확보해 4~5장 완결 캐러셀로 제작한다.
   - **표지 품격·자료사진 차단·인물 매칭**: 고개 숙인 정수리·뒷모습·눈 안 보임·초점 불량 컷(`is_head_down_or_crown=true`)은 표지뿐만 아니라 **본문 카드(상하 2단 포함)에서도 전면 탈락**시키며, 과거 행사·기자회견 자료사진(`is_archive_mismatch=true`)은 현장 스틸컷 우선 시 차단한다.
   - **진짜 주인공 잠금 & 주객전도 방지 (`photo_auditor.py`, `news_bible_builder.py`)**: 기사의 진짜 주인공(`main_protagonists`)과 게스트/조연(`supporting_people`)을 분리 추출해, **1번 표지와 마지막 엔딩 배경에는 반드시 진짜 주인공이 선명하게 나온 사진만 허용**(조연 단독 컷 표지·엔딩 영구 금지)하고, 조연 중심 사진은 전체 카드뉴스에서 **최대 1~2장 이하**로 제한한다.
   - **3중 인물 본인 잠금장치 (타인 사진 혼입 원천 차단 — `news_ingestor.py`, `photo_auditor.py`, `news_bible_builder.py`, `pipeline.py`)**:
     1. **HTML 사진 캡션·`alt` 이름표 수집 & 타인 즉시 하드 컷 (`news_ingestor.py`)**: 이미지 수집 시 각 사진의 원본 HTML 캡션(`<em class="img_desc">`, `<figcaption>`, `alt`, 직전/직후 문단)과 기사 제목을 `photo_meta.json`에 함께 저장한다. 기사 본문에서 주인공 외 다른 인물(`other_mentioned_people`)을 먼저 추출한 뒤, 캡션·`alt`·제목에 타인 이름이 들어 있고 주인공 이름이 없으면 Vision 검사 전에 즉시 `rejected_photos/`로 탈락시킨다. 추가 교차 검색도 반드시 **기사 제목에 주인공 이름이 직접 포함되고 타인 단독 기사가 아닌 기사**에서만 사진을 수집한다.
     2. **기준 사진(`Anchor Photo`) 확정 + 비교 모음판(Comparison Sheet) 동일 인물 일괄 대조 (`photo_auditor.py`)**: HTML 캡션과 기사 제목 모두에 주인공 이름이 명시된 가장 선명한 단독 정면 컷 1장을 `anchor_photo`로 확정(없으면 `주인공 포토/프로필` 단독 보도기사에서 확보)한다. `anchor_photo`를 `[00]` 기준에 두고 나머지 후보 사진을 한 장의 `comparison_sheet_*.jpg`에 나열해 Gemini Vision으로 눈·코·입·얼굴형·광대·치아 등 물리적 동일 인물 여부(`same_person_as_anchor`, 확신도 8점 이상)를 일괄 대조해 단독 주인공 기사에서 조금이라도 의심스러운 타인 사진은 예외 없이 탈락시킨다. **복수 주인공(2인 이상) 기사에서는 각 주인공마다 개별 `anchor_photo`를 1장씩 확보하고, 2인 이상 사진(커플·단체 컷)은 사진 속 모든 인물이 주인공 기준 사진들과 일치(확신도 8점 이상)할 때만 통과시키며 주인공 1명 + 제3자가 함께 찍힌 사진은 `rejected_photos/`로 즉시 탈락시킨다(단독 컷도 각 주인공 본인만 허용).**
     3. **가짜 인용구 금지 (`news_bible_builder.py`)**: 큰따옴표(`"..."`)는 실제 인물·소속사·관계자의 직접 발언에만 사용하며, 기자의 서술 문장(예: `"이세영은 3위를 차지했다"며`)을 인용구처럼 묶는 표현은 Gate 14에서 차단한다.
   - **고화질 원본 수집 & 확대 배율 1.8배 물리 제한 & 선명도(Blur) QA 게이트 (`news_ingestor.py`, `face_guard.py`, `magazine_fullbleed_renderer.py`, `pipeline.py`)**: 네이버엔터(`?type=w647` 등)·언론사 썸네일 파라미터를 제거해 고해상도 원본을 우선 수집한다. 크롭한 원본 영역의 가로폭이 **`600px` 미만**이거나 **1.8배 초과 확대(Upscale)**가 필요한 가로 16:9 스틸컷은 단독 `4:5` 억지 확대를 금지하고 **상하 2단 시네마 컷(`split_v`, 각 `1080×675`)**으로 배치한다. 최종 렌더링된 각 카드(엔딩 제외)는 OpenCV Laplacian 선명도 점수(`>= 45.0`)를 통과해야 한다.
   - **얼굴 잘림 0% & 3종 비주얼 리듬**: OpenCV 얼굴 박스를 `x: 10%~90%` 안전 여백 내에 보호하고, 단독 히어로 컷·좌우 2분할(`split_h`)·상하 2단 시네마 컷(`split_v`)을 리듬감 있게 교차 배치한다.
   - **본문 미니멀 포맷 (`magazine_body`)**: 영문 에디토리얼 라벨(`01 · ISSUE` 등), 제목 우측 날짜/핵심 수치, 좌측 상단 로고를 모두 제거하고, 우상단 `©출처명` + 하단 `y=58%~100%` 선형 암부 그라데이션(바닥 alpha `235`) 위에 왼쪽(`x=78px`, 최대 폭 `924px`) `Pretendard Bold(39px, #FFFFFF)` 소제목 + `30px` 간격 + `Pretendard Light(28px, #F2F2F5, 줄간격 1.58)` 본문(마지막 줄 끝 `y <= 1215px`) + 하단 정중앙(`x=540px, y=1295px`) 반투명(`65%`) `36×36px` 로고만 배치한다. 엔딩 카드의 투명 테두리 팔로우 배지(`transparent_outline`)는 영구 유지한다.

### 기존 12대 + 13번 QA 게이트 목록
1. JSON 스키마 규격 검사 (`news_bible.schema.json`)
2. 6대 카테고리 유효성 검사
3. 3대 비주얼 모드 유효성 검사
4. AI 프롬프트 내 실존 인물·초상(`portrait`, `face`, `celebrity`, `photorealistic person` 등) 금지 (**즉시 차단**)
5. 출처 정보 최소 1건 이상 등록 검사
6. 원문 기사 대비 5-gram 연속 어절 일치율 20% 초과 차단 (표절 방지)
7. 인스타그램 민감어 자동 순화/차단 (`학대→ㅎ대`, `마약→ㅁ약`, `살인→ㅅ인`, `성폭행→ㅅ폭행`, `자살→ㅈ살`, `흉기→ㅎ기`, `필로폰→필ㄹ폰`, `사망→ㅅ망`, `폭행→ㅍ행`, `성추행→ㅅ추행`)
8. 정치/연예 분야 단정적 명예훼손 표현 차단
9. 경제 분야 투자 권유 표현 차단 (`매수 추천`, `무조건 오른다` 등)
10. `show_page_badge: false` 강제 확인
11. `{중괄호}` 짝 맞음 확인
12. `verified_public` 이미지 경로 및 라이선스 명시 확인

## 5. 완성본 저장 경로
- `E:\인스타 카드뉴스\완성본\{YYYYMMDD}_{category}_{slug}\ko\`
  - `slide_01.jpg` ~ `slide_0N.jpg` (1080×1350, 4:5) — **인스타그램·스마트폰 갤러리 정렬용 EXIF 촬영 일시 자동 주입** (`exif_utils.py`): `slide_01.jpg`를 현재 시각으로 두고 `slide_02.jpg`는 10초 전, `slide_03.jpg`는 20초 전… 순으로 `DateTimeOriginal(0x9003)`·`DateTimeDigitized(0x9004)`·`DateTime(0x0132)` EXIF 태그 및 OS 파일 수정 시간(`os.utime`)을 자동 기록해 최신순 갤러리에서 왼쪽 위부터 `1 → 2 → 3` 순서로 정렬된다.
  - `debug_safezone_grid.jpg` (안전 영역 점검용)
  - `reels_cover_9x16.jpg` (`--reels-cover-only` 실행 시 생성)
  - `instagram_caption_ko.txt`
  - `pinned_comment_ko.txt`
  - `evidence/sources.json`, `evidence/visual_rights.json`

## 6. 기사 URL 원패스 자동 제작 규칙 (`--input-url`)
- **사용자가 기사 URL을 주면 `--input-url` 옵션으로 바로 제작한다.**
- 수집 단계(`news_ingestor.py`) 동작 방식:
  1. `trafilatura` 라이브러리와 Gemini API의 `url_context` 도구를 함께 사용해 기사 제목·작성일·언론사·본문 텍스트만 추출한다.
  2. 로그인이 필요하거나 유료·보안 차단(CAPTCHA 등)된 페이지는 친절한 한국어 안내 메시지를 출력하고, `--input-text` 또는 `--capture-img` 대안을 안내한다.
  3. 추출된 핵심 사건 키워드로 Gemini `google_search` 그라운딩(한도/오류 시 Google News RSS 자동 전환)을 실행해 **같은 이슈를 다룬 다른 언론사 기사 1~2건**을 `raw_sources.json`에 자동으로 함께 담는다.
  4. **기사 웹페이지 안의 보도사진이나 언론사 이미지는 절대 다운로드하거나 사용하지 않는다.**

## 7. 해외 바이럴 사연 재창작 규칙 (`--viral-remake`)
- **원본 사진·원문 문장 복제 금지**: 사용자가 해외 게시글 캡처(`--capture-img`)나 외국어 글(`--input-text`)을 주면, 원문을 직역하지 않고 사건의 **핵심 줄거리·분위기·일반화된 등장 대상**만 `story_concept` JSON으로 추출한다.
- 입력으로 받은 원본 해외 사진은 **상황 파악 참고용으로만 읽고 폐기**하며, 카드 배경으로 절대 복사·합성하지 않는다.
- 사연 성격에 따라 3가지 톤을 자동 선택한다:
  - `animal` (동물/반려동물): 귀엽고 따뜻한 관찰자 설명체(`-했습니다`), 포인트 이모지 소량 활용
  - `heartwarming` (감동/미담): 담담한 서술체(`-했습니다`), 여운 있는 마무리
  - `trivia_humor` (신기한 잡학/유머): 흥미로운 질문으로 시작하는 설명체(`-했습니다`)
- AI 일러스트 프롬프트는 원본 구도나 특정 인물 얼굴을 베끼지 않고, 따뜻한 3D 일러스트·동화풍·시네마틱 아트 스타일로 새로 작성한다.
- 인스타그램 캡션 하단에 `"해외 온라인 커뮤니티에서 화제가 된 사연을 바탕으로 새롭게 재구성한 콘텐츠입니다."` 문구를 자동 삽입한다.

## 8. 실행 방법
### 해외 바이럴 사연 8장 원패스 재창작 (`--viral-remake`)
```powershell
python scripts/pipeline.py run --viral-remake --input-text "외국어 사연 글" --theme editorial_split --cards 8 --lang ko
python scripts/pipeline.py run --viral-remake --capture-img "캡처이미지경로" --theme editorial_split --cards 8 --lang ko
```
*(생략 시 `--category`는 `culture`로 자동 지정됩니다.)*

### URL 한 줄로 9장 상하 분할(`editorial_split`) 카드뉴스 원패스 제작
```powershell
python scripts/pipeline.py run --category <분야> --input-url "기사URL" --theme editorial_split --cards 9 --lang ko
```

## 8-1. 풀블리드 매거진형 테마 (`magazine_fullbleed`, `@daytripper_mag` 데이트리퍼 매거진)
- **폰트**: `assets/fonts/`에 자동 설치된 `Pretendard` (`ExtraBold`, `Bold`, `SemiBold`, `Regular`, `Light`)를 사용해 제목과 본문의 굵기 대비를 선명하게 표현한다.
- **공식 브랜드 채널 로고 규칙 (`local_profile/profile.json` & `local_profile/channel_logo.png`)**:
  - 각 PC의 `local_profile/profile.json`에서 `channel_handle`, `brand_label`, `channel_name_ko`를 읽어오며, 로고 이미지는 `local_profile/channel_logo.png`(밝은 라인)와 `local_profile/channel_logo_dark.png`(어두운 라인)를 사용한다. (`local_profile/`이 없으면 `local_profile.example/profile.example.json` 기본값으로 안전하게 동작한다.)
  - **공식 기본 로고 이미지 (속이 투명한 라인 로고 영구 고정)**: 원 안쪽 배경도 모두 투명(`alpha=0`)으로 비워 둥근 링과 심볼 선만 남긴 2종 PNG를 사용한다.
    - `local_profile/channel_logo.png`: 흰색 테두리 링 + 흰색 심볼 선(내·외부 완전 투명) → 어두운 사진 배경 상단·하단 중앙 및 엔딩 카드 투명 테두리 팔로우 배지 내부 기본 사용.
    - `local_profile/channel_logo_dark.png`: 짙은 검은색(`#18181F`) 테두리 링 + 심볼 선(내·외부 완전 투명) → 밝은 배경 예외 사용 전용.
  - **코드 재생성 금지**: `channel_config.json`의 `logo_style`은 `"custom_image"`로 고정하며, `scripts/logo_generator.py`는 `local_profile/`에 공식 이미지가 존재할 때 절대 코드로 새로 그려 덮어쓰지 않는다.
  - **배치 위치**: 모든 카드뉴스 테마(`magazine_fullbleed`, `editorial_split`, 기본 `card_renderer.py`)의 표지·엔딩·본문 **하단 중앙 심볼 자리**에만 `local_profile/channel_logo.png`를 합성한다. (사진 카드 좌측 상단에는 로고를 표시하지 않는다.) 미리보기 HTML(`preview.html`) 상단 헤더에도 동일 로고를 표시한다.
- **레이아웃 구성 (1080×1350, 1~9장 가변 지원)**:
  - **공통**: 전체 화면 풀블리드 배경 + 하단(`y: 55% ~ 100%`) 부드러운 검은색 선형 그라데이션. 비교 이미지 2장이 들어오면(`image_paths` 또는 `image_path_2`) 좌우 50:50 세로 분할 콜라주로 자동 배치.
  - **표지(`magazine_cover`, 1장)**: 우측 상단 출처 표기(좌측 상단 로고 없음) + 하단 왼쪽(`x: 70px`, 최대 폭 `940px`) `Pretendard ExtraBold` 고정 크기(`90px`, `min_font_size = 82px` 하한선 준수, 줄간격 `1.22`) 기본 2줄(불가피 시 축소 대신 어절 단위 최대 3줄 줄바꿈 + 하단 그라데이션 자동 위로 확장) 흰색 제목(흰색 박스 워드마크 미사용) + 하단(`y: 1265px`) `[brand_label] ····· [원형 로고] ····· [소문자 카테고리]` 대칭 바.
  - **본문(`magazine_body`, 중간 장)**: 좌측 상단 로고·영문 에디토리얼 라벨·날짜/수치 없이 미니멀 구성. 우측 상단(`x: 1020px, y: 45px`) `©출처명` + 하단 `y: 50%~100%` 선형 암부 그라데이션(바닥 alpha `235`) + 하단 왼쪽(`x: 70px`, 최대 폭 `940px`) `Pretendard ExtraBold(50px, #FFFFFF)` 소제목(은은한 드롭 섀도우) + `22px` 간격 + `Pretendard Regular(35px, #F2F2F5)` 본문(줄간격 `1.48`, 3줄 완결, 마지막 줄 끝 `y <= 1230px` 하단 밀착으로 얼굴 침범 방지) + 하단 정중앙(`x: 540px, y: 1295px`) 미니 반투명 로고(`36×36px`, 투명도 `65%`).
  - **글씨 없는 순수 사진 카드(`Photo-Only`, `magazine_body` 또는 `image_only`에서 `headline`·`body`/`subtext`가 모두 빈 경우)**: 하단 암부 그라데이션(`bottom_scrim`)과 하단 중앙 미니 로고를 모두 생략하고 원본 사진을 그대로 출력한다. (`press_photo` 등 출처가 있을 때만 우측 상단 `©출처명`을 작게 유지한다.)
  - **엔딩(`magazine_ending`, 마지막 장)**: 표지 또는 `cover_score` 최고점의 깨끗한 단일 인물 컷(검은 띠·합성 금지)에 약한 가우시안 블러(`radius=4`) + 약 `45%` 어두운 오버레이(`rgba(0,0,0,0.45)`)만 적용한 **반투명 실루엣 배경** + 상단 2줄 문구(`새로운 소식` / `'채널명'과 함께 만나보세요.`) + **엔딩 팔로우 배지는 반드시 '안쪽 투명 + 얇은 흰색 테두리 + 흰색 로고·흰색 계정명'(`transparent_outline`)으로 영구 고정**(`540×104px`, 모서리 반지름 `14px`, 투명 바탕 + 흰색 테두리 `2px` / 좌측 `channel_logo.png` `58×58px` + 중앙 `[brand_label]` `30px` Bold `#FFFFFF` + 우측 `#4A6CF7` 파란 버튼 `122×52px` `radius 11px` `팔로우` `30px` Bold + 흰색 마우스 커서 아이콘) + `- 실시간 소식 받아보기 -` + 출처 요약 + 하단 중앙 반투명(`65%`) 속이 투명한 흰색 라인 심볼(`y: 1230px`). 흰색 채움 박스 워드마크는 사용하지 않는다.
- **실행 예시**:
```powershell
python scripts/pipeline.py run --category economy --input-url "기사URL" --theme magazine_fullbleed --cards 5 --lang ko
python scripts/card_renderer.py sample_magazine_fullbleed_bible.json
python scripts/logo_generator.py
```

### 실제 보도사진 9장 시사 카드뉴스 (`--photo-mode press_photo`, `@news100.society` 스타일)
```powershell
python scripts/pipeline.py run --category society --photo-mode press_photo --query "검색 키워드" --theme editorial_split --cards 9 --lang ko
python scripts/pipeline.py run --category economy --photo-mode press_photo --input-url "대표기사URL" --theme editorial_split --cards 9 --lang ko
```
- **수집 규칙 (중복 사진 제외 & 1카드 1고유 사진 원칙)**:
  - 단일·다중 기사 본문에서 유효 보도사진(최대 9장)을 수집하되, **동일 장면·다른 언론사 재사용·해상도만 다른 중복 이미지(URL·SHA-256·지각적 해시 dHash)**는 수집 단계에서 즉시 제외하고 **고유 사진 장수**만 카운트한다.
  - 이미 사용한 사진을 다른 페이지에 절대 재사용(순환 배치)하지 않으며, 사진 없는 단색 카드(`typo_data_card`)로 억지로 장수를 늘리지 않고 **확보된 고유 사진 장수에 맞춰 카드 장수를 추천·제작**한다.
  - 기자 프로필 아이콘·언론사 로고·배너 광고·SNS 공유 버튼·`1x1` 추적 픽셀·가로 `500px` 미만·작은 정사각형 썸네일 아이콘은 자동 차단한다.
- **저작권·출처 표기**: 원본 파일명·언론사명·원본 기사 URL을 `evidence/visual_rights.json`에 기록하고, 슬라이드 우측 하단에 `사진 [언론사명] · N / 9`, 캡션 하단에 `참고: [대표언론사] 외 [N]곳 보도`를 자동 표기한다.
- **상업성 차단**: `press_photo` 슬라이드에 `공동구매`, `협찬`, `할인코드`, `구매 링크` 등 상업·광고 문구가 들어가면 `pipeline.py` Gate 12에서 자동 차단한다.
- **모드 전환**: 기본값은 `press_photo`(실제 보도사진 우선)이며, 사용자가 요청하거나 사진이 없을 때만 `--photo-mode ai_editorial`로 전환할 수 있다.
- `<분야>`: `politics`, `economy`, `culture`, `entertainment`, `variety`, `sports`
- 위 한 줄로 `[URL 읽기 및 다른 언론사 추가 검색 → 팩트 추출 및 백지 재집필 → 초상권·표절률 사전검사 → AI 배경 생성 → 9장 상하 분할 카드 렌더링 → 캡션/증빙 저장 → 사후검사]`까지 한 번에 완료되며 `E:\인스타 카드뉴스\완성본\{YYYYMMDD}_{category}_{slug}\ko\`에 저장된다.

### 수동 단계별 실행
```powershell
python scripts/news_ingestor.py --category economy --input-url "기사URL" --out raw_sources.json
python scripts/pipeline.py preflight sample_news_bible.json
python scripts/card_renderer.py sample_news_bible.json
python scripts/exporters.py sample_news_bible.json
python scripts/pipeline.py qa sample_news_bible.json
```
