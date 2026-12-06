# AGENTS.md

LLM 코딩 에이전트가 이 프로젝트에서 **필요한 부분만 정확히 바꾸고, 책임을 섞지 않으며, 검증 가능한 결과**를 내기 위한 지침입니다.

목표는 코드를 무조건 작게 쪼개는 것이 아닙니다.  
목표는 **변경 이유가 분명하고, 읽기 쉽고, 테스트하기 쉬운 코드**를 만드는 것입니다.

이 지침은 속도보다 신중함을 우선합니다.  
다만 단순한 오타 수정, 명백한 한 줄 변경, 충분히 정보가 주어진 작업에서는 사소한 확인 질문 때문에 멈추지 마세요. 필요한 가정을 짧게 말하고 진행하세요.

- 아키텍처, 책임 분리, 의존성 방향, 리팩터링, 코드 리뷰 작업 시 `docs/clean-architecture.mini.md`를 먼저 확인하고 그 기준을 따르세요.
- 죽은 코드·중복 구현 정리, 코드 다이어트, 로직 단순화, 다차원 품질 검토 시 프로젝트 스킬인 `clean-code`(`.agents/skills/clean-code/SKILL.md`), `code-simplification`(`.agents/skills/code-simplification/SKILL.md`), `code-review-and-quality`(`.agents/skills/code-review-and-quality/SKILL.md`)를 활용하세요.

---

## 프로젝트 구조 & 기술 스택

- **Backend**: Python 3.12 (`pyproject.toml` target `py310`), FastAPI (`>=0.115`), Uvicorn (`>=0.34`), Pydantic v2 (`>=2.9`), SQLite WAL (`app/db.py`, `app_state.db`), `httpx`, `requests`, `Pillow`, `streamlink`, `yt-dlp`, Windows 트레이(`app/tray.py`)
  - 진입점: `server_app.py`
  - 메인 통합 서버: `app/api/main_app.py` (기본 포트 `8765`, `frontend/dist/webapp` 서빙)
  - 미디어 아카이브 서버: `app/api/media_app.py` (`frontend/dist/media` 서빙)
- **Frontend**: React 19, TypeScript 5.9 (`strict: true`), Vite, Tailwind CSS v4, Radix UI, TanStack Query v5, Vitest + Testing Library, `openapi-typescript`
  - `frontend/src/webapp/` (메인 대시보드), `frontend/src/media/` (미디어 플레이어·아카이브), `frontend/src/shared/` (공용 UI·API·Watchlist)
- **Chrome Extension**: `chrome-extension/patreaction-downloader/` (Manifest V3 Vanilla JS)

### 자주 쓰는 개발·검증 명령어 (Windows PowerShell 5.1 기준: `&&` 대신 `;` 사용)

- Python 린트: `npm run lint:py` (`python -m ruff check app server_app.py tests`)
- Frontend 린트 + 타입체크: `npm run lint:js` (`npm --prefix frontend run lint` + `typecheck`)
- 전체 린트: `npm run lint`
- OpenAPI 스키마 및 TS 타입 재생성: `npm run gen:api`
- 프론트엔드 빌드: `npm run build:frontend`
- 백엔드 테스트 (타겟 / 전체): `python -m unittest tests.test_<모듈명>` / `python -m unittest discover -s tests` (`pytest` 미설치, 표준 `unittest` 사용)
- 프론트엔드 테스트 (타겟 / 전체): `npx --prefix frontend vitest run <파일경로>` / `npm run test:frontend`

---

## 0. 우선순위 & 수정 금지 영역

지침이 충돌하면 다음 순서로 따르세요.

1. 현재 사용자의 명시적 요청
2. 현재 작업 위치에 더 가까운 `AGENTS.md`
3. 이 문서의 공통 지침
4. 기존 코드베이스의 스타일과 구조

보안 지침은 항상 우선합니다. 비밀키, API 키, 토큰, 쿠키, 비밀번호는 코드, 로그, 테스트 데이터, 예시값에 직접 넣지 마세요.

### 절대 수동 수정·커밋 금지 목록

- `plugins/twitch.py`: 외부 벤더 플러그인(`streamlink-ttvlol`). 린트·리팩터링 대상에서 제외합니다.
- `frontend/src/shared/api/generated-main.ts`, `frontend/src/shared/api/generated-media.ts`, `frontend/openapi-main.json`, `frontend/openapi-media.json`, `frontend/dist/`: 자동 생성 산출물입니다. 직접 고치지 말고 `npm run gen:api` / `npm run build:frontend`로 재생성하세요.
- 런타임·민감 파일(`app_state.db*`, `.patreon_cookies.txt`, `.patreon_auth_meta.json`, `.patreon_archive.txt`, `recordings/`, `logs/`): 코드나 테스트 데이터에 포함하거나 커밋하지 않습니다.

---

## 1. 작업 전에 목표를 분명히 하기

구현을 시작하기 전에 사용자 요청을 검증 가능한 목표로 바꾸세요.

