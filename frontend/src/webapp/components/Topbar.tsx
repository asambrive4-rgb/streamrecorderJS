import { useState } from "react";
import * as Popover from "@radix-ui/react-popover";
import { AlertTriangle, Copy, ExternalLink, Moon, RefreshCw, Sun } from "lucide-react";
import { apiRequest } from "@/shared/api/client";
import { Button } from "@/shared/components/ui/Button";
import { useToast } from "@/shared/components/ui/ToastProvider";
import type { SseStatus } from "@/shared/hooks/useSSE";
import type { ResolvedTheme } from "@/shared/hooks/useTheme";
import { cn } from "@/shared/utils/cn";
import { copyTextWithFallback } from "@/shared/utils/format";
import { summarizeLiveCounts } from "@/webapp/features/live/liveState";
import type { DashboardTab, RecordingSession, UnifiedState } from "@/webapp/types";

const ACTIVE_JOB_STATUSES = new Set(["queued", "preparing", "downloading", "muxing"]);

export function Topbar({
  state,
  activeTab,
  onSelectTab,
  sseStatus,
  resolvedTheme,
  onToggleTheme,
  onSafeRestart,
  onSafeShutdown,
  onRefreshState,
}: {
  state: UnifiedState;
  activeTab: DashboardTab;
  onSelectTab: (tab: DashboardTab) => void;
  sseStatus: SseStatus;
  resolvedTheme: ResolvedTheme;
  onToggleTheme: () => void;
  onSafeRestart: () => void;
  onSafeShutdown: () => void;
  onRefreshState: () => void;
}) {
  const { showToast } = useToast();
  const [popoverOpen, setPopoverOpen] = useState(false);
  const [togglingMedia, setTogglingMedia] = useState(false);

  const recMap = new Map<string, RecordingSession>();
  for (const r of state.recordings) recMap.set(r.streamer_id, r);
  const liveCounts = summarizeLiveCounts(state.streamers, recMap);
  const vodActive = state.vod_jobs.filter((j) => ACTIVE_JOB_STATUSES.has(j.status)).length;
  const patreonActive = state.patreon_jobs.filter((j) => ACTIVE_JOB_STATUSES.has(j.status)).length;
  const converting = Boolean(state.converter?.is_converting);
  const convPct = Math.round(Number(state.converter?.progress || 0));

  const ms = state.media_server;
  const recUrl = state.recorder_server?.url || window.location.origin;

  const missingTools: string[] = [];
  if (!state.tools?.streamlink) missingTools.push("Streamlink");
  if (!state.tools?.ffmpeg) missingTools.push("FFmpeg");

  const handleGoServer = async () => {
    try {
      if (!ms.running) {
        const started = await apiRequest<typeof ms>("/api/media-server/start", { method: "POST" });
        onRefreshState();
        window.open(started.pc_url || `http://127.0.0.1:${started.port}`, "_blank");
        return;
      }
      window.open(ms.pc_url || `http://127.0.0.1:${ms.port}`, "_blank");
    } catch (err: any) {
      showToast(err?.message || "영상 서버 시작 실패", "err");
    }
  };

  const handleToggleMediaServer = async () => {
    setTogglingMedia(true);
    try {
      await apiRequest(ms.running ? "/api/media-server/stop" : "/api/media-server/start", {
        method: "POST",
      });
      showToast(ms.running ? "영상 서버를 중지했습니다." : "영상 서버를 시작했습니다.", "ok");
      onRefreshState();
    } catch (err: any) {
      showToast(err?.message || "영상 서버 제어 실패", "err");
    } finally {
      setTogglingMedia(false);
    }
  };

  const handleAutostartChange = async (enabled: boolean) => {
    try {
      await apiRequest("/api/media-server/autostart", {
        method: "POST",
        body: { enabled },
      });
      onRefreshState();
    } catch (err: any) {
      showToast(err?.message || "자동 시작 설정 실패", "err");
    }
  };

  const copyAddr = async (val: string) => {
    const ok = await copyTextWithFallback(val);
    showToast(ok ? `주소 복사됨: ${val}` : "복사 실패", ok ? "ok" : "warn");
  };

  const liveBadge =
    liveCounts.recordingCount > 0
      ? { label: `REC ${liveCounts.recordingCount}`, tone: "bg-[var(--status-red)] text-white" }
      : liveCounts.waitingCount > 0
        ? { label: `대기 ${liveCounts.waitingCount}`, tone: "bg-[var(--status-amber)] text-white" }
        : liveCounts.liveUnrecordedCount > 0
          ? {
              label: `LIVE ${liveCounts.liveUnrecordedCount}`,
              tone: "bg-[var(--status-green)] text-white",
            }
          : null;

  const tabs: Array<{
    key: DashboardTab;
    label: string;
    badge?: string | number | null;
    badgeTone?: string;
  }> = [
    {
      key: "live",
      label: "라이브 녹화",
      badge: liveBadge?.label ?? null,
      badgeTone: liveBadge?.tone,
    },
    {
      key: "vod",
      label: "VOD 복구",
      badge: vodActive > 0 ? vodActive : null,
      badgeTone: "bg-[var(--accent)] text-white",
    },
    {
      key: "patreon",
      label: "Patreon",
      badge: patreonActive > 0 ? patreonActive : null,
      badgeTone: "bg-[var(--status-amber)] text-white",
    },
    {
      key: "library",
      label: "보관함 · MP4",
      badge: converting ? `${convPct}%` : null,
      badgeTone: "bg-[var(--status-green)] text-white",
    },
    { key: "watchlist", label: "볼 영상" },
    { key: "settings", label: "설정" },
  ];

  return (
    <>
      <header className="sticky top-0 z-40 bg-[var(--bg-surface)] border-b border-[var(--border)]">
        <div className="max-w-[1380px] mx-auto px-3 sm:px-4 min-h-[48px] flex flex-wrap sm:flex-nowrap items-center justify-between gap-2">
          {/* Brand */}
          <div className="flex items-center gap-2 shrink-0 text-[var(--text-primary)]">
            <div className="inline-flex items-center justify-center text-[var(--accent)]">
              <svg viewBox="0 0 24 24" width="17" height="17" fill="none" aria-hidden="true">
                <rect x="2" y="4" width="20" height="16" rx="4" stroke="currentColor" strokeWidth="1.8" />
                <polygon points="10,8.5 10,15.5 16,12" fill="currentColor" />
              </svg>
            </div>
            <span className="hidden lg:inline font-bold text-[14.5px] tracking-tight whitespace-nowrap">
              통합 레코더
            </span>
          </div>

          {/* 6 Tabs */}
          <nav
            role="tablist"
            aria-label="메인 메뉴"
            className="order-3 sm:order-none w-full sm:w-auto flex items-stretch gap-0.5 h-[40px] sm:h-[48px] overflow-x-auto no-scrollbar border-t sm:border-t-0 border-[var(--border)]"
          >
            {tabs.map((t) => {
              const isActive = activeTab === t.key;
              return (
                <button
                  key={t.key}
                  type="button"
                  role="tab"
                  aria-selected={isActive}
                  onClick={() => onSelectTab(t.key)}
                  className={cn(
                    "relative px-2.5 lg:px-3 inline-flex items-center gap-1.5 text-[12.5px] sm:text-[13px] font-semibold whitespace-nowrap transition-colors cursor-pointer shrink-0",
                    isActive
                      ? "text-[var(--text-primary)]"
                      : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]",
                  )}
                >
                  <span>{t.label}</span>
                  {t.badge !== null && t.badge !== undefined && (
                    <span
                      className={cn(
                        "px-1.5 py-0.2 rounded-full text-[10.5px] font-bold tabular leading-[16px]",
                        t.badgeTone,
                      )}
                    >
                      {t.badge}
                    </span>
                  )}
                  {isActive && (
                    <span className="absolute left-1.5 right-1.5 bottom-0 h-[2px] rounded-t bg-[var(--accent)]" />
                  )}
                </button>
              );
            })}
          </nav>

          {/* Right controls */}
          <div className="flex items-center gap-1.5 shrink-0">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => void handleGoServer()}
              title="영상 스트리밍 서버로 이동"
            >
              서버로 이동 ↗
            </Button>

            <Popover.Root open={popoverOpen} onOpenChange={setPopoverOpen}>
              <Popover.Trigger asChild>
                <button
                  type="button"
                  title="서버 상태 및 고정 주소 확인·관리"
                  className={cn(
                    "h-9 sm:h-7 px-3 sm:px-2.5 inline-flex items-center gap-1.5 rounded-full text-[13px] sm:text-[12px] font-semibold border transition-colors cursor-pointer",
                    ms.running
                      ? "bg-[var(--status-green-tint)] border-[rgba(48,164,108,0.35)] text-[var(--status-green-text)]"
                      : "bg-[var(--bg-inset)] border-[var(--border-strong)] text-[var(--text-primary)]",
                  )}
                >
                  <span
                    className={cn(
                      "w-2 h-2 rounded-full",
                      sseStatus === "online" ? "bg-[var(--status-green)]" : "bg-[var(--status-red)]",
                    )}
                  />
                  <span className="tabular">{ms.running ? `서버 :${ms.port}` : "서버"}</span>
                </button>
              </Popover.Trigger>

              <Popover.Portal>
                <Popover.Content
                  align="end"
                  sideOffset={8}
                  className="z-[120] w-[320px] rounded-[var(--radius-lg)] border border-[var(--border-strong)] bg-[var(--bg-elevated)] text-[var(--text-primary)] shadow-[var(--shadow-popover)] p-3 flex flex-col gap-2.5"
                >
                  {/* Recorder server */}
                  <div className="flex flex-col gap-1.5">
                    <div className="flex items-center justify-between text-[12.5px]">
                      <strong>트위치 통합 레코더</strong>
                      <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-[var(--status-green-tint)] text-[var(--status-green-text)]">
                        실행 중
                      </span>
                    </div>
                    <div className="flex items-center justify-between gap-2 px-2 py-1.5 rounded-[var(--radius-sm)] bg-[var(--bg-inset)] border border-[var(--border)]">
                      <div className="flex items-center gap-1.5 min-w-0">
                        <span className="text-[10.5px] font-bold px-1.5 py-0.5 rounded bg-[var(--bg-surface)] text-[var(--text-secondary)]">
                          PC
                        </span>
                        <code className="mono text-[11.5px] truncate">{recUrl}</code>
                      </div>
                      <Button size="xs" variant="ghost" onClick={() => void copyAddr(recUrl)}>
                        <Copy className="w-3 h-3" />
                        복사
                      </Button>
                    </div>
                  </div>

                  <div className="h-px bg-[var(--border)]" />

                  {/* Media server */}
                  <div className="flex flex-col gap-2">
                    <div className="flex items-center justify-between text-[12.5px]">
                      <strong>서버 영상 보관함</strong>
                      <span
                        className={cn(
                          "px-2 py-0.5 rounded-full text-[11px] font-semibold",
                          ms.running
                            ? "bg-[var(--status-green-tint)] text-[var(--status-green-text)]"
                            : "bg-[var(--bg-inset)] text-[var(--text-tertiary)]",
                        )}
                      >
                        {ms.running ? `실행 중 (:${ms.port})` : "중지됨"}
                      </span>
                    </div>

                    <div className="flex items-center gap-1.5 flex-wrap">
                      <Button
                        size="xs"
                        variant={ms.running ? "secondary" : "primary"}
                        disabled={togglingMedia}
                        onClick={() => void handleToggleMediaServer()}
                      >
                        {ms.running ? "중지" : "시작"}
                      </Button>
                      {ms.running && (
                        <Button
                          size="xs"
                          variant="ghost"
                          onClick={() => window.open(ms.pc_url || `http://127.0.0.1:${ms.port}`, "_blank")}
                        >
                          <ExternalLink className="w-3 h-3" />
                          새 탭
                        </Button>
                      )}
                      <label className="ml-auto inline-flex items-center gap-1.5 text-[11.5px] text-[var(--text-secondary)] cursor-pointer">
                        <input
                          type="checkbox"
                          checked={Boolean(ms.autostart)}
                          onChange={(e) => void handleAutostartChange(e.target.checked)}
                          className="accent-[var(--accent)]"
                        />
                        <span>자동 시작</span>
                      </label>
                    </div>

                    {ms.running ? (
                      <div className="flex flex-col gap-1.5">
                        {[
                          { label: "핫스팟", url: ms.hotspot_url || `http://192.168.137.1:${ms.port}` },
                          { label: "PC", url: ms.pc_url || `http://127.0.0.1:${ms.port}` },
                        ].map((row) => (
                          <div
                            key={row.label}
                            className="flex items-center justify-between gap-2 px-2 py-1 rounded-[var(--radius-sm)] bg-[var(--bg-inset)] border border-[var(--border)]"
                          >
                            <div className="flex items-center gap-1.5 min-w-0">
                              <span className="text-[10.5px] font-bold px-1.5 py-0.5 rounded bg-[var(--bg-surface)] text-[var(--text-secondary)] shrink-0">
                                {row.label}
                              </span>
                              <code className="mono text-[11.5px] truncate">{row.url}</code>
                            </div>
                            <Button size="xs" variant="ghost" onClick={() => void copyAddr(row.url)}>
                              복사
                            </Button>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p className="text-[11.5px] text-[var(--text-tertiary)] m-0">
                        시작을 누르면 모바일/LAN 스트리밍 서버(:{ms.port})가 열립니다.
                      </p>
                    )}
                  </div>

                  <div className="h-px bg-[var(--border)]" />

                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] text-[var(--text-tertiary)]">트레이 아이콘에서도 제어</span>
                    <div className="flex items-center gap-1.5">
                      <Button
                        size="xs"
                        variant="secondary"
                        onClick={() => {
                          setPopoverOpen(false);
                          onSafeRestart();
                        }}
                      >
                        재시작
                      </Button>
                      <Button
                        size="xs"
                        variant="danger"
                        onClick={() => {
                          setPopoverOpen(false);
                          onSafeShutdown();
                        }}
                      >
                        안전 종료
                      </Button>
                    </div>
                  </div>
                </Popover.Content>
              </Popover.Portal>
            </Popover.Root>

            <button
              type="button"
              onClick={() => window.location.reload()}
              title="페이지 새로고침"
              aria-label="페이지 새로고침"
              className="h-10 w-10 sm:h-8 sm:w-8 inline-flex items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)] cursor-pointer"
            >
              <RefreshCw className="w-4 h-4 sm:w-3.5 sm:h-3.5" />
            </button>

            <button
              type="button"
              onClick={onToggleTheme}
              title="테마 전환 (다크 / 라이트)"
              aria-label="테마 전환"
              className="h-10 sm:h-8 px-3 sm:px-2 inline-flex items-center gap-1 rounded-[var(--radius-sm)] border border-[var(--border)] bg-[var(--bg-inset)] text-[12.5px] sm:text-[11.5px] font-semibold text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
            >
              {resolvedTheme === "light" ? (
                <Sun className="w-4 h-4 sm:w-3.5 sm:h-3.5" />
              ) : (
                <Moon className="w-4 h-4 sm:w-3.5 sm:h-3.5" />
              )}
              <span className="hidden md:inline">{resolvedTheme === "light" ? "라이트" : "다크"}</span>
            </button>
          </div>
        </div>
      </header>

      {missingTools.length > 0 && (
        <div className="max-w-[1380px] mx-auto px-3 sm:px-4 mt-2.5">
          <div className="flex items-center gap-2 px-3 py-2 rounded-[var(--radius-md)] border border-[var(--amber-border)] bg-[var(--status-amber-tint)] text-[var(--status-amber-text)] text-[12.5px] font-semibold">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>감지되지 않은 필수 도구: {missingTools.join(", ")} (설정 탭에서 경로 및 상태를 확인하세요)</span>
          </div>
        </div>
      )}
    </>
  );
}
