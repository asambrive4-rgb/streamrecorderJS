import { useEffect, useMemo, useRef, useState } from "react";
import * as Popover from "@radix-ui/react-popover";
import {
  ChevronDown,
  ChevronRight,
  Circle,
  Clock,
  ExternalLink,
  FolderOpen,
  MoreVertical,
  Plus,
  Radio,
  RefreshCw,
  Scissors,
  Square,
  Trash2,
  X,
} from "lucide-react";
import { apiRequest } from "@/shared/api/client";
import { Button } from "@/shared/components/ui/Button";
import { ConfirmDialog, type ConfirmDialogState } from "@/shared/components/ui/Modal";
import { useToast } from "@/shared/components/ui/ToastProvider";
import { cn } from "@/shared/utils/cn";
import { formatBytes, formatRecentBroadcastLabel } from "@/shared/utils/format";
import type { DashboardTab, RecordingSession, StreamerProfile, UnifiedState } from "@/webapp/types";
import {
  getSessionCurrentBytes,
  getSessionElapsedHms,
  getSessionPartElapsedHms,
  getSessionPartNumber,
  getSessionSavedPartsCount,
  getSessionTotalBytes,
  getStreamerGame,
  getStreamerViewers,
  isSessionActivelyRecording,
  resolveStreamerStatus,
  sortStreamersByStatus,
  summarizeLiveCounts,
  type StreamerStatusKind,
} from "./liveState";
import { StreamerModal } from "./StreamerModal";

function pad2(n: number): string {
  return String(Math.max(0, n)).padStart(2, "0");
}

function getHeroBorderClass(status: StreamerStatusKind): string {
  switch (status) {
    case "recording":
      return "border-[var(--danger-border-strong)]";
    case "waiting_connecting":
    case "waiting":
      return "border-[var(--amber-border)]";
    case "live_unrecorded":
      return "border-[var(--green-border)]";
    default:
      return "border-[var(--border)]";
  }
}

function getRowSurfaceClass(status: StreamerStatusKind, isSelected: boolean): string {
  if (isSelected) {
    return "bg-[var(--bg-elevated)] ring-1 ring-inset ring-[var(--border-strong)]";
  }
  switch (status) {
    case "recording":
      return "bg-[var(--status-red-tint)]/45 hover:bg-[var(--status-red-tint)]/65";
    case "waiting_connecting":
    case "waiting":
      return "bg-[var(--status-amber-tint)]/35 hover:bg-[var(--status-amber-tint)]/55";
    case "live_unrecorded":
      return "bg-[var(--status-green-tint)]/35 hover:bg-[var(--status-green-tint)]/55";
    default:
      return "hover:bg-[var(--bg-surface-hover)]";
  }
}

function getRowRailClass(status: StreamerStatusKind, isSelected: boolean): string | null {
  switch (status) {
    case "recording":
      return "bg-[var(--status-red)]";
    case "waiting_connecting":
    case "waiting":
      return "bg-[var(--status-amber)]";
    case "live_unrecorded":
      return "bg-[var(--status-green)]";
    default:
      return isSelected ? "bg-[var(--accent)]" : null;
  }
}

function getSidebarBadge(status: StreamerStatusKind): { label: string; className: string } | null {
  switch (status) {
    case "recording":
      return {
        label: "REC",
        className: "bg-[var(--status-red)] text-white",
      };
    case "waiting_connecting":
      return {
        label: "연결",
        className:
          "bg-[var(--status-amber-tint)] text-[var(--status-amber-text)] border border-[var(--amber-border)]",
      };
    case "waiting":
      return {
        label: "대기",
        className:
          "bg-[var(--status-amber-tint)] text-[var(--status-amber-text)] border border-[var(--amber-border)]",
      };
    case "live_unrecorded":
      return {
        label: "LIVE",
        className:
          "bg-[var(--status-green-tint)] text-[var(--status-green-text)] border border-[var(--green-border)]",
      };
    default:
      return null;
  }
}

function getAvatarRingClass(status: StreamerStatusKind): string {
  switch (status) {
    case "recording":
      return "ring-2 ring-[var(--status-red)]";
    case "waiting_connecting":
    case "waiting":
      return "ring-2 ring-[var(--status-amber)]";
    case "live_unrecorded":
      return "ring-2 ring-[var(--status-green)]";
    case "offline":
      return "border border-[var(--border)] opacity-75";
    default:
      return "border border-[var(--border)]";
  }
}

