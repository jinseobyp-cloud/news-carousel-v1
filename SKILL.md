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
> - **[무블러·무액자·무잘림 `1:1` / `4:5` 자동 선택 및 상단 밀착 그라데이션 원칙 — 영구 고정 (`face_guard.py`)]**:
>   - 표지·본문 카드에서 사진 뒤나 위아래에 흐린 블러(`GaussianBlur`)를 까는 코드와 액자식 여백 배치는 **완전 금지**한다. *(단, 마지막 엔딩 카드의 45% 반투명 실루엣 + 중앙 팔로우 배지만 유지한다.)*
>   - **경우 A — 가로 사진(`width > height`, 유튜브 16:9 등)이 과반수인 기사**: 게시물 전체를 **`1080×1080` (1:1)** 규격으로 자동 전환하고, 딥블랙(`#0B0C0F`) 바탕 위 **상단(`y=0`)·좌우(`x=0~1080`)에 원본 사진 전체를 잘림 없이 100% 밀착 배치**한 뒤, 사진 하단 약 `110px`에만 `#0B0C0F` 자연 그라데이션을 연결하고 아래 영역에 제목·본문·하단 바를 배치한다.
>   - **경우 B — 세로 사진(`height >= width`)이 과반수인 기사**: **`1080×1350` (4:5)** 풀블리드 규격을 유지하되, 정중앙 크롭을 금지하고 **사진 맨 위(머리·얼굴 상단) 기준(Top-Anchor)** 및 얼굴 X좌표 추적으로 사람 머리·얼굴 잘림을 막는다. (`preview.html`도 `1:1` / `4:5` 비율에 맞춰 자동 연동된다.)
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

## 4. 저작권 3중 방어 & 12대 QA 게이트 (`pipeline.py`)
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
    - `local_profile/channel_logo.png`: 흰색 테두리 링 + 흰색 심볼 선(내·외부 완전 투명) → 어두운 사진 배경 상단·하단 중앙 등 기본 사용.
    - `local_profile/channel_logo_dark.png`: 짙은 검은색(`#18181F`) 테두리 링 + 심볼 선(내·외부 완전 투명) → 엔딩 카드의 작은 흰색 사각형 팔로우 배지 내부 전용.
  - **코드 재생성 금지**: `channel_config.json`의 `logo_style`은 `"custom_image"`로 고정하며, `scripts/logo_generator.py`는 `local_profile/`에 공식 이미지가 존재할 때 절대 코드로 새로 그려 덮어쓰지 않는다.
  - **배치 위치**: 모든 카드뉴스 테마(`magazine_fullbleed`, `editorial_split`, 기본 `card_renderer.py`)의 표지·엔딩·본문 **하단 중앙 심볼 자리**에만 `local_profile/channel_logo.png`를 합성한다. (사진 카드 좌측 상단에는 로고를 표시하지 않는다.) 미리보기 HTML(`preview.html`) 상단 헤더에도 동일 로고를 표시한다.
- **레이아웃 구성 (1080×1350, 1~9장 가변 지원)**:
  - **공통**: 전체 화면 풀블리드 배경 + 하단(`y: 55% ~ 100%`) 부드러운 검은색 선형 그라데이션. 비교 이미지 2장이 들어오면(`image_paths` 또는 `image_path_2`) 좌우 50:50 세로 분할 콜라주로 자동 배치.
  - **표지(`magazine_cover`, 1장)**: 우측 상단 출처 표기(좌측 상단 로고 없음) + 하단 왼쪽(`x: 70px`) `Pretendard ExtraBold` 2줄 흰색 제목(흰색 박스 워드마크 미사용) + 하단(`y: 1265px`) `[brand_label] ····· [원형 로고] ····· [소문자 카테고리]` 대칭 바.
  - **본문(`magazine_body`, 중간 장)**: 우측 상단(`x: 1020px, y: 45px`) `©출처명` + 하단 왼쪽(`x: 75px`) `Pretendard Bold(44px)` 제목과 같은 줄 오른쪽 `Pretendard SemiBold(26px)` 날짜/핵심 수치 + 아래 `Pretendard Light(30px)` 3줄 본문(`#EAEAEF`, 줄간격 1.48) + 하단 정중앙(`x: 540px, y: 1295px`) 미니 반투명 심볼.
  - **엔딩(`magazine_ending`, 마지막 장)**: 표지 배경에 약한 가우시안 블러(`radius=4`) + 약 `45%` 어두운 오버레이(`rgba(0,0,0,0.45)`)만 적용한 **반투명 실루엣 배경** + 상단 2줄 문구(`새로운 소식` / `'채널명'과 함께 만나보세요.`) + **중앙 하얀 테두리 투명 팔로우 박스**(`540×104px`, 모서리 반지름 `14px`, 투명 바탕 + 흰색 테두리 `2px` / 좌측 `channel_logo.png` `58×58px` + 중앙 `[brand_label]` `30px` Bold `#FFFFFF` + 우측 `#4A6CF7` 파란 버튼 `122×52px` `radius 11px` `팔로우` `30px` Bold + 마우스 커서 아이콘) + `- 실시간 소식 받아보기 -` + 출처 요약 + 하단 중앙 반투명(`65%`) 속이 투명한 흰색 라인 심볼(`y: 1230px`). 흰색 박스 워드마크는 사용하지 않는다.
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
