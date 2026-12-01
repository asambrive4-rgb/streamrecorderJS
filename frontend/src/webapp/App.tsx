import { useCallback, useRef, useState } from "react";
import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiRequest } from "@/shared/api/client";
import { ConfirmDialog, type ConfirmDialogState } from "@/shared/components/ui/Modal";
import { ToastProvider, useToast } from "@/shared/components/ui/ToastProvider";
import { useHashTab } from "@/shared/hooks/useHashTab";
import { useSSE } from "@/shared/hooks/useSSE";
import { useTheme, type ThemeMode } from "@/shared/hooks/useTheme";
import { Topbar } from "./components/Topbar";
import { LibraryTab } from "./features/library/LibraryTab";
import { LiveTab } from "./features/live/LiveTab";
import { PatreonTab } from "./features/patreon/PatreonTab";
import { SettingsTab } from "./features/settings/SettingsTab";
import { VodTab } from "./features/vod/VodTab";
import { WatchlistTab } from "./features/watchlist/WatchlistTab";
import type { DashboardTab, PatreonJobItem, UnifiedState, VodCardItem, VodJobItem } from "./types";

const VALID_TABS = ["live", "vod", "patreon", "library", "watchlist", "settings"] as const;

const SSE_EVENTS = [
  "snapshot",
  "media_server_update",
  "streamers_update",
  "recording_update",
  "recorder_log",
  "recorder_logs_cleared",
  "converter_update",
  "library_changed",
  "vod_card_update",
  "vod_card_removed",
  "vod_cards_cleared",
  "vod_job_update",
  "vod_job_removed",
  "patreon_auth_update",
  "patreon_job_update",
  "patreon_job_removed",
  "patreon_creators_update",
  "watchlist_update",
  "settings_update",
];

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      refetchOnWindowFocus: false,
    },
  },
});

