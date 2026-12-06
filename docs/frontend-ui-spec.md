# 프론트엔드 UI 규격 & 컴포넌트 가이드

> 앞으로 전체 디자인 전면 개편(Theme/Layout/Visual Overhaul)을 진행할 때 **비즈니스 로직·API 호출 코드는 건드리지 않고**, 아래 공통 규격 파일만 수정하거나 화면별 프리젠테이션 컴포넌트만 교체하면 되도록 정리한 기준 문서입니다.

---

## 1. 디자인 토큰 (`frontend/src/shared/styles/tokens.css`)

다크/라이트 테마(`html[data-theme="dark"]` / `html[data-theme="light"]`)와 Tailwind v4 `@theme` 매핑이 모두 한 파일에 정의되어 있습니다.

| 분류 | 주요 CSS 변수 | 설명 |
| --- | --- | --- |
| 배경·표면 | `--bg-canvas`, `--bg-surface`, `--bg-surface-hover`, `--bg-inset`, `--bg-elevated` | 캔버스, 카드, 호버, 입력창 배경, 팝오버 배경 |
| 테두리 | `--border`, `--border-strong` | 기본 구분선 및 강조 테두리 |
| 텍스트 | `--text-primary`, `--text-secondary`, `--text-tertiary` | 본문, 보조 설명, 메타/비활성 |
| 포인트·상태 | `--accent`, `--accent-hover`, `--accent-tint`, `--accent-text`, `--accent-on`, `--status-red*`, `--status-green*`, `--status-amber*` | 주요 액션과 성공/경고/오류 배지·진행바 |
| 타이포·라운딩 | `--font-sans`, `--font-mono`, `--text-heading` (`15px`), `--text-body` (`13.5px`), `--text-sm` (`12px`), `--radius-sm` (`6px`), `--radius-md` (`8px`), `--radius-lg` (`11px`) | 서체·모서리 둥글기 규격 |
| 레이어·컨트롤 | `--z-topbar` (`30`), `--z-overlay` (`100`), `--z-modal` (`150`), `--z-toast` (`200`), `--control-h-xs` (`26px`), `--control-h-sm` (`32px`), `--control-h-md` (`36px`), `--icon-stroke` (`1.85`) | z-index 계층, 컨트롤 높이, 아이콘 선 굵기 |

---

## 2. 공용 UI 프리미티브 (`frontend/src/shared/components/ui/`)

모든 화면은 아래 배럴(`@/shared/components/ui`)에서 UI 컴포넌트를 가져다 씁니다.

| 파일 | Export | 역할 |
| --- | --- | --- |
| `Button.tsx` | `Button`, `IconButton` | 표준 버튼(`variant`: `primary`, `secondary`, `danger`, `ghost`, `success`, `size`: `md`, `sm`, `xs`) 및 `aria-label` 필수 아이콘 전용 버튼 |
| `Field.tsx` | `Input`, `Textarea`, `Select`, `FieldLabel` | 입력창·텍스트영역·셀렉트 박스(`uiSize`: `sm`, `md`) 및 폼 라벨 래퍼 |
| `Surface.tsx` | `Panel`, `SectionHeader`, `EmptyState`, `ProgressBar` | 카드 패널, 섹션 제목/개수/우측 액션 바, 빈 상태 안내(`dashed` 지원), 진행률 바(`tone`: `accent`, `green`, `amber`, `red`) |
| `Primitives.tsx` | `Badge`, `Switch` | 상태 알약 배지(`muted`, `accent`, `red`, `green`, `amber`) 및 Radix Switch 토글 |
| `Modal.tsx` | `Modal`, `ConfirmDialog`, `PromptDialog` | Radix Dialog 기반 모달, 확인창, 입력 프롬프트 |
| `ToastProvider.tsx` | `ToastProvider`, `useToast` | 화면 하단 알림 토스트 및 되돌리기 액션 지원 |
| `Icons.tsx` | `AppIcon`, `AppIcons`, `ICON_SIZE_CLASS`, `ICON_STROKE_WIDTH`, `RecorderBrandIcon`, `MediaBrandIcon` | 앱 전역 아이콘 단일 레지스트리 |

