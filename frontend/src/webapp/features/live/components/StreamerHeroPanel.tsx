// 역할: 선택된 스트리머 상세·실시간 녹화 지표·녹화 제어 히어로 패널 컴포넌트

import * as Popover from "@radix-ui/react-popover";
import { AppIcon, AppIcons, Button, EmptyState, IconButton } from "@/shared/components/ui";
import { cn } from "@/shared/utils/cn";
import { formatBytes, formatRecentBroadcastLabel } from "@/shared/utils/format";
import type { DashboardTab, RecordingSession, StreamerProfile } from "@/webapp/types";
import {
  getSessionCurrentBytes,
  getSessionElapsedHms,
  getSessionPartElapsedHms,
  getSessionPartNumber,
  getSessionSavedPartsCount,
  getSessionTotalBytes,
  getStreamerGame,
  getStreamerViewers,
  type StreamerStatusKind,
} from "../liveState";
import { getAvatarDotClass, getHeroBorderClass, pad2 } from "../liveStyles";

export function StreamerHeroPanel({
  selected,
  selectedRec,
  selectedStatus,
  config,
  moreOpen,
  onMoreOpenChange,
  onOpenAddModal,
  onEditStreamer,
  onDeleteStreamer,
  onToggleRec,
  onSplit,
  onOpenFolder,
  onJumpSettings,
}: {
  selected: StreamerProfile | null;
  selectedRec: RecordingSession | null;
  selectedStatus: StreamerStatusKind;
  config: Record<string, any>;
  moreOpen: boolean;
  onMoreOpenChange: (open: boolean) => void;
  onOpenAddModal: () => void;
  onEditStreamer: (s: StreamerProfile) => void;
  onDeleteStreamer: (s: StreamerProfile) => void;
  onToggleRec: (sid: string) => void;
  onSplit: (sid: string) => void;
  onOpenFolder: (sid: string) => void;
  onJumpSettings: (tab: DashboardTab) => void;
}) {
  if (!selected) {
    return (
      <EmptyState
        title="스트리머를 추가해 주세요"
        action={
          <Button variant="primary" size="sm" onClick={onOpenAddModal}>
            <AppIcon icon={AppIcons.add} size="sm" />
            첫 스트리머 등록
          </Button>
        }
      />
    );
  }

  const selectedViewers = getStreamerViewers(selected);
  const selectedGame = getStreamerGame(selected);
  const selectedPartNum = getSessionPartNumber(selectedRec);
  const selectedSavedParts = getSessionSavedPartsCount(selectedRec);
  const selectedCurrentBytes = getSessionCurrentBytes(selectedRec);
  const selectedTotalBytes = getSessionTotalBytes(selectedRec);
  const selectedElapsed = getSessionElapsedHms(selectedRec);
  const selectedPartElapsed = getSessionPartElapsedHms(selectedRec);
  const selectedRecentLbl =
    formatRecentBroadcastLabel(selected.last_broadcast_at) || selected.last_broadcast_label || "";

  return (
    <section
      className={cn(
        "rounded-[var(--radius-lg)] border bg-[var(--bg-surface)] overflow-hidden",
        getHeroBorderClass(selectedStatus),
      )}
    >
      {/* Integrated Top State Banner */}
      <div
        className={cn(
          "px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 border-b text-[12.5px]",
          selectedStatus === "recording" &&
            "bg-[var(--status-red-tint)] border-[var(--danger-border)]",
          (selectedStatus === "waiting" || selectedStatus === "waiting_connecting") &&
            "bg-[var(--status-amber-tint)] border-[var(--amber-border)]",
          selectedStatus === "live_unrecorded" &&
            "bg-[var(--status-green-tint)] border-[var(--green-border)]",
          (selectedStatus === "offline" || selectedStatus === "checking") &&
            "bg-[var(--bg-inset)] border-[var(--border)]",
        )}
      >
        {selectedStatus === "recording" && (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <span className="w-2.5 h-2.5 rounded-full bg-[var(--status-red)] rec-dot-pulse shrink-0" />
              <span className="font-bold text-[var(--status-red-text)]">녹화 중</span>
              <span className="mono text-[11.5px] font-semibold px-2 py-0.5 rounded-full bg-[var(--bg-surface)]/80 text-[var(--status-red-text)] border border-[var(--danger-border)]">
                Part #{pad2(selectedPartNum)}
              </span>
              <span className="text-[12px] font-semibold text-[var(--text-secondary)] tabular">
                {selectedViewers !== null && selectedViewers > 0
                  ? `LIVE · ${selectedViewers.toLocaleString()}명`
                  : "LIVE 수신 중"}
              </span>
            </div>
            <span className="text-[11.5px] text-[var(--text-secondary)] tabular">
              {selectedRec?.quality || config.quality || "best"} 화질 · 자동 분할{" "}
              {selectedRec?.segment_duration || config.segment_duration || "01:00:00"}
            </span>
          </>
        )}

        {selectedStatus === "waiting_connecting" && (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <AppIcon icon={AppIcons.radio} size="sm" className="text-[var(--status-amber-text)]" />
              <span className="font-bold text-[var(--status-amber-text)]">
                LIVE · 스트림 연결 중
              </span>
              {selectedViewers !== null && selectedViewers > 0 && (
                <span className="text-[12px] font-semibold text-[var(--text-secondary)] tabular">
                  {selectedViewers.toLocaleString()}명
                </span>
              )}
            </div>
            <span className="text-[11.5px] text-[var(--text-secondary)]">
              스트림 수신 준비 중 · 곧 녹화가 시작됩니다
            </span>
          </>
        )}

        {selectedStatus === "waiting" && (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <AppIcon icon={AppIcons.clock} size="sm" className="text-[var(--status-amber-text)]" />
              <span className="font-bold text-[var(--status-amber-text)]">
                {selectedSavedParts > 0 ? "다음 파트 연결 확인 중" : "방송 대기 중"}
              </span>
              {selectedSavedParts === 0 && selectedRecentLbl && (
                <span className="text-[12px] font-medium text-[var(--text-secondary)] tabular">
                  최근 방송 {selectedRecentLbl}
                </span>
              )}
            </div>
            <span className="text-[11.5px] text-[var(--text-secondary)]">
              방송 시작 시 자동 녹화 · 5초 간격 감시
            </span>
          </>
        )}

        {selectedStatus === "live_unrecorded" && (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <span className="w-2.5 h-2.5 rounded-full bg-[var(--status-green)] shrink-0" />
              <span className="font-bold text-[var(--status-green-text)]">
                방송 켜짐 (LIVE)
              </span>
              {selectedViewers !== null && selectedViewers > 0 && (
                <span className="text-[12px] font-semibold text-[var(--text-secondary)] tabular">
                  {selectedViewers.toLocaleString()}명
                </span>
              )}
              <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-[var(--bg-surface)]/80 text-[var(--status-green-text)] border border-[var(--green-border)]">
                미녹화
              </span>
            </div>
            <span className="text-[11.5px] text-[var(--text-secondary)]">
              지금 바로 녹화를 시작할 수 있습니다
            </span>
          </>
        )}

        {(selectedStatus === "offline" || selectedStatus === "checking") && (
          <>
            <div className="flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-[var(--text-tertiary)] shrink-0" />
              <span className="font-semibold text-[var(--text-secondary)]">
                {selectedStatus === "offline" ? "오프라인" : "방송 상태 확인 중"}
              </span>
            </div>
            <span className="text-[11.5px] text-[var(--text-tertiary)]">
              {selectedRecentLbl
                ? `최근 방송 ${selectedRecentLbl}`
                : "녹화 대기를 켜두면 방송 시작 시 자동 녹화됩니다"}
            </span>
          </>
        )}
      </div>

      {/* Hero Main Body */}
      <div className="p-4 flex flex-col gap-3.5">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <div className="relative shrink-0">
              <img
                src={`/api/avatar/${encodeURIComponent(selected.id)}`}
                alt=""
                className={cn(
                  "w-12 h-12 rounded-full object-cover bg-[var(--bg-inset)]",
                  selectedStatus === "recording" && "ring-2 ring-[var(--status-red)]",
                  (selectedStatus === "waiting" || selectedStatus === "waiting_connecting") &&
                    "ring-2 ring-[var(--status-amber)]",
                  selectedStatus === "live_unrecorded" && "ring-2 ring-[var(--status-green)]",
                  (selectedStatus === "offline" || selectedStatus === "checking") && "border-2",
                )}
                style={
                  selectedStatus === "offline" || selectedStatus === "checking"
                    ? { borderColor: selected.color || "var(--border-strong)" }
                    : undefined
                }
              />
              {getAvatarDotClass(selectedStatus) && (
                <span
                  className={cn(
                    "absolute -right-0.5 -bottom-0.5 w-3.5 h-3.5 rounded-full ring-2 ring-[var(--bg-surface)]",
                    getAvatarDotClass(selectedStatus),
                  )}
                />
              )}
            </div>

            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-[16px] font-bold tracking-tight m-0 truncate">
                  {selected.name || selected.id}
                </h2>
                <a
                  href={`https://www.twitch.tv/${encodeURIComponent(selected.id)}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={`twitch.tv/${selected.id} 열기`}
                  className="mono text-[12px] text-[var(--text-tertiary)] hover:text-[var(--accent-text)] inline-flex items-center gap-1 transition-colors"
                >
                  <span>@{selected.id}</span>
                  <AppIcon icon={AppIcons.externalLink} size="xs" />
                </a>
              </div>

              <p className="text-[12.5px] text-[var(--text-secondary)] truncate mt-1 m-0">
                {(selected.is_live === true || selectedStatus === "recording") &&
                (selectedGame || selected.stream_title) ? (
                  <>
                    {selectedGame && (
                      <span className="font-semibold text-[var(--text-primary)] mr-1.5">
                        [{selectedGame}]
                      </span>
                    )}
                    <span>{selected.stream_title || "라이브 방송 진행 중"}</span>
                  </>
                ) : selectedStatus === "waiting_connecting" ? (
                  "방송이 켜져 있어 스트림 수신을 연결하고 있습니다."
                ) : selectedStatus === "waiting" ? (
                  selectedSavedParts > 0
                    ? "현재 방송의 다음 세그먼트로 전환하고 있습니다."
                    : selectedRecentLbl
                      ? `최근 방송 ${selectedRecentLbl} · 방송이 켜지면 Part #01부터 새로 자동 녹화를 시작합니다.`
                      : "방송이 켜지면 Part #01부터 새로 자동 녹화를 시작합니다."
                ) : selectedStatus === "live_unrecorded" ? (
                  "방송이 진행 중입니다. 녹화 시작을 눌러 즉시 녹화할 수 있습니다."
                ) : selectedRecentLbl ? (
                  `최근 방송 ${selectedRecentLbl} · 방송 시작 시 자동 감지되어 녹화할 수 있습니다.`
                ) : (
                  "방송 시작 시 자동 감지되어 녹화를 시작할 수 있습니다."
                )}
              </p>
            </div>
          </div>

          {/* Hero Actions */}
          <div className="flex flex-wrap items-center gap-1.5 shrink-0">
            {selectedStatus === "recording" && (
              <Button variant="danger" size="sm" onClick={() => onToggleRec(selected.id)}>
                <AppIcon icon={AppIcons.stopSquare} size="xs" className="fill-current" />
                녹화 종료
              </Button>
            )}

            {(selectedStatus === "waiting" || selectedStatus === "waiting_connecting") && (
              <button
                type="button"
                onClick={() => onToggleRec(selected.id)}
                className="h-10 sm:h-[32px] px-3.5 sm:px-3 text-[13.5px] sm:text-[12.5px] font-semibold rounded-[var(--radius-sm)] inline-flex items-center justify-center gap-1.5 border border-[var(--amber-border)] bg-[var(--status-amber-tint)] text-[var(--status-amber-text)] hover:bg-[var(--status-amber)] hover:text-white transition-colors duration-150 cursor-pointer whitespace-nowrap select-none"
              >
                <AppIcon icon={AppIcons.close} size="sm" />
                대기 취소
              </button>
            )}

            {selectedStatus === "live_unrecorded" && (
              <Button variant="success" size="sm" onClick={() => onToggleRec(selected.id)}>
                <AppIcon icon={AppIcons.recordDot} size="xs" className="fill-current" />
                녹화 시작
              </Button>
            )}

            {(selectedStatus === "offline" || selectedStatus === "checking") && (
              <Button variant="secondary" size="sm" onClick={() => onToggleRec(selected.id)}>
                <AppIcon icon={AppIcons.clock} size="sm" />
                방송 대기 시작
              </Button>
            )}

            <Button
              variant="secondary"
              size="sm"
              disabled={!selectedRec?.can_split}
              onClick={() => onSplit(selected.id)}
              title="현재 세그먼트를 즉시 분할하고 새 파트를 시작합니다"
            >
              <AppIcon icon={AppIcons.split} size="sm" />
              분할
            </Button>
            <Button variant="secondary" size="sm" onClick={() => onOpenFolder(selected.id)}>
              <AppIcon icon={AppIcons.folderOpen} size="sm" />
              폴더
            </Button>

            <Popover.Root open={moreOpen} onOpenChange={onMoreOpenChange}>
              <Popover.Trigger asChild>
                <IconButton variant="secondary" aria-label="스트리머 관리 메뉴">
                  <AppIcon icon={AppIcons.more} size="sm" />
                </IconButton>
              </Popover.Trigger>
              <Popover.Portal>
                <Popover.Content
                  align="end"
                  sideOffset={6}
                  className="z-[120] w-[150px] p-1 rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-elevated)] shadow-[var(--shadow-popover)] flex flex-col gap-0.5"
                >
                  <button
                    type="button"
                    onClick={() => {
                      onMoreOpenChange(false);
                      onEditStreamer(selected);
                    }}
                    className="w-full text-left px-2.5 py-1.5 rounded-[var(--radius-sm)] text-[12.5px] hover:bg-[var(--bg-surface-hover)] cursor-pointer"
                  >
                    정보 수정
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      onMoreOpenChange(false);
                      onDeleteStreamer(selected);
                    }}
                    className="w-full text-left px-2.5 py-1.5 rounded-[var(--radius-sm)] text-[12.5px] text-[var(--status-red-text)] hover:bg-[var(--status-red-tint)] cursor-pointer"
                  >
                    스트리머 삭제
                  </button>
                </Popover.Content>
              </Popover.Portal>
            </Popover.Root>
          </div>
        </div>

        {/* State-Appropriate Telemetry Section */}
        {selectedStatus === "recording" && selectedRec && (
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 pt-2 border-t border-[var(--border)]">
            <div className="px-3 py-2 rounded-[var(--radius-md)] bg-[var(--bg-inset)] border border-[var(--border)]">
              <div className="text-[11.5px] text-[var(--text-tertiary)]">녹화 경과 시간</div>
              <div className="mono text-[18px] font-bold tabular mt-0.5">{selectedElapsed}</div>
              <div className="text-[11.5px] font-medium text-[var(--status-red-text)] mt-0.5 tabular">
                {selectedPartElapsed
                  ? `Part #${pad2(selectedPartNum)} · 현재 파트 ${selectedPartElapsed}`
                  : `Part #${pad2(selectedPartNum)} 녹화 중`}
              </div>
            </div>

            <div className="px-3 py-2 rounded-[var(--radius-md)] bg-[var(--bg-inset)] border border-[var(--border)]">
              <div className="text-[11.5px] text-[var(--text-tertiary)]">현재 세그먼트 크기</div>
              <div className="mono text-[18px] font-bold tabular mt-0.5">
                {formatBytes(selectedCurrentBytes)}
              </div>
              <div
                className="text-[11.5px] text-[var(--text-secondary)] truncate mt-0.5"
                title={selectedRec.current_file_name || undefined}
              >
                {selectedRec.current_file_name || "수신 중"}
              </div>
            </div>

            <div className="px-3 py-2 rounded-[var(--radius-md)] bg-[var(--bg-inset)] border border-[var(--border)]">
              <div className="text-[11.5px] text-[var(--text-tertiary)]">세션 누적 용량</div>
              <div className="mono text-[18px] font-bold tabular mt-0.5">
                {formatBytes(selectedTotalBytes)}
              </div>
              <div className="text-[11.5px] text-[var(--text-secondary)] truncate mt-0.5">
                {selectedSavedParts > 0 ? `완료 ${selectedSavedParts}파트 포함` : "첫 파트 저장 중"}
              </div>
            </div>
          </div>
        )}

        {(selectedStatus === "waiting" || selectedStatus === "waiting_connecting") && selectedRec && (
          <div className="px-3.5 py-3 rounded-[var(--radius-md)] border border-[var(--amber-border)] bg-[var(--status-amber-tint)]/55 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <div className="text-[12.5px] text-[var(--text-primary)]">
              {selectedStatus === "waiting_connecting"
                ? "방송이 켜진 것이 감지되었습니다. 스트림을 열어 첫 데이터를 수신하는 중입니다."
                : selectedSavedParts > 0
                  ? `현재 방송의 다음 파트(Part #${pad2(selectedPartNum)}) 연결을 확인 중입니다. 방송이 종료된 경우 자동으로 Part #01 대기로 전환됩니다.`
                  : "5초 간격으로 방송 시작을 감시하고 있습니다. 새 방송이 켜지면 Part #01부터 자동으로 녹화를 시작합니다."}
            </div>
            <div className="mono text-[12px] font-semibold text-[var(--status-amber-text)] shrink-0 tabular">
              {selectedSavedParts > 0
                ? `완료 ${selectedSavedParts}파트 · 누적 ${formatBytes(selectedTotalBytes)}`
                : "Part #01 대기"}
            </div>
          </div>
        )}

        {/* Config Summary Strip */}
        <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-[var(--radius-sm)] bg-[var(--bg-inset)] border border-[var(--border)] text-[12px] text-[var(--text-secondary)]">
          <span>
            화질 {config.quality || "best"} · 분할 {config.segment_duration || "01:00:00"} ·
            프록시 {config.use_adblock_proxy ? "ON" : "OFF"} · 자동MP4{" "}
            {config.auto_convert_mp4 ? "ON" : "OFF"}
          </span>
          <button
            type="button"
            onClick={() => onJumpSettings("settings")}
            className="text-[var(--accent-text)] font-semibold hover:underline cursor-pointer"
          >
            설정 변경 →
          </button>
        </div>
      </div>
    </section>
  );
}