function DashboardShell() {
  const { showToast } = useToast();
  const qc = useQueryClient();
  const { activeTab, setTab } = useHashTab<DashboardTab>({
    validTabs: VALID_TABS,
    defaultTab: "live",
  });
  const { resolved: resolvedTheme, updateMode } = useTheme("Dark");

  const [libraryVersion, setLibraryVersion] = useState(0);
  const [liveModalOpen, setLiveModalOpen] = useState(false);
  const [confirmState, setConfirmState] = useState<ConfirmDialogState | null>(null);
  const [shuttingDownBanner, setShuttingDownBanner] = useState<string | null>(null);

  const { data: state, refetch } = useQuery({
    queryKey: ["unified-state"],
    queryFn: () => apiRequest<UnifiedState>("/api/state"),
  });

  const handleSseEvent = useCallback(
    (etype: string, payload: any) => {
      if (etype === "snapshot") {
        qc.setQueryData<UnifiedState>(["unified-state"], payload);
        if (payload?.config?.theme_mode) {
          updateMode(payload.config.theme_mode as ThemeMode);
        }
        return;
      }

      if (etype === "library_changed") {
        setLibraryVersion((v) => v + 1);
        return;
      }

      qc.setQueryData<UnifiedState>(["unified-state"], (prev) => {
        if (!prev) return prev;
        switch (etype) {
          case "media_server_update":
            return { ...prev, media_server: payload };
          case "streamers_update":
            return {
              ...prev,
              selected_streamer_id: payload.selected_streamer_id ?? prev.selected_streamer_id,
              streamers: Array.isArray(payload.streamers) ? payload.streamers : prev.streamers,
            };
          case "recording_update":
            return {
              ...prev,
              recordings: Array.isArray(payload.sessions) ? payload.sessions : prev.recordings,
            };
          case "recorder_log": {
            const nextLogs = [...prev.logs, payload].slice(-300);
            return { ...prev, logs: nextLogs };
          }
          case "recorder_logs_cleared":
            return { ...prev, logs: [] };
          case "converter_update":
            return { ...prev, converter: payload };
          case "vod_card_update": {
            const card = payload as VodCardItem;
            const exists = prev.vod_cards.some((c) => c.key === card.key);
            const nextCards = exists
              ? prev.vod_cards.map((c) => (c.key === card.key ? card : c))
              : [card, ...prev.vod_cards];
            return { ...prev, vod_cards: nextCards };
          }
          case "vod_card_removed":
            return {
              ...prev,
              vod_cards: prev.vod_cards.filter((c) => c.key !== payload.key),
            };
          case "vod_cards_cleared":
            return { ...prev, vod_cards: [] };
          case "vod_job_update": {
            const job = payload as VodJobItem;
            const exists = prev.vod_jobs.some((j) => j.id === job.id);
            const nextJobs = exists
              ? prev.vod_jobs.map((j) => (j.id === job.id ? job : j))
              : [...prev.vod_jobs, job];
            return { ...prev, vod_jobs: nextJobs };
          }
          case "vod_job_removed":
            return {
              ...prev,
              vod_jobs: prev.vod_jobs.filter((j) => j.id !== payload.id),
            };
          case "patreon_auth_update":
            return { ...prev, patreon_auth: payload };
          case "patreon_job_update": {
            const pj = payload as PatreonJobItem;
            const exists = prev.patreon_jobs.some((j) => j.id === pj.id);
            const nextJobs = exists
              ? prev.patreon_jobs.map((j) => (j.id === pj.id ? pj : j))
              : [...prev.patreon_jobs, pj];
            return { ...prev, patreon_jobs: nextJobs };
          }
          case "patreon_job_removed":
            return {
              ...prev,
              patreon_jobs: prev.patreon_jobs.filter((j) => j.id !== payload.id),
            };
          case "patreon_creators_update":
            return {
              ...prev,
              patreon_creators: Array.isArray(payload.creators)
                ? payload.creators
                : prev.patreon_creators,
            };
          case "watchlist_update":
            return { ...prev, watchlist: payload };
          case "settings_update":
            if (payload?.config?.theme_mode) {
              updateMode(payload.config.theme_mode as ThemeMode);
            }
            return {
              ...prev,
              config: payload.config ?? prev.config,
              disk: payload.disk ?? prev.disk,
              patreon_disk: payload.patreon_disk ?? prev.patreon_disk,
            };
          default:
            return prev;
        }
      });
    },
    [qc, updateMode],
  );

  const { status: sseStatus, stop: stopSSE } = useSSE({
    url: "/api/events",
    events: SSE_EVENTS,
    onEvent: handleSseEvent,
  });

  const stopSseRef = useRef(stopSSE);
  stopSseRef.current = stopSSE;

  const pollHealthAndReload = useCallback(() => {
    const startMs = Date.now();
    const timer = window.setTimeout(function tick() {
      if (Date.now() - startMs > 20_000) {
        setShuttingDownBanner(null);
        showToast("재시작 확인 시간이 초과되었습니다. 직접 새로고침해 주세요.", "warn");
        return;
      }
      fetch("/api/health", { cache: "no-store" })
        .then((r) => {
          if (r.ok) {
            window.location.reload();
            return;
          }
          window.setTimeout(tick, 600);
        })
        .catch(() => {
          window.setTimeout(tick, 600);
        });
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [showToast]);

  const executeShutdown = useCallback(
    async (force: boolean) => {
      try {
        const res = await apiRequest<{ message?: string }>("/api/system/shutdown", {
          method: "POST",
          body: { force, auto_stop_recordings: true },
        });
        stopSseRef.current();
        setShuttingDownBanner(res.message || "통합 서버가 안전하게 종료되었습니다.");
        showToast(res.message || "서버를 종료합니다.", "ok");
      } catch (err) {
        if (err instanceof ApiError && err.status === 409 && !force) {
          setConfirmState({
            open: true,
            title: "진행 중인 작업 확인",
            message: `${err.message}\n그래도 강제로 서버를 종료할까요?`,
            confirmLabel: "강제 종료",
            danger: true,
            onConfirm: () => void executeShutdown(true),
          });
          return;
        }
        showToast(err instanceof Error ? err.message : "종료 실패", "err");
      }
    },
    [showToast],
  );

  const executeRestart = useCallback(
    async (force: boolean) => {
      try {
        const res = await apiRequest<{ message?: string }>("/api/system/restart", {
          method: "POST",
          body: { force, auto_stop_recordings: true, resume_recordings: true },
        });
        stopSseRef.current();
        setShuttingDownBanner(res.message || "통합 서버를 재시작하는 중입니다...");
        pollHealthAndReload();
      } catch (err) {
        if (err instanceof ApiError && err.status === 409 && !force) {
          setConfirmState({
            open: true,
            title: "진행 중인 작업 확인",
            message: `${err.message}\n그래도 강제로 재시작할까요?`,
            confirmLabel: "강제 재시작",
            danger: true,
            onConfirm: () => void executeRestart(true),
          });
          return;
        }
        showToast(err instanceof Error ? err.message : "재시작 실패", "err");
      }
    },
    [pollHealthAndReload, showToast],
  );

  const requestSafeRestart = useCallback(() => {
    const recCnt = state?.recordings.length ?? 0;
    setConfirmState({
      open: true,
      title: "통합 서버 재시작",
      message:
        recCnt > 0
          ? `진행 중인 라이브 녹화 ${recCnt}건을 안전 저장 후 재시작하고 녹화를 자동 재개합니다. 진행할까요?`
          : "통합 서버를 안전하게 재시작할까요?",
      confirmLabel: "재시작",
      onConfirm: () => void executeRestart(false),
    });
  }, [state?.recordings.length, executeRestart]);

  const handleToggleQuickTheme = async () => {
    const next: ThemeMode = resolvedTheme === "light" ? "Dark" : "Light";
    updateMode(next);
    try {
      await apiRequest("/api/settings", { method: "POST", body: { theme_mode: next } });
    } catch {
      // ignore
    }
  };

  if (!state) {
    return (
      <div className="min-h-screen flex items-center justify-center text-[var(--text-secondary)] text-[13.5px]">
        통합 레코더 상태를 불러오는 중...
      </div>
    );
  }

  return (
    <div className="min-h-screen flex flex-col">
      <Topbar
        state={state}
        activeTab={activeTab}
        onSelectTab={(t) => setTab(t)}
        sseStatus={sseStatus}
        resolvedTheme={resolvedTheme}
        onToggleTheme={() => void handleToggleQuickTheme()}
        onSafeRestart={requestSafeRestart}
        onSafeShutdown={() => void executeShutdown(false)}
        onRefreshState={() => void refetch()}
      />

      {shuttingDownBanner && (
        <div className="max-w-[1380px] w-full mx-auto px-3 sm:px-4 mt-3">
          <div className="px-4 py-3 rounded-[var(--radius-md)] border border-[var(--amber-border)] bg-[var(--status-amber-tint)] text-[var(--status-amber-text)] text-[13px] font-semibold">
            {shuttingDownBanner}
          </div>
        </div>
      )}

      <main className="max-w-[1380px] w-full mx-auto px-3 sm:px-4 py-3.5 flex-1">
        {activeTab === "live" && (
          <LiveTab
            state={state}
            onOptimisticSelect={(sid) =>
              qc.setQueryData<UnifiedState>(["unified-state"], (prev) =>
                prev ? { ...prev, selected_streamer_id: sid } : prev,
              )
            }
            onJumpSettings={(t) => setTab(t)}
            onRefreshState={() => void refetch()}
            onModalOpenChange={setLiveModalOpen}
          />
        )}
        {activeTab === "vod" && <VodTab state={state} onRefreshState={() => void refetch()} />}
        {activeTab === "patreon" && (
          <PatreonTab state={state} onRefreshState={() => void refetch()} />
        )}
        {activeTab === "library" && (
          <LibraryTab
            state={state}
            isActive={activeTab === "library"}
            libraryVersion={libraryVersion}
            onRefreshState={() => void refetch()}
          />
        )}
        {activeTab === "watchlist" && (
          <WatchlistTab
            state={state}
            isActive={() => activeTab === "watchlist"}
            isBlocked={() => liveModalOpen || Boolean(confirmState?.open)}
          />
        )}
        {activeTab === "settings" && (
          <SettingsTab
            state={state}
            onThemeModeChange={updateMode}
            onSafeRestart={requestSafeRestart}
            onSafeShutdown={() => void executeShutdown(false)}
            onRefreshState={() => void refetch()}
          />
        )}
      </main>

      <ConfirmDialog state={confirmState} onClose={() => setConfirmState(null)} />
    </div>
  );
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <DashboardShell />
      </ToastProvider>
    </QueryClientProvider>
  );
}