function getAvatarDotClass(status: StreamerStatusKind): string | null {
  switch (status) {
    case "recording":
      return "bg-[var(--status-red)] rec-dot-pulse";
    case "waiting_connecting":
    case "waiting":
      return "bg-[var(--status-amber)]";
    case "live_unrecorded":
      return "bg-[var(--status-green)]";
    default:
      return null;
  }
}

export function LiveTab({
  state,
  onOptimisticSelect,
  onJumpSettings,
  onRefreshState,
  onModalOpenChange,
}: {
  state: UnifiedState;
  onOptimisticSelect: (sid: string) => void;
  onJumpSettings: (tab: DashboardTab) => void;
  onRefreshState: () => void;
  onModalOpenChange?: (open: boolean) => void;
}) {
  const { showToast } = useToast();
  const [modalOpen, setModalOpen] = useState(false);
  const [editingStreamer, setEditingStreamer] = useState<StreamerProfile | null>(null);
  const [moreOpen, setMoreOpen] = useState(false);
  const [logsExpanded, setLogsExpanded] = useState(false);
  const [refreshingLive, setRefreshingLive] = useState(false);
  const [confirmState, setConfirmState] = useState<ConfirmDialogState | null>(null);
  const logViewerRef = useRef<HTMLDivElement>(null);
  const nearBottomRef = useRef(true);

  useEffect(() => {
    onModalOpenChange?.(modalOpen);
  }, [modalOpen, onModalOpenChange]);

  const recMap = useMemo(() => {
    const m = new Map<string, RecordingSession>();
    for (const r of state.recordings) m.set(r.streamer_id, r);
    return m;
  }, [state.recordings]);

  const sortedStreamers = useMemo(
    () => sortStreamersByStatus(state.streamers, recMap),
    [state.streamers, recMap],
  );

  const counts = useMemo(
    () => summarizeLiveCounts(state.streamers, recMap),
    [state.streamers, recMap],
  );

  const selected = useMemo(
    () =>
      state.streamers.find((s) => s.id === state.selected_streamer_id) ||
      state.streamers[0] ||
      null,
    [state.streamers, state.selected_streamer_id],
  );

  const selectedRec = selected ? recMap.get(selected.id) ?? null : null;
  const selectedStatus: StreamerStatusKind = selected
    ? resolveStreamerStatus(selected, selectedRec)
    : "checking";

  useEffect(() => {
    const el = logViewerRef.current;
    if (!logsExpanded || !el) return;
    if (nearBottomRef.current) {
      el.scrollTop = el.scrollHeight;
    }
  }, [state.logs, logsExpanded]);

  const handleSelectStreamer = async (sid: string) => {
    onOptimisticSelect(sid);
    try {
      await apiRequest("/api/streamers/select", { method: "POST", body: { id: sid } });
    } catch (err: any) {
      showToast(err?.message || "스트리머 선택 실패", "err");
    }
  };

  const handleRefreshLive = async () => {
    setRefreshingLive(true);
    try {
      await apiRequest("/api/streamers/refresh-live", { method: "POST" });
      showToast("라이브 상태를 새로고침합니다.", "ok");
    } catch (err: any) {
      showToast(err?.message || "새로고침 실패", "err");
    } finally {
      window.setTimeout(() => setRefreshingLive(false), 600);
    }
  };

  const handleToggleRec = async (sid: string) => {
    const active = recMap.get(sid);
    const targetStreamer = state.streamers.find((s) => s.id === sid);
    try {
      if (active) {
        const activelyRecording = isSessionActivelyRecording(active);
        await apiRequest("/api/recording/stop", { method: "POST", body: { streamer_id: sid } });
        showToast(
          activelyRecording
            ? `@${sid} 녹화를 안전 종료합니다.`
            : `@${sid} 방송 대기를 취소합니다.`,
          "ok",
        );
      } else {
        await apiRequest("/api/recording/start", { method: "POST", body: { streamer_id: sid } });
        showToast(
          targetStreamer?.is_live === true
            ? `@${sid} 라이브 녹화를 시작합니다.`
            : `@${sid} 방송 시작 자동 대기를 시작합니다.`,
          "ok",
        );
      }
      onRefreshState();
    } catch (err: any) {
      showToast(err?.message || "녹화 제어 실패", "err");
    }
  };

  const handleSplit = async (sid: string) => {
    try {
      const res = await apiRequest<{ message?: string }>("/api/recording/split", {
        method: "POST",
        body: { streamer_id: sid },
      });
      showToast(res.message || "세그먼트를 분할했습니다.", "ok");
    } catch (err: any) {
      showToast(err?.message || "분할 실패", "err");
    }
  };

  const handleOpenFolder = async (sid: string) => {
    try {
      await apiRequest("/api/files/open-folder", { method: "POST", body: { streamer_id: sid } });
    } catch (err: any) {
      showToast(err?.message || "폴더 열기 실패", "err");
    }
  };

  const handleClearLogs = async () => {
    try {
      await apiRequest("/api/logs/clear", { method: "POST" });
      onRefreshState();
    } catch (err: any) {
      showToast(err?.message || "로그 지우기 실패", "err");
    }
  };

  const cfg = state.config || {};
  const visibleLogs = state.logs.slice(-300);
  const latestLog = visibleLogs.length > 0 ? visibleLogs[visibleLogs.length - 1] : null;

  const selectedViewers = selected ? getStreamerViewers(selected) : null;
  const selectedGame = selected ? getStreamerGame(selected) : "";
  const selectedPartNum = getSessionPartNumber(selectedRec);
  const selectedSavedParts = getSessionSavedPartsCount(selectedRec);
  const selectedCurrentBytes = getSessionCurrentBytes(selectedRec);
  const selectedTotalBytes = getSessionTotalBytes(selectedRec);
  const selectedElapsed = getSessionElapsedHms(selectedRec);
  const selectedPartElapsed = getSessionPartElapsedHms(selectedRec);
  const selectedRecentLbl = selected
    ? formatRecentBroadcastLabel(selected.last_broadcast_at) || selected.last_broadcast_label || ""
    : "";

  const showFooterStrip =
    state.recordings.length >= 2 ||
    (state.recordings.length === 1 && state.recordings[0].streamer_id !== selected?.id);

  const footerRecordingCount = state.recordings.filter((r) => isSessionActivelyRecording(r)).length;
  const footerWaitingCount = state.recordings.length - footerRecordingCount;

  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-1 md:grid-cols-[276px_1fr] gap-3 items-start">
        {/* Left Streamer Pane */}
        <aside className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] overflow-hidden">
          <div className="px-3 py-2.5 border-b border-[var(--border)] flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 min-w-0">
              <span className="font-bold text-[13.5px]">스트리머</span>
              <span className="text-[11.5px] font-semibold text-[var(--text-tertiary)] tabular">
                {state.streamers.length}
              </span>
            </div>
            <div className="flex items-center gap-1">
              <button
                type="button"
                title="라이브 상태 새로고침"
                aria-label="라이브 상태 새로고침"
                onClick={() => void handleRefreshLive()}
                className="h-7 w-7 inline-flex items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)] cursor-pointer transition-colors"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${refreshingLive ? "animate-spin" : ""}`} />
              </button>
              <Button
                size="xs"
                variant="secondary"
                onClick={() => {
                  setEditingStreamer(null);
                  setModalOpen(true);
                }}
              >
                <Plus className="w-3 h-3" />
                추가
              </Button>
            </div>
          </div>

          {/* Compact Status Summary Bar */}
          <div className="border-b border-[var(--border)] bg-[var(--bg-inset)] px-3 py-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px] tabular">
            {counts.recordingCount === 0 &&
            counts.waitingCount === 0 &&
            counts.liveUnrecordedCount === 0 ? (
              <span className="text-[var(--text-tertiary)]">현재 방송·녹화 중인 채널 없음</span>
            ) : (
              <>
                {counts.recordingCount > 0 && (
                  <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--status-red-text)]">
                    <span className="w-2 h-2 rounded-full bg-[var(--status-red)] rec-dot-pulse" />
                    녹화 {counts.recordingCount}
                  </span>
                )}
                {counts.waitingCount > 0 && (
                  <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--status-amber-text)]">
                    <span className="w-2 h-2 rounded-full bg-[var(--status-amber)]" />
                    대기 {counts.waitingCount}
                  </span>
                )}
                {counts.liveUnrecordedCount > 0 && (
                  <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--status-green-text)]">
                    <span className="w-2 h-2 rounded-full bg-[var(--status-green)]" />
                    방송 중 {counts.liveUnrecordedCount}
                  </span>
                )}
              </>
            )}
          </div>

          <div className="p-1.5 flex flex-col gap-1 max-h-[540px] overflow-y-auto">
            {sortedStreamers.length === 0 ? (
              <div className="py-8 px-3 text-center text-[12px] text-[var(--text-tertiary)]">
                등록된 스트리머가 없습니다.
              </div>
            ) : (
              sortedStreamers.map((s) => {
                const isSel = selected?.id === s.id;
                const rec = recMap.get(s.id);
                const status = resolveStreamerStatus(s, rec);
                const railClass = getRowRailClass(status, isSel);
                const badge = getSidebarBadge(status);
                const avatarDotClass = getAvatarDotClass(status);
                const viewers = getStreamerViewers(s);
                const recentLbl =
                  formatRecentBroadcastLabel(s.last_broadcast_at) || s.last_broadcast_label || "";
                const savedParts = getSessionSavedPartsCount(rec);

                let sub = "";
                let subToneClass = "text-[var(--text-tertiary)]";
                if (status === "recording") {
                  sub = `${getSessionElapsedHms(rec)} · ${formatBytes(getSessionCurrentBytes(rec))}`;
                  subToneClass = "text-[var(--status-red-text)] font-medium";
                } else if (status === "waiting_connecting") {
                  sub = "LIVE · 스트림 연결 중";
                  subToneClass = "text-[var(--status-amber-text)] font-medium";
                } else if (status === "waiting") {
                  sub =
                    savedParts > 0
                      ? "다음 파트 전환 중"
                      : recentLbl
                        ? `방송 대기 중 · 최근 ${recentLbl}`
                        : "방송 대기 중";
                  subToneClass = "text-[var(--status-amber-text)] font-medium";
                } else if (status === "live_unrecorded") {
                  sub =
                    viewers !== null && viewers > 0
                      ? `방송 켜짐 · ${viewers.toLocaleString()}명`
                      : "방송 켜짐 · 미녹화";
                  subToneClass = "text-[var(--status-green-text)] font-medium";
                } else if (status === "offline") {
                  sub = recentLbl ? `오프라인 · 최근 ${recentLbl}` : "오프라인";
                } else {
                  sub = "상태 확인 중...";
                }

                const displayName = s.name || s.id;

                return (
                  <div
                    key={s.id}
                    className={cn(
                      "relative flex items-center gap-2 px-2 py-1.5 rounded-[var(--radius-md)] transition-colors",
                      getRowSurfaceClass(status, isSel),
                    )}
                  >
                    {railClass && (
                      <span
                        className={cn(
                          "absolute left-0 top-1.5 bottom-1.5 w-[3.5px] rounded-r",
                          railClass,
                        )}
                      />
                    )}
                    <button
                      type="button"
                      onClick={() => void handleSelectStreamer(s.id)}
                      className="flex-1 min-w-0 flex items-center gap-2.5 text-left cursor-pointer"
                    >
                      <div className="relative shrink-0">
                        <img
                          src={`/api/avatar/${encodeURIComponent(s.id)}`}
                          alt=""
                          className={cn(
                            "w-8 h-8 rounded-full object-cover bg-[var(--bg-inset)]",
                            getAvatarRingClass(status),
                          )}
                        />
                        {avatarDotClass && (
                          <span
                            className={cn(
                              "absolute -right-0.5 -bottom-0.5 w-2.5 h-2.5 rounded-full ring-2 ring-[var(--bg-surface)]",
                              avatarDotClass,
                            )}
                          />
                        )}
                      </div>

                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <span className="font-semibold text-[13px] truncate">{displayName}</span>
                          {badge && (
                            <span
                              className={cn(
                                "px-1.5 py-px rounded-full text-[10px] font-bold leading-[14px] shrink-0",
                                badge.className,
                              )}
                            >
                              {badge.label}
                            </span>
                          )}
                        </div>
                        <div className={cn("text-[11.5px] truncate tabular mt-0.5", subToneClass)}>
                          {sub}
                        </div>
                      </div>
                    </button>

                    <button
                      type="button"
                      title={
                        status === "recording"
                          ? "녹화 안전 종료"
                          : status === "waiting" || status === "waiting_connecting"
                            ? "방송 대기 취소"
                            : status === "live_unrecorded"
                              ? "지금 바로 녹화 시작"
                              : "방송 시작 시 자동 녹화 대기"
                      }
                      aria-label={
                        status === "recording"
                          ? `${displayName} 녹화 안전 종료`
                          : status === "waiting" || status === "waiting_connecting"
                            ? `${displayName} 방송 대기 취소`
                            : status === "live_unrecorded"
                              ? `${displayName} 녹화 시작`
                              : `${displayName} 방송 대기 시작`
                      }
                      onClick={() => void handleToggleRec(s.id)}
                      className={cn(
                        "w-7 h-7 rounded-full inline-flex items-center justify-center shrink-0 transition-colors cursor-pointer border",
                        status === "recording" &&
                          "bg-[var(--status-red)] text-white border-transparent hover:bg-[var(--status-red-hover)]",
                        (status === "waiting" || status === "waiting_connecting") &&
                          "bg-[var(--status-amber-tint)] text-[var(--status-amber-text)] border-[var(--amber-border)] hover:bg-[var(--status-amber)] hover:text-white",
                        status === "live_unrecorded" &&
                          "bg-[var(--status-green-tint)] text-[var(--status-green-text)] border-[var(--green-border)] hover:bg-[var(--status-green)] hover:text-white",
                        (status === "offline" || status === "checking") &&
                          "bg-[var(--bg-inset)] text-[var(--text-secondary)] border-[var(--border)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]",
                      )}
                    >
                      {status === "recording" ? (
                        <Square className="w-2.5 h-2.5 fill-current" />
                      ) : status === "waiting" || status === "waiting_connecting" ? (
                        <X className="w-3.5 h-3.5" />
                      ) : status === "live_unrecorded" ? (
                        <Circle className="w-2.5 h-2.5 fill-current" />
                      ) : (
                        <Clock className="w-3.5 h-3.5" />
                      )}
                    </button>
                  </div>
                );
              })
            )}
          </div>
        </aside>

        {/* Right Column: Hero + Log + Multi-rec */}
        <div className="flex flex-col gap-3 min-w-0">
          {!selected ? (
            <div className="rounded-[var(--radius-lg)] border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] py-14 px-4 text-center">
              <p className="text-[14px] font-semibold text-[var(--text-secondary)] m-0">
                스트리머를 추가해 주세요
              </p>
              <Button
                variant="primary"
                size="sm"
                className="mt-3"
                onClick={() => {
                  setEditingStreamer(null);
                  setModalOpen(true);
                }}
              >
                <Plus className="w-3.5 h-3.5" />
                첫 스트리머 등록
              </Button>
            </div>
          ) : (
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
                      {selectedRec?.quality || cfg.quality || "best"} 화질 · 자동 분할{" "}
                      {selectedRec?.segment_duration || cfg.segment_duration || "01:00:00"}
                    </span>
                  </>
                )}

                {selectedStatus === "waiting_connecting" && (
                  <>
                    <div className="flex flex-wrap items-center gap-2">
                      <Radio className="w-3.5 h-3.5 text-[var(--status-amber-text)] shrink-0" />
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
                      <Clock className="w-3.5 h-3.5 text-[var(--status-amber-text)] shrink-0" />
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
                          (selectedStatus === "waiting" ||
                            selectedStatus === "waiting_connecting") &&
                            "ring-2 ring-[var(--status-amber)]",
                          selectedStatus === "live_unrecorded" &&
                            "ring-2 ring-[var(--status-green)]",
                          (selectedStatus === "offline" || selectedStatus === "checking") &&
                            "border-2",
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
                          <ExternalLink className="w-3 h-3" />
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
                      <Button
                        variant="danger"
                        size="sm"
                        onClick={() => void handleToggleRec(selected.id)}
                      >
                        <Square className="w-3 h-3 fill-current" />
                        녹화 종료
                      </Button>
                    )}

                    {(selectedStatus === "waiting" ||
                      selectedStatus === "waiting_connecting") && (
                      <button
                        type="button"
                        onClick={() => void handleToggleRec(selected.id)}
                        className="h-10 sm:h-[32px] px-3.5 sm:px-3 text-[13.5px] sm:text-[12.5px] font-semibold rounded-[var(--radius-sm)] inline-flex items-center justify-center gap-1.5 border border-[var(--amber-border)] bg-[var(--status-amber-tint)] text-[var(--status-amber-text)] hover:bg-[var(--status-amber)] hover:text-white transition-colors duration-150 cursor-pointer whitespace-nowrap select-none"
                      >
                        <X className="w-3.5 h-3.5" />
                        대기 취소
                      </button>
                    )}

                    {selectedStatus === "live_unrecorded" && (
                      <Button
                        variant="success"
                        size="sm"
                        onClick={() => void handleToggleRec(selected.id)}
                      >
                        <Circle className="w-3 h-3 fill-current" />
                        녹화 시작
                      </Button>
                    )}

                    {(selectedStatus === "offline" || selectedStatus === "checking") && (
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => void handleToggleRec(selected.id)}
                      >
                        <Clock className="w-3.5 h-3.5" />
                        방송 대기 시작
                      </Button>
                    )}

                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={!selectedRec?.can_split}
                      onClick={() => void handleSplit(selected.id)}
                      title="현재 세그먼트를 즉시 분할하고 새 파트를 시작합니다"
                    >
                      <Scissors className="w-3.5 h-3.5" />
                      분할
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => void handleOpenFolder(selected.id)}
                    >
                      <FolderOpen className="w-3.5 h-3.5" />
                      폴더
                    </Button>

                    <Popover.Root open={moreOpen} onOpenChange={setMoreOpen}>
                      <Popover.Trigger asChild>
                        <button
                          type="button"
                          aria-label="스트리머 관리 메뉴"
                          className="h-10 w-10 sm:h-8 sm:w-8 inline-flex items-center justify-center rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer transition-colors"
                        >
                          <MoreVertical className="w-3.5 h-3.5" />
                        </button>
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
                              setMoreOpen(false);
                              setEditingStreamer(selected);
                              setModalOpen(true);
                            }}
                            className="w-full text-left px-2.5 py-1.5 rounded-[var(--radius-sm)] text-[12.5px] hover:bg-[var(--bg-surface-hover)] cursor-pointer"
                          >
                            정보 수정
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setMoreOpen(false);
                              setConfirmState({
                                open: true,
                                title: "스트리머 삭제",
                                message: `@${selected.id} 스트리머 프로필을 삭제할까요?`,
                                confirmLabel: "삭제",
                                danger: true,
                                onConfirm: () => {
                                  void apiRequest(
                                    `/api/streamers/${encodeURIComponent(selected.id)}`,
                                    {
                                      method: "DELETE",
                                    },
                                  )
                                    .then(() => {
                                      showToast("스트리머를 삭제했습니다.", "ok");
                                      onRefreshState();
                                    })
                                    .catch((err: any) =>
                                      showToast(err?.message || "삭제 실패", "err"),
                                    );
                                },
                              });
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
                      <div className="mono text-[18px] font-bold tabular mt-0.5">
                        {selectedElapsed}
                      </div>
                      <div className="text-[11.5px] font-medium text-[var(--status-red-text)] mt-0.5 tabular">
                        {selectedPartElapsed
                          ? `Part #${pad2(selectedPartNum)} · 현재 파트 ${selectedPartElapsed}`
                          : `Part #${pad2(selectedPartNum)} 녹화 중`}
                      </div>
                    </div>

                    <div className="px-3 py-2 rounded-[var(--radius-md)] bg-[var(--bg-inset)] border border-[var(--border)]">
                      <div className="text-[11.5px] text-[var(--text-tertiary)]">
                        현재 세그먼트 크기
                      </div>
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
                        {selectedSavedParts > 0
                          ? `완료 ${selectedSavedParts}파트 포함`
                          : "첫 파트 저장 중"}
                      </div>
                    </div>
                  </div>
                )}

                {(selectedStatus === "waiting" || selectedStatus === "waiting_connecting") &&
                  selectedRec && (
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
                    화질 {cfg.quality || "best"} · 분할 {cfg.segment_duration || "01:00:00"} ·
                    프록시 {cfg.use_adblock_proxy ? "ON" : "OFF"} · 자동MP4{" "}
                    {cfg.auto_convert_mp4 ? "ON" : "OFF"}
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
          )}

          {/* Collapsible Event Log Bar */}
          <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] overflow-hidden">
            <div className="px-3 py-2 flex items-center justify-between gap-2">
              <button
                type="button"
                onClick={() => setLogsExpanded((v) => !v)}
                className="flex-1 min-w-0 flex items-center gap-2 text-left cursor-pointer"
              >
                {logsExpanded ? (
                  <ChevronDown className="w-3.5 h-3.5 text-[var(--text-secondary)] shrink-0" />
                ) : (
                  <ChevronRight className="w-3.5 h-3.5 text-[var(--text-secondary)] shrink-0" />
                )}
                <span className="text-[12.5px] font-bold shrink-0">주요 기록</span>
                <span className="mono text-[11.5px] text-[var(--text-tertiary)] truncate">
                  {latestLog ? `[${latestLog.ts}] ${latestLog.msg}` : "기록이 없습니다"}
                </span>
              </button>
              <div className="flex items-center gap-1.5 shrink-0">
                {logsExpanded && (
                  <Button size="xs" variant="ghost" onClick={() => void handleClearLogs()}>
                    <Trash2 className="w-3 h-3" />
                    지우기
                  </Button>
                )}
                <Button size="xs" variant="ghost" onClick={() => setLogsExpanded((v) => !v)}>
                  {logsExpanded ? "접기" : "펼치기"}
                </Button>
              </div>
            </div>

            {logsExpanded && (
              <div
                ref={logViewerRef}
                onScroll={(e) => {
                  const el = e.currentTarget;
                  nearBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight <= 24;
                }}
                className="h-[156px] overflow-y-auto px-3 py-2 border-t border-[var(--border)] bg-[var(--bg-inset)] mono text-[11.5px] leading-relaxed text-[var(--text-secondary)]"
              >
                {visibleLogs.length === 0 ? (
                  <div className="text-[var(--text-tertiary)]">아직 기록이 없습니다.</div>
                ) : (
                  visibleLogs.map((entry, idx) => (
                    <div key={`${entry.ts}-${idx}`} className="break-all">
                      <span className="text-[var(--text-tertiary)]">[{entry.ts}]</span> {entry.msg}
                    </div>
                  ))
                )}
              </div>
            )}
          </section>

          {/* Active Multi-Recording / Background Session Footer Strip */}
          {showFooterStrip && (
            <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-2.5 flex flex-wrap items-center gap-2">
              <span className="text-[12px] font-bold text-[var(--text-secondary)] px-1 inline-flex items-center gap-2">
                <span>진행 중 세션</span>
                {footerRecordingCount > 0 && (
                  <span className="text-[11.5px] font-semibold text-[var(--status-red-text)] tabular">
                    녹화 {footerRecordingCount}
                  </span>
                )}
                {footerWaitingCount > 0 && (
                  <span className="text-[11.5px] font-semibold text-[var(--status-amber-text)] tabular">
                    대기 {footerWaitingCount}
                  </span>
                )}
              </span>

              {state.recordings.map((r) => {
                const isActiveRec = isSessionActivelyRecording(r);
                const bytes = getSessionCurrentBytes(r);
                const elapsed = getSessionElapsedHms(r);
                return (
                  <div
                    key={r.streamer_id}
                    className={cn(
                      "inline-flex items-center gap-2 px-2.5 py-1 rounded-full border text-[12px]",
                      isActiveRec
                        ? "border-[var(--danger-border)] bg-[var(--status-red-tint)]"
                        : "border-[var(--amber-border)] bg-[var(--status-amber-tint)]",
                    )}
                  >
                    <span
                      className={cn(
                        "text-[10.5px] font-bold",
                        isActiveRec
                          ? "text-[var(--status-red-text)]"
                          : "text-[var(--status-amber-text)]",
                      )}
                    >
                      {isActiveRec ? "REC" : "대기"}
                    </span>
                    <button
                      type="button"
                      onClick={() => void handleSelectStreamer(r.streamer_id)}
                      className="font-bold text-[var(--text-primary)] hover:underline cursor-pointer"
                    >
                      @{r.streamer_id}
                    </button>
                    <span className="mono text-[11.5px] text-[var(--text-secondary)] tabular">
                      {isActiveRec ? `${elapsed} · ${formatBytes(bytes)}` : "방송 대기 중"}
                    </span>
                    <button
                      type="button"
                      onClick={() => void handleToggleRec(r.streamer_id)}
                      className={cn(
                        "text-[11px] font-bold hover:underline cursor-pointer",
                        isActiveRec
                          ? "text-[var(--status-red-text)]"
                          : "text-[var(--status-amber-text)]",
                      )}
                    >
                      {isActiveRec ? "종료" : "취소"}
                    </button>
                  </div>
                );
              })}
            </section>
          )}
        </div>
      </div>

      <StreamerModal
        open={modalOpen}
        editing={editingStreamer}
        onClose={() => setModalOpen(false)}
        onSaved={onRefreshState}
      />
      <ConfirmDialog state={confirmState} onClose={() => setConfirmState(null)} />
    </div>
  );
}
