// 역할: 실시간 녹화 로그 뷰어 및 다중 녹화 세션 하단 요약 스트립 컴포넌트

import { useEffect, useRef } from "react";
import { AppIcon, AppIcons, Button, Panel } from "@/shared/components/ui";
import { cn } from "@/shared/utils/cn";
import { formatBytes } from "@/shared/utils/format";
import type { LogEntry, RecordingSession } from "@/webapp/types";
import {
  getSessionCurrentBytes,
  getSessionElapsedHms,
  isSessionActivelyRecording,
} from "../liveState";

export function LiveLogPanel({
  logs,
  expanded,
  onToggleExpanded,
  onClearLogs,
}: {
  logs: LogEntry[];
  expanded: boolean;
  onToggleExpanded: () => void;
  onClearLogs: () => void;
}) {
  const logViewerRef = useRef<HTMLDivElement>(null);
  const nearBottomRef = useRef(true);

  const visibleLogs = logs.slice(-300);
  const latestLog = visibleLogs.length > 0 ? visibleLogs[visibleLogs.length - 1] : null;

  useEffect(() => {
    const el = logViewerRef.current;
    if (!expanded || !el) return;
    if (nearBottomRef.current) {
      el.scrollTop = el.scrollHeight;
    }
  }, [logs, expanded]);

  return (
    <Panel className="p-0 gap-0 overflow-hidden">
      <div className="px-4 py-2.5 flex items-center justify-between gap-2">
        <button
          type="button"
          onClick={onToggleExpanded}
          className="flex-1 min-w-0 flex items-center gap-2 text-left cursor-pointer"
        >
          <AppIcon
            icon={expanded ? AppIcons.chevronDown : AppIcons.chevronRight}
            size="sm"
            className="text-[var(--text-secondary)]"
          />
          <span className="text-[13px] font-bold shrink-0">주요 기록</span>
          <span className="mono text-[11.5px] text-[var(--text-tertiary)] truncate">
            {latestLog ? `[${latestLog.ts}] ${latestLog.msg}` : "기록이 없습니다"}
          </span>
        </button>
        <div className="flex items-center gap-1.5 shrink-0">
          {expanded && (
            <Button size="xs" variant="ghost" onClick={onClearLogs}>
              <AppIcon icon={AppIcons.delete} size="xs" />
              지우기
            </Button>
          )}
          <Button size="xs" variant="ghost" onClick={onToggleExpanded}>
            {expanded ? "접기" : "펼치기"}
          </Button>
        </div>
      </div>

      {expanded && (
        <div
          ref={logViewerRef}
          onScroll={(e) => {
            const el = e.currentTarget;
            nearBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight <= 24;
          }}
          className="h-[156px] overflow-y-auto mx-3 mb-3 px-3 py-2.5 rounded-[var(--radius-md)] bg-[var(--bg-inset)] mono text-[11.5px] leading-relaxed text-[var(--text-secondary)]"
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
    </Panel>
  );
}

export function ActiveSessionsStrip({
  recordings,
  selectedId,
  onSelectStreamer,
  onToggleRec,
}: {
  recordings: RecordingSession[];
  selectedId?: string;
  onSelectStreamer: (sid: string) => void;
  onToggleRec: (sid: string) => void;
}) {
  const showFooterStrip =
    recordings.length >= 2 ||
    (recordings.length === 1 && recordings[0].streamer_id !== selectedId);
  if (!showFooterStrip) return null;

  const footerRecordingCount = recordings.filter((r) => isSessionActivelyRecording(r)).length;
  const footerWaitingCount = recordings.length - footerRecordingCount;

  return (
    <Panel className="p-3 flex-row flex-wrap items-center gap-2">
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

      {recordings.map((r) => {
        const isActiveRec = isSessionActivelyRecording(r);
        const bytes = getSessionCurrentBytes(r);
        const elapsed = getSessionElapsedHms(r);
        return (
          <div
            key={r.streamer_id}
            className={cn(
              "inline-flex items-center gap-2 px-3 py-1 rounded-[var(--radius-sm)] ring-[1.5px] ring-inset text-[12px]",
              isActiveRec
                ? "ring-[var(--danger-border)] bg-[var(--status-red-tint)]"
                : "ring-[var(--amber-border)] bg-[var(--status-amber-tint)]",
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
              onClick={() => onSelectStreamer(r.streamer_id)}
              className="font-bold text-[var(--text-primary)] hover:underline cursor-pointer"
            >
              @{r.streamer_id}
            </button>
            <span className="mono text-[11.5px] text-[var(--text-secondary)] tabular">
              {isActiveRec ? `${elapsed} · ${formatBytes(bytes)}` : "방송 대기 중"}
            </span>
            <button
              type="button"
              onClick={() => onToggleRec(r.streamer_id)}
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
    </Panel>
  );
}
