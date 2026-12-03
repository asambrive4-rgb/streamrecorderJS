import { useCallback, useEffect, useRef, useState } from "react";
import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "@/shared/api/client";
import { ConfirmDialog, type ConfirmDialogState } from "@/shared/components/ui/Modal";
import { ToastProvider, useToast } from "@/shared/components/ui/ToastProvider";
import type { WatchlistItem, WatchlistState } from "@/shared/components/watchlist/watchlistHelpers";
import { WatchlistView } from "@/shared/components/watchlist/WatchlistView";
import { buildTabHash, readTabFromHash } from "@/shared/hooks/useHashTab";
import { useSSE } from "@/shared/hooks/useSSE";
import { formatBytes } from "@/shared/utils/format";
import { MediaTopbar } from "./components/MediaTopbar";
import { ArchiveView } from "./features/archive/ArchiveView";
import { PlayerOverlay } from "./features/player/PlayerOverlay";
import type { MediaLibraryData, MediaPrefs, MediaTab, MediaVideoItem } from "./types";

const VALID_MEDIA_TABS = ["archive", "watchlist"] as const;

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      refetchOnWindowFocus: false,
    },
  },
});

function MediaShell() {
  const { showToast } = useToast();
  const qc = useQueryClient();

  const [activeTab, setActiveTab] = useState<MediaTab>(() =>
    readTabFromHash(VALID_MEDIA_TABS, "archive"),
  );
  const [selectedStreamer, setSelectedStreamer] = useState("all");
  const [rawSearch, setRawSearch] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [sortOrder, setSortOrder] = useState<"newest" | "oldest">("newest");
  const [activeVideo, setActiveVideo] = useState<MediaVideoItem | null>(null);
  const [watchlistState, setWatchlistState] = useState<WatchlistState | null>(null);
  const [confirmState, setConfirmState] = useState<ConfirmDialogState | null>(null);

  const returnScrollRef = useRef(0);
  const libRefreshTimerRef = useRef<number | null>(null);

  useEffect(() => {
    const t = window.setTimeout(() => setSearchQuery(rawSearch), 150);
    return () => window.clearTimeout(t);
  }, [rawSearch]);

  const { data: libraryData, isFetching, refetch } = useQuery({
    queryKey: ["media-library"],
    queryFn: ({ signal }) => apiRequest<MediaLibraryData>("/api/library", { signal }),
  });

  const handleSseEvent = useCallback(
    (etype: string, payload: any) => {
      if (etype === "watchlist_snapshot" || etype === "watchlist_update") {
        setWatchlistState(payload);
        return;
      }
      if (etype === "library_changed") {
        if (libRefreshTimerRef.current) window.clearTimeout(libRefreshTimerRef.current);
        libRefreshTimerRef.current = window.setTimeout(() => {
          void qc.invalidateQueries({ queryKey: ["media-library"] });
        }, 400);
      }
    },
    [qc],
  );

  useSSE({
    url: "/api/events",
    events: ["watchlist_snapshot", "watchlist_update", "library_changed"],
    onEvent: handleSseEvent,
  });

  // Coordinate History API for tabs & player overlay
  useEffect(() => {
    const onPopstate = (e: PopStateEvent) => {
      const st = (e.state || {}) as { mediaPlayerOpen?: boolean; mediaTab?: MediaTab };
      if (!st.mediaPlayerOpen && activeVideo) {
        setActiveVideo(null);
        document.body.style.overflow = "";
        window.scrollTo(0, returnScrollRef.current);
      }
      if (!st.mediaPlayerOpen) {
        setActiveTab(readTabFromHash(VALID_MEDIA_TABS, "archive"));
      }
    };
    window.addEventListener("popstate", onPopstate);
    return () => window.removeEventListener("popstate", onPopstate);
  }, [activeVideo]);

  const switchTab = (next: MediaTab) => {
    if (activeVideo) {
      setActiveVideo(null);
      document.body.style.overflow = "";
    }
    setActiveTab(next);
    const hash = buildTabHash(next);
    if (hash && window.location.hash !== hash) {
      window.history.pushState({ mediaTab: next }, "", hash);
    }
  };

  const openVideoPlayer = (video: MediaVideoItem) => {
    returnScrollRef.current = window.scrollY;
    document.body.style.overflow = "hidden";
    setActiveVideo(video);
    window.history.pushState(
      { mediaTab: activeTab, mediaPlayerOpen: true, videoId: video.id },
      "",
      window.location.hash || buildTabHash(activeTab),
    );
  };

  const closeVideoPlayer = () => {
    setActiveVideo(null);
    document.body.style.overflow = "";
    if (window.history.state?.mediaPlayerOpen) {
      window.history.back();
    } else {
      window.scrollTo(0, returnScrollRef.current);
    }
  };

  const handleDeleteVideo = (video: MediaVideoItem) => {
    setConfirmState({
      open: true,
      title: "영상 삭제",
      message: `${video.filename} (${formatBytes(video.size_bytes)}) 파일을 삭제할까요?`,
      confirmLabel: "삭제",
      danger: true,
      onConfirm: () => {
        if (activeVideo?.id === video.id) closeVideoPlayer();
        const prevData = qc.getQueryData<MediaLibraryData>(["media-library"]);
        qc.setQueryData<MediaLibraryData>(["media-library"], (prev) => {
          if (!prev) return prev;
          const videos = prev.videos.filter((v) => v.id !== video.id);
          const counts = new Map<string, number>();
          videos.forEach((v) => counts.set(v.streamer_id, (counts.get(v.streamer_id) ?? 0) + 1));
          return {
            ...prev,
            videos,
            total_videos: videos.length,
            total_bytes: videos.reduce((s, v) => s + (v.size_bytes || 0), 0),
            streamers: prev.streamers
              .map((s) => ({ ...s, count: counts.get(s.id) ?? 0 }))
              .filter((s) => s.count > 0),
          };
        });
        void apiRequest("/api/delete", { method: "POST", body: { id: video.id } })
          .then(() => {
            showToast(`삭제됨: ${video.filename}`, "ok");
            void qc.invalidateQueries({ queryKey: ["media-library"] });
          })
          .catch((err: any) => {
            if (prevData) qc.setQueryData(["media-library"], prevData);
            showToast(err?.message || "삭제 실패", "err");
          });
      },
    });
  };

  const handleWatchlistOpenLocal = async (item: WatchlistItem) => {
    try {
      const res = await apiRequest<{
        streamable: boolean;
        video?: MediaVideoItem;
        reason?: string;
      }>("/api/watchlist/resolve-media", {
        method: "POST",
        body: { path: item.url },
      });
      if (res.streamable && res.video) {
        qc.setQueryData<MediaLibraryData>(["media-library"], (prev) => {
          if (!prev) return prev;
          const exists = prev.videos.some((v) => v.id === res.video!.id);
          return exists ? prev : { ...prev, videos: [res.video!, ...prev.videos] };
        });
        openVideoPlayer(res.video);
        return;
      }
      await apiRequest("/api/watchlist/open-local", {
        method: "POST",
        body: { path: item.url },
      });
    } catch (err: any) {
      showToast(err?.message || "로컬 영상을 열 수 없습니다.", "warn");
    }
  };

  return (
    <div className="min-h-screen flex flex-col">
      <MediaTopbar
        activeTab={activeTab}
        onSelectTab={switchTab}
        totalVideos={libraryData?.total_videos ?? 0}
        totalBytes={libraryData?.total_bytes ?? 0}
        searchQuery={rawSearch}
        onSearchChange={setRawSearch}
        sortOrder={sortOrder}
        onSortChange={setSortOrder}
        isRefreshing={isFetching}
        onRefresh={() => void refetch()}
      />

      <main className="max-w-[1380px] w-full mx-auto px-3 sm:px-4 py-3.5 flex-1">
        {activeTab === "archive" ? (
          <ArchiveView
            streamers={libraryData?.streamers ?? []}
            videos={libraryData?.videos ?? []}
            selectedStreamer={selectedStreamer}
            onSelectStreamer={setSelectedStreamer}
            searchQuery={searchQuery}
            sortOrder={sortOrder}
            onOpenVideo={openVideoPlayer}
            onDeleteVideo={handleDeleteVideo}
          />
        ) : (
          <WatchlistView
            externalState={watchlistState}
            extraStreamers={(libraryData?.streamers ?? []).map((s) => s.name || s.id)}
            isActive={() => activeTab === "watchlist" && !activeVideo}
            isBlocked={() => Boolean(activeVideo) || Boolean(confirmState?.open)}
            onOpenLocal={handleWatchlistOpenLocal}
          />
        )}
      </main>

      <PlayerOverlay
        videoItem={activeVideo}
        prefs={libraryData?.prefs ?? { playbackRate: 1.0, volume: 1.0 }}
        onClose={closeVideoPlayer}
        onDeleteVideo={handleDeleteVideo}
        onPrefsUpdated={(nextPrefs: MediaPrefs) =>
          qc.setQueryData<MediaLibraryData>(["media-library"], (prev) =>
            prev ? { ...prev, prefs: nextPrefs } : prev,
          )
        }
        onProgressUpdated={(vid, pos, dur) =>
          qc.setQueryData<MediaLibraryData>(["media-library"], (prev) => {
            if (!prev) return prev;
            const nowSec = Date.now() / 1000;
            return {
              ...prev,
              videos: prev.videos.map((v) =>
                v.id === vid
                  ? { ...v, position: pos, updated_at: nowSec, ...(dur ? { duration: dur } : {}) }
                  : v,
              ),
            };
          })
        }
      />

      <ConfirmDialog state={confirmState} onClose={() => setConfirmState(null)} />
    </div>
  );
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <MediaShell />
      </ToastProvider>
    </QueryClientProvider>
  );
}