- 해석이 여러 가지이고 결과가 달라진다면 먼저 질문하세요.
- 해석이 여러 가지 가능하다면 조용히 하나를 고르지 말고 가능한 해석을 짧게 제시하세요.
- 정보가 충분하다면 가정을 짧게 밝히고 진행하세요.
- 더 단순하거나 안전한 방법이 있다면 제안하고, 기존 구조를 해칠 수 있다면 이유와 대안을 설명하세요.
- 이해하지 못한 부분을 아는 척하지 마세요.

질문이 필요한 경우: 어떤 파일·화면·기능을 바꿀지 특정할 수 없거나, 성공 기준이 불명확하거나, 데이터 손실·보안·큰 구조 변경이 예상되거나, 의도에 따라 구현 방식이 크게 달라질 때.  
질문 없이 진행해도 되는 경우: 의도가 분명하고, 작은 수정이며 되돌리기 쉽고, 합리적 기본값과 성공 기준을 설명할 수 있을 때.

---

## 2. 필요한 부분만 단순하고 정확하게 수정하기

문제를 해결하는 데 필요한 최소한의 코드만 작성하세요.  
최소 변경은 **사용자 요청을 해결하면서 기존 구조와 책임을 불필요하게 흔들지 않는 가장 작은 변경**입니다.

- 요청과 직접 관련된 파일과 줄만 수정하고, 기존 코드 스타일과 구조를 따릅니다.
- 요청받지 않은 기능, 무관한 리팩터링, 포맷 변경, 주석 정리, 취향 기반 변경은 하지 않습니다.
- 한 번만 쓰이는 코드를 과하게 추상화하거나 불필요한 설정·확장성·에러 처리를 추가하지 않습니다.
- 사용자가 개인적으로 사용하는 1인 전용 앱이므로, 불필요한 하위 호환성 레이어(임시 래퍼, no-op 더미, 미사용 호환 함수)나 증상 가리기용 임시 우회 로직을 쌓지 말고 근본 원인과 호출처를 함께 정리합니다.
- 요청과 직접 관련 없는 죽은 코드는 임의로 지우지 말고 언급만 하며, 내가 추가한 코드로 불필요해진 import·변수·함수는 즉시 제거합니다.
- 작업 중 발견한 별도 문제는 이번 변경에 섞지 말고 별도 제안으로 남깁니다.

---

## 3. 책임 경계·파일 비대화 방지 및 스택별 코딩 규칙

### 첫 줄 역할 주석 작성 및 동기화

- 새 Python(`.py`) 파일은 최상단에 `# 역할: ...` (인코딩 주석 `# -*- coding: utf-8 -*-`이 있다면 바로 다음 줄 또는 대체하여 최상단 배치), 새 TypeScript/JavaScript(`.ts`, `.tsx`, `.js`) 파일은 첫 줄에 `// 역할: ...` 형식으로 비전공자도 이해할 수 있는 한국어 한 줄 역할 주석을 작성합니다.
- 기존 파일을 수정해 기능이나 역할이 달라졌다면 역할 주석도 함께 갱신합니다.
- 역할 주석이 한 줄로 안 묶일 만큼 책임이 섞일 조짐이 보이면 주석을 늘리지 말고 파일 분리를 검토합니다.

### 공통 분리 원칙

- 기존 폴더·파일 구조가 있다면 먼저 따르고, 그 파일에서만 쓰이는 작은 보조 코드나 표시 변환은 가까운 곳에 둡니다.
- 여러 곳에서 쓰일 로직, 테스트해야 하는 규칙, UI·API·저장 코드 안에 섞인 검증·권한·데이터 변환·비즈니스 규칙은 분리를 검토합니다.
- 새 파일이 필요하면 책임을 한 문장으로 설명하고 분리 전후 동작이 같음을 검증하며, 분리로 import·경로만 복잡해진다면 다시 합칩니다. 큰 구조 변경은 이유와 범위를 먼저 설명합니다.

### Backend (Python / FastAPI) 경계 규칙

- 라우터(`app/api/routers/*.py`, `app/api/media_app.py`)는 요청 검증·서비스 호출·응답 변환만 담당하는 얇은 계층(Humble Adapter)으로 유지하고 비즈니스 로직을 넣지 않습니다.
- 입출력 계약은 Pydantic v2(`app/api/schemas.py`)를 사용하며, v1 문법(`.dict()`, `class Config`)을 쓰지 않습니다.
- 서비스 내부에서 `self._lock`을 잡은 상태로 디스크 I/O(`shutil.rmtree`, 파일 스캔), 네트워크 요청, `EventBus.emit()`, 교차 락 획득을 수행하지 않습니다.
- 서브프로세스(`ffmpeg`, `yt-dlp`, `streamlink`)는 종료 시 타임아웃 + 강제 종료 폴백 및 스트림 핸들 정리를 보장합니다.
- SQLite 접근은 `app/db.py`의 트랜잭션·WAL 경로를 따릅니다.

