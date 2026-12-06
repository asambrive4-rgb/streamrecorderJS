// 역할: 스트리머 목록 사이드바, 상태 요약 바 및 추가·새로고침 헤더 컴포넌트

import { AppIcon, AppIcons, Button, IconButton } from "@/shared/components/ui";
import { cn } from "@/shared/utils/cn";
import { formatBytes, formatRecentBroadcastLabel } from "@/shared/utils/format";
import type { RecordingSession, StreamerProfile } from "@/webapp/types";
import {
  getSessionCurrentBytes,
  getSessionElapsedHms,
  getSessionSavedPartsCount,
  getStreamerViewers,
  resolveStreamerStatus,
  type LiveSummaryCounts,
} from "../liveState";
import {
  getAvatarDotClass,
  getAvatarRingClass,
  getRowRailClass,
  getRowSurfaceClass,
  getSidebarBadge,
} from "../liveStyles";

export function StreamerSidebar({
  streamers,
  selectedId,
  recMap,
  counts,
  refreshingLive,
  onRefreshLive,
  onOpenAddModal,
  onSelectStreamer,
  onToggleRec,
}: {
  streamers: StreamerProfile[];
  selectedId?: string;
  recMap: Map<string, RecordingSession>;
  counts: LiveSummaryCounts;
  refreshingLive: boolean;
  onRefreshLive: () => void;
  onOpenAddModal: () => void;
  onSelectStreamer: (sid: string) => void;
  onToggleRec: (sid: string) => void;
}) {
  return (
    <aside className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] overflow-hidden">
      <div className="px-3 py-2.5 border-b border-[var(--border)] flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 min-w-0">
          <span className="font-bold text-[13.5px]">스트리머</span>
          <span className="text-[11.5px] font-semibold text-[var(--text-tertiary)] tabular">
            {streamers.length}
          </span>
        </div>
        <div className="flex items-center gap-1">
          <IconButton
            size="sm"
            title="라이브 상태 새로고침"
            aria-label="라이브 상태 새로고침"
            onClick={onRefreshLive}
          >
            <AppIcon icon={AppIcons.refresh} size="sm" className={refreshingLive ? "animate-spin" : ""} />
          </IconButton>
          <Button size="xs" variant="secondary" onClick={onOpenAddModal}>
            <AppIcon icon={AppIcons.add} size="xs" />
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
        {streamers.length === 0 ? (
          <div className="py-8 px-3 text-center text-[12px] text-[var(--text-tertiary)]">
            등록된 스트리머가 없습니다.
          </div>
        ) : (
          streamers.map((s) => {
            const isSel = selectedId === s.id;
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
                  onClick={() => onSelectStreamer(s.id)}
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
                  onClick={() => onToggleRec(s.id)}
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
                    <AppIcon icon={AppIcons.stopSquare} className="w-2.5 h-2.5 fill-current" />
                  ) : status === "waiting" || status === "waiting_connecting" ? (
                    <AppIcon icon={AppIcons.close} size="sm" />
                  ) : status === "live_unrecorded" ? (
                    <AppIcon icon={AppIcons.recordDot} className="w-2.5 h-2.5 fill-current" />
                  ) : (
                    <AppIcon icon={AppIcons.clock} size="sm" />
                  )}
                </button>
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
}
