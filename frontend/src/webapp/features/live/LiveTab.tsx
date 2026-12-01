import { useEffect, useMemo, useRef, useState } from "react";
import * as Popover from "@radix-ui/react-popover";
import { ChevronDown, ChevronRight, FolderOpen, MoreVertical, Plus, RefreshCw, Scissors, Trash2 } from "lucide-react";
import { apiRequest } from "@/shared/api/client";
import { Button } from "@/shared/components/ui/Button";
import { ConfirmDialog, type ConfirmDialogState } from "@/shared/components/ui/Modal";
import { useToast } from "@/shared/components/ui/ToastProvider";
import { cn } from "@/shared/utils/cn";
import { formatBytes, formatRecentBroadcastLabel } from "@/shared/utils/format";
import type { DashboardTab, RecordingSession, StreamerProfile, UnifiedState } from "@/webapp/types";
import { StreamerModal } from "./StreamerModal";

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

  const selected = useMemo(
    () =>
      state.streamers.find((s) => s.id === state.selected_streamer_id) ||
      state.streamers[0] ||
      null,
    [state.streamers, state.selected_streamer_id],
  );

  const selectedRec = selected ? recMap.get(selected.id) ?? null : null;
  const liveCount = state.streamers.filter((s) => s.is_live === true).length;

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
    try {
      if (active) {
        await apiRequest("/api/recording/stop", { method: "POST", body: { streamer_id: sid } });
        showToast(`@${sid} 녹화를 안전 종료합니다.`, "ok");
      } else {
        await apiRequest("/api/recording/start", { method: "POST", body: { streamer_id: sid } });
        showToast(`@${sid} 녹화를 시작(대기)합니다.`, "ok");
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

  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-1 md:grid-cols-[232px_1fr] gap-3 items-start">
        {/* Left Streamer Pane */}
        <aside className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] overflow-hidden">
          <div className="px-3 py-2.5 border-b border-[var(--border)] flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 min-w-0">
              <span className="font-bold text-[13.5px]">스트리머</span>
              <span className="text-[11.5px] font-semibold text-[var(--text-tertiary)] tabular">
                {liveCount > 0 ? `${state.streamers.length} · LIVE ${liveCount}` : state.streamers.length}
              </span>
            </div>
            <div className="flex items-center gap-1">
              <button
                type="button"
                title="라이브 상태 새로고침"
                onClick={() => void handleRefreshLive()}
                className="h-7 w-7 inline-flex items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)] cursor-pointer"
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

          <div className="p-1.5 flex flex-col gap-1 max-h-[540px] overflow-y-auto">
            {state.streamers.length === 0 ? (
              <div className="py-8 px-3 text-center text-[12px] text-[var(--text-tertiary)]">
                등록된 스트리머가 없습니다.
              </div>
            ) : (
              state.streamers.map((s) => {
                const isSel = selected?.id === s.id;
                const rec = recMap.get(s.id);
                let sub = `@${s.id}`;
                if (rec) {
                  sub = rec.is_recording
                    ? `녹화 중 · ${rec.elapsed_text || "00:00:00"}`
                    : "방송 대기 중";
                } else if (s.is_live === true) {
                  sub =
                    s.viewer_count !== null && s.viewer_count !== undefined
                      ? `LIVE · ${Number(s.viewer_count).toLocaleString()}명`
                      : "LIVE";
                } else {
                  const recLbl = formatRecentBroadcastLabel(s.last_broadcast_at);
                  if (recLbl) sub = `최근 ${recLbl}`;
                }

                return (
                  <div
                    key={s.id}
                    className={cn(
                      "relative flex items-center gap-2 px-2 py-1.5 rounded-[var(--radius-md)] transition-colors",
                      isSel ? "bg-[var(--bg-elevated)]" : "hover:bg-[var(--bg-surface-hover)]",
                    )}
                  >
                    {(isSel || rec) && (
                      <span
                        className={cn(
                          "absolute left-0 top-1.5 bottom-1.5 w-[3px] rounded-r",
                          rec ? "bg-[var(--status-red)]" : "bg-[var(--accent)]",
                        )}
                      />
                    )}
                    <button
                      type="button"
                      onClick={() => void handleSelectStreamer(s.id)}
                      className="flex-1 min-w-0 flex items-center gap-2 text-left cursor-pointer"
                    >
                      <img
                        src={`/api/avatar/${encodeURIComponent(s.id)}`}
                        alt=""
                        className="w-8 h-8 rounded-full object-cover shrink-0 border border-[var(--border)] bg-[var(--bg-inset)]"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <span className="font-semibold text-[13px] truncate">{s.name || s.id}</span>
                          {s.is_live === true && (
                            <span className="w-1.5 h-1.5 rounded-full bg-[var(--status-red)] shrink-0" />
                          )}
                        </div>
                        <div
                          className={cn(
                            "text-[11.5px] truncate tabular",
                            rec
                              ? "text-[var(--status-red-text)] font-medium"
                              : s.is_live === true
                                ? "text-[var(--status-green-text)]"
                                : "text-[var(--text-tertiary)]",
                          )}
                        >
                          {sub}
                        </div>
                      </div>
                    </button>
                    <button
                      type="button"
                      title={rec ? "녹화 안전 종료" : "녹화 시작/대기"}
                      onClick={() => void handleToggleRec(s.id)}
                      className={cn(
                        "w-7 h-7 rounded-full inline-flex items-center justify-center text-[11px] shrink-0 transition-colors cursor-pointer border",
                        rec
                          ? "bg-[var(--status-red)] text-white border-transparent hover:bg-[var(--status-red-hover)]"
                          : s.is_live === true
                            ? "bg-[var(--status-red-tint)] text-[var(--status-red-text)] border-[var(--danger-border)] hover:bg-[var(--status-red)] hover:text-white"
                            : "bg-[var(--bg-inset)] text-[var(--text-secondary)] border-[var(--border)] hover:border-[var(--border-strong)]",
                      )}
                    >
                      {rec ? "■" : "●"}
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
            <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-4 flex flex-col gap-3.5">
              {/* Hero Top */}
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="flex items-center gap-3 min-w-0">
                  <div className="relative shrink-0">
                    <img
                      src={`/api/avatar/${encodeURIComponent(selected.id)}`}
                      alt=""
                      className="w-12 h-12 rounded-full object-cover border-2 bg-[var(--bg-inset)]"
                      style={{ borderColor: selected.color || "var(--border-strong)" }}
                    />
                    {selectedRec && (
                      <span className="absolute -right-0.5 -bottom-0.5 w-3.5 h-3.5 rounded-full bg-[var(--status-red)] ring-2 ring-[var(--bg-surface)]" />
                    )}
                  </div>

                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="text-[16px] font-bold tracking-tight m-0 truncate">
                        {selected.name || selected.id}
                      </h2>
                      <span className="mono text-[12px] text-[var(--text-tertiary)]">@{selected.id}</span>
                      {selected.is_live === true ? (
                        <span className="px-2 py-0.5 rounded-full text-[11px] font-bold bg-[var(--status-red-tint)] text-[var(--status-red-text)] tabular">
                          LIVE
                          {selected.viewer_count !== null && selected.viewer_count !== undefined
                            ? ` · ${Number(selected.viewer_count).toLocaleString()}명`
                            : ""}
                        </span>
                      ) : (
                        <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-[var(--bg-inset)] text-[var(--text-tertiary)]">
                          {selected.is_live === false ? "오프라인" : "확인 중"}
                        </span>
                      )}
                    </div>
                    <p className="text-[12.5px] text-[var(--text-secondary)] truncate mt-1 m-0">
                      {selected.is_live === true && selected.stream_title
                        ? `${selected.game_name ? `[${selected.game_name}] ` : ""}${selected.stream_title}`
                        : selected.last_broadcast_at
                          ? `오프라인 · 최근 방송 ${formatRecentBroadcastLabel(selected.last_broadcast_at)}`
                          : "방송 시작 시 자동 감지되어 녹화를 시작할 수 있습니다."}
                    </p>
                  </div>
                </div>

                {/* Hero Actions */}
                <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                  <Button
                    variant={selectedRec ? "danger" : "primary"}
                    size="sm"
                    onClick={() => void handleToggleRec(selected.id)}
                  >
                    {selectedRec ? "안전 종료" : selected.is_live ? "녹화 시작" : "녹화 대기"}
                  </Button>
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
                        className="h-7 w-7 inline-flex items-center justify-center rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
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
                                void apiRequest(`/api/streamers/${encodeURIComponent(selected.id)}`, {
                                  method: "DELETE",
                                })
                                  .then(() => {
                                    showToast("스트리머를 삭제했습니다.", "ok");
                                    onRefreshState();
                                  })
                                  .catch((err: any) => showToast(err?.message || "삭제 실패", "err"));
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

              {/* Conditional Metrics Strip (only while recording/waiting) */}
              {selectedRec && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-2 border-t border-[var(--border)]">
                  <div className="px-3 py-2 rounded-[var(--radius-md)] bg-[var(--bg-inset)] border border-[var(--border)]">
                    <div className="text-[11.5px] text-[var(--text-tertiary)]">경과 시간</div>
                    <div className="mono text-[18px] font-bold tabular mt-0.5">
                      {selectedRec.elapsed_text || "00:00:00"}
                    </div>
                    <div className="text-[11.5px] font-medium text-[var(--status-red-text)] mt-0.5">
                      {selectedRec.is_recording
                        ? `● Part #${String(selectedRec.current_part || 1).padStart(2, "0")} 녹화 중`
                        : `● 방송 대기 (Part #${String(selectedRec.current_part || 1).padStart(2, "0")})`}
                    </div>
                  </div>
                  <div className="px-3 py-2 rounded-[var(--radius-md)] bg-[var(--bg-inset)] border border-[var(--border)]">
                    <div className="text-[11.5px] text-[var(--text-tertiary)]">현재 세그먼트 크기</div>
                    <div className="mono text-[18px] font-bold tabular mt-0.5">
                      {formatBytes(selectedRec.current_file_size_bytes)}
                    </div>
                    <div className="text-[11.5px] text-[var(--text-secondary)] truncate mt-0.5">
                      {selectedRec.completed_parts
                        ? `완료 ${selectedRec.completed_parts}파트 · 총 ${formatBytes(selectedRec.total_bytes)}`
                        : selectedRec.current_file_name || "수신 대기"}
                    </div>
                  </div>
                </div>
              )}

              {/* Config Summary Strip */}
              <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-[var(--radius-sm)] bg-[var(--bg-inset)] border border-[var(--border)] text-[12px] text-[var(--text-secondary)]">
                <span>
                  화질 {cfg.quality || "best"} · 분할 {cfg.segment_duration || "01:00:00"} · 프록시{" "}
                  {cfg.use_adblock_proxy ? "ON" : "OFF"} · 자동MP4 {cfg.auto_convert_mp4 ? "ON" : "OFF"}
                </span>
                <button
                  type="button"
                  onClick={() => onJumpSettings("settings")}
                  className="text-[var(--accent-text)] font-semibold hover:underline cursor-pointer"
                >
                  설정 변경 →
                </button>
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

          {/* Active Multi-Recording Footer Strip (only when >= 2) */}
          {state.recordings.length >= 2 && (
            <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-2.5 flex flex-wrap items-center gap-2">
              <span className="text-[12px] font-bold text-[var(--text-secondary)] px-1">
                동시 녹화 ({state.recordings.length})
              </span>
              {state.recordings.map((r) => (
                <div
                  key={r.streamer_id}
                  className="inline-flex items-center gap-2 px-2.5 py-1 rounded-full border border-[var(--danger-border)] bg-[var(--status-red-tint)] text-[12px]"
                >
                  <button
                    type="button"
                    onClick={() => void handleSelectStreamer(r.streamer_id)}
                    className="font-bold text-[var(--text-primary)] hover:underline cursor-pointer"
                  >
                    @{r.streamer_id}
                  </button>
                  <span className="mono text-[11.5px] text-[var(--text-secondary)] tabular">
                    {r.elapsed_text || "00:00:00"} · {formatBytes(r.current_file_size_bytes)}
                  </span>
                  <button
                    type="button"
                    onClick={() => void handleToggleRec(r.streamer_id)}
                    className="text-[11px] font-bold text-[var(--status-red-text)] hover:underline cursor-pointer"
                  >
                    종료
                  </button>
                </div>
              ))}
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