---

## 3. 중앙 아이콘 규격 (`Icons.tsx`)

- **직접 import 금지 규칙**: `frontend/src` 아래 어떤 화면/컴포넌트에서도 `lucide-react`를 직접 import하지 않고, 반드시 `@/shared/components/ui`의 `AppIcon` + `AppIcons.<key>`만 사용합니다.
- **크기 규격 (`IconSize`)**:
  - `xs`: `w-3 h-3` (`12px`) — 소형 버튼/배지 내부 아이콘
  - `sm`: `w-3.5 h-3.5` (`14px`) — 일반 버튼/검색창 아이콘
  - `md`: `w-4 h-4` (`16px`) — 기본 버튼/모달 닫기/툴바 아이콘
  - `lg`: `w-5 h-5` (`20px`) — 플레이어 주요 조작 아이콘
- **선 굵기 (`ICON_STROKE_WIDTH`)**: `1.85` 통일.

---

## 4. 공용 상수 (`frontend/src/shared/constants/`)

| 파일 | Export | 용도 |
| --- | --- | --- |
| `palette.ts` | `DEFAULT_ACCENT_COLOR`, `PROFILE_COLORS`, `FOLDER_COLORS`, `AVATAR_COLORS` | 스트리머 프로필·볼 영상 폴더·아바타 기본 색상 팔레트 |
| `jobStatus.ts` | `ACTIVE_JOB_STATUSES`, `JOB_STATUS_BADGE`, `VOD_CARD_STATUS_BADGE`, `BadgeTone` | VOD·Patreon 다운로드 작업 및 분석 카드 상태 라벨/배지 톤 |

---

## 5. 피처 폴더 표준 구조

각 탭과 대형 오버레이는 화면 조립과 비즈니스 로직이 한 파일에 엉키지 않도록 아래 구조를 따릅니다.

```text
features/<feature>/
  <Feature>Tab.tsx (또는 <Feature>Overlay.tsx)   # 화면 상태 조립·API 호출 오케스트레이터
  components/                                  # 순수 UI 하위 컴포넌트 (카드, 사이드바, 목록 등)
  hooks/                                       # 키보드, 제스처, CRUD 액션 커스텀 훅
  *State.ts / *Utils.ts / *Styles.ts           # 순수 계산·상수·유틸리티
```

- **웹앱 (`webapp/features/`)**: `live/`, `vod/`, `patreon/`, `library/`, `settings/`
- **공용 볼 영상 (`shared/components/watchlist/`)**: `WatchlistView.tsx`, `WatchlistQuickAdd.tsx`, `WatchlistFilters.tsx`, `WatchlistChips.tsx`, `WatchlistCard.tsx`, `WatchlistModals.tsx`, `hooks/useWatchlistActions.ts`, `watchlistHelpers.ts`
- **미디어 아카이브 (`media/features/`)**: `archive/` (`ArchiveView.tsx`), `player/` (`PlayerOverlay.tsx`, `components/`, `hooks/`, `playerUtils.ts`)

---

## 6. 디자인 개편 시 체크리스트

1. 색상/폰트/라운딩/간격 변경은 `tokens.css`와 `ui/` 프리미티브(`Button.tsx`, `Field.tsx`, `Surface.tsx`, `Primitives.tsx`, `Modal.tsx`)부터 수정합니다.
2. 아이콘 교체나 스타일 변경은 `Icons.tsx` 한 곳에서 일괄 반영합니다.
3. 테스트에서 참조하는 접근성 라벨(`aria-label`, `role="region"`, 주요 버튼/다이얼로그 텍스트)을 유지한 채 `npm run test:frontend`와 `npm run lint:js`로 회귀 여부를 검증합니다.