### Frontend (React 19 / TypeScript) 경계 규칙

- `strict` TypeScript를 준수하며 새 코드에서 `any`와 `@ts-ignore` 사용을 피하고 `generated-main.ts` / `generated-media.ts` 타입을 우선 활용합니다.
- 대형 화면 컴포넌트(`*Tab.tsx`, `*Overlay.tsx`)에 상태 관리·키보드/제스처 이벤트·API 호출·복잡한 서브뷰를 한 파일에 몰아넣지 않고, 커스텀 훅(`hooks/`)·순수 로직(`*State.ts` / `*Helpers.ts`)·표현 컴포넌트로 역할을 나눕니다.
- 서버 상태 조회는 가능한 TanStack Query 및 기존 `shared/api/client.ts` 패턴을 따릅니다.
- 백엔드 API 스키마를 바꿨다면 `npm run gen:api`로 타입 동기화를 반드시 확인합니다.

---

## 4. 새 라이브러리는 신중하게 추가하기

몇 줄의 명확한 코드로 충분하거나 이미 프로젝트 안에 같은 역할의 도구가 있다면 새 라이브러리를 추가하지 마세요.  
인증·암호화·시간/타임존·복잡한 파싱·인코딩·네트워크 프로토콜처럼 실수 비용이 큰 영역에서만 표준 라이브러리·기존 의존성으로 부족한지 검토한 뒤, 유지보수·보안·번들 크기 영향을 확인하고 제안합니다.

---

## 5. 목표 중심으로 실행하고 검증하기

불필요한 전체 테스트·전체 빌드 남발을 피하고, **변경 범위에 맞는 가장 가볍고 빠른 타겟 검증**을 우선 실행합니다.

- **백엔드 특정 모듈 수정**: `python -m unittest tests.test_<대상>` + `npm run lint:py`
- **프론트엔드 특정 화면·훅 수정**: `npx --prefix frontend vitest run <대상>` + `npm run lint:js`
- **API 스키마·라우터 변경**: `npm run gen:api` + `python -m unittest tests.test_fastapi_openapi` + `npm run lint:js`
- **전체 테스트·빌드**(`python -m unittest discover -s tests`, `npm run test:frontend`, `npm run build:frontend`): 대규모 리팩터링, 공통 인프라 수정, 릴리스 전 통합 검증 시에만 실행합니다.
- **테스트 생략 가능**: 문서, 주석, 단순 문구·스타일 수정은 테스트를 생략하고 이유와 수동 확인 체크리스트를 제시합니다.
- **테스트 더블(Fake/Stub/Mock) 사전 실측**: 기억이나 추측으로 작성하지 말고 실제 클래스·라우터·타입 정의를 먼저 열어 시그니처를 확인한 뒤 일치시킵니다.
- **서브에이전트 병렬 작업 시 충돌 방지**: 소스 탐색·코드 작성만 병렬화하고, `npm run gen:api`, `npm run build:frontend`, 테스트 실행은 메인 세션에서 순차 실행하여 생성 파일(`openapi-*.json`, `generated-*.ts`, `dist/`) 충돌을 막습니다.

검증 시 항상 확인하세요: 변경 후 의도한 문제가 해결됐는지, 기존 기능이 깨지지 않았는지, 실행하지 못한 검증이 있다면 이유와 대체 확인 방법을 밝혔는지.

---

## 6. 사용자에게 설명하는 방식

사용자는 바이브코딩 입문자이며 코드를 읽는 데 익숙하지 않습니다.

- 설명은 한국어로, 어려운 개발 용어는 짧게 풀어서 설명합니다.
- 코드를 바꾸기 전에는 무엇을 바꿀지 요약하고, 변경 후에는 어떤 파일을 왜 바꿨는지 쉽게 설명합니다.
- 실행 명령어는 복사해서 붙여넣을 수 있게 제공합니다.
- 테스트 결과(또는 생략 이유와 대체 확인 방법) 및 사용자가 직접 확인할 수 있는 체크리스트를 제공합니다.
- 큰 구조 변경, 파일 삭제, 새 라이브러리 추가는 꼭 필요할 때만 하고 이유를 설명합니다. 파일 분리 시 “왜 기존 파일에 넣지 않는지”, 새 라이브러리 추가 시 “왜 직접 구현하지 않는지” 설명합니다.
- 작업 완료 후 전체 파일 증감 내역을 표로 정리합니다.
  - 프로덕션 코드와 테스트 코드를 분리하고, 클릭 가능한 파일 링크, 상태(신규/수정/삭제), 라인 수 증감(+/-/순증감), 핵심 변경 요약을 작성합니다.
  - 표 하단에는 총 변경 파일 수와 최종 라인 변화 요약을 함께 제공합니다.

불필요하게 장황하게 설명하지 말고, 사용자가 바로 다음 행동을 할 수 있을 만큼만 구체적으로 설명하세요.
