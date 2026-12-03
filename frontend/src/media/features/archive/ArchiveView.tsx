import { useMemo, useState } from "react";
import { Clock, Trash2 } from "lucide-react";
import { cn } from "@/shared/utils/cn";
import { formatBytes, formatDuration, formatTimeAgo } from "@/shared/utils/format";
import type { MediaStreamerChip, MediaVideoItem } from "@/media/types";

function VideoCard({
  video: v,
  onOpenVideo,
  onDeleteVideo,
  recentLabel,
}: {
  video: MediaVideoItem;
  onOpenVideo: (video: MediaVideoItem) => void;
  onDeleteVideo: (video: MediaVideoItem) => void;
  recentLabel?: string;
}) {
  const dur = Number(v.duration || 0);
  const pos = Number(v.position || 0);
  const showResume = pos >= 3 && (!dur || pos < dur - 5);
  const pct = dur > 0 ? Math.min(100, Math.max(0, (pos / dur) * 100)) : 0;

  return (
    <article className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-surface)] overflow-hidden hover:border-[var(--border-strong)] transition-colors flex flex-col">
      <button
        type="button"
        onClick={() => onOpenVideo(v)}
        className="relative w-full aspect-video bg-black overflow-hidden cursor-pointer group block text-left"
      >
        <img
          src={v.thumb_url}
          alt=""
          loading="lazy"
          className="w-full h-full object-cover group-hover:scale-[1.02] transition-transform duration-150"
        />
        {recentLabel && (
          <span className="absolute left-1.5 top-1.5 px-1.5 py-0.5 rounded bg-black/75 text-white text-[10.5px] font-semibold tabular">
            {recentLabel}
          </span>
        )}
        {dur > 0 && (
          <span className="absolute right-1.5 bottom-1.5 px-1.5 py-0.5 rounded bg-black/80 text-white mono text-[11px] font-semibold tabular">
            {formatDuration(dur)}
          </span>
        )}
        {showResume && (
          <span className="absolute left-1.5 bottom-1.5 px-1.5 py-0.5 rounded bg-[var(--accent)] text-white text-[10.5px] font-bold tabular">
            {formatDuration(pos)} 이어보기
          </span>
        )}
        {pct > 0 && (
          <div className="absolute left-0 right-0 bottom-0 h-[3px] bg-white/20">
            <div className="h-full bg-[var(--accent)]" style={{ width: `${pct}%` }} />
          </div>
        )}
      </button>

      <div className="p-2.5 flex flex-col gap-1.5 flex-1">
        <button
          type="button"
          onClick={() => onOpenVideo(v)}
          className="text-left font-semibold text-[13px] text-[var(--text-primary)] hover:text-[var(--accent-text)] line-clamp-2 leading-snug cursor-pointer"
        >
          {v.title || v.filename}
        </button>
        <div className="mt-auto flex items-center justify-between gap-2 text-[11.5px] text-[var(--text-tertiary)]">
          <span className="truncate">
            {v.streamer_name || v.streamer_id}
            {v.date ? ` · ${v.date}` : ""}
          </span>
          <div className="flex items-center gap-2 shrink-0 tabular">
            <span>{formatBytes(v.size_bytes)}</span>
            <button
              type="button"
              onClick={() => onDeleteVideo(v)}
              title="영상 삭제"
              aria-label="영상 삭제"
              className="inline-flex items-center justify-center min-w-[40px] min-h-[40px] sm:min-w-[32px] sm:min-h-[32px] -mr-1.5 -my-1.5 sm:-mr-1 sm:-my-1 rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--status-red-tint)] hover:text-[var(--status-red-text)] active:bg-[var(--status-red-tint)] active:text-[var(--status-red-text)] cursor-pointer transition-colors"
            >
              <Trash2 className="w-[18px] h-[18px] sm:w-4 sm:h-4" />
            </button>
          </div>
        </div>
      </div>
    </article>
  );
}

export function ArchiveView({
  streamers,
  videos,
  selectedStreamer,
  onSelectStreamer,
  searchQuery,
  sortOrder,
  onOpenVideo,
  onDeleteVideo,
}: {
  streamers: MediaStreamerChip[];
  videos: MediaVideoItem[];
  selectedStreamer: string;
  onSelectStreamer: (id: string) => void;
  searchQuery: string;
  sortOrder: "newest" | "oldest";
  onOpenVideo: (video: MediaVideoItem) => void;
  onDeleteVideo: (video: MediaVideoItem) => void;
}) {
  const [failedAvatars, setFailedAvatars] = useState<Record<string, boolean>>({});

  const recentVideo = useMemo(() => {
    if (searchQuery.trim()) return null;
    let latest: MediaVideoItem | null = null;
    for (const v of videos) {
      const upd = Number(v.updated_at || 0);
      if (upd <= 0) continue;
      if (
        !latest ||
        upd > Number(latest.updated_at || 0) ||
        (upd === Number(latest.updated_at || 0) && (v.sort_ts || 0) > (latest.sort_ts || 0))
      ) {
        latest = v;
      }
    }
    return latest;
  }, [videos, searchQuery]);

  const filtered = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = videos.filter((v) => {
      if (selectedStreamer !== "all" && v.streamer_id !== selectedStreamer) return false;
      if (q) {
        const hay = `${v.title || ""} ${v.filename || ""} ${v.date || ""} ${v.streamer_name || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    if (sortOrder === "oldest") {
      return [...list].sort((a, b) => (a.sort_ts || 0) - (b.sort_ts || 0));
    }
    return list;
  }, [videos, selectedStreamer, searchQuery, sortOrder]);

  return (
    <div className="flex flex-col gap-3">
      {/* Recently Played Row (separate top shelf, single latest video) */}
      {recentVideo && (
        <section
          aria-label="최근 재생한 영상"
          className="flex flex-col gap-2 pb-3.5 border-b border-[var(--border)]"
        >
          <div className="flex items-center gap-1.5 min-w-0">
            <Clock className="w-3.5 h-3.5 text-[var(--accent-text)] shrink-0" />
            <h2 className="m-0 text-[13.5px] font-bold text-[var(--text-primary)] tracking-tight">
              최근 재생한 영상
            </h2>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3.5">
            <VideoCard
              key={`recent-${recentVideo.id}`}
              video={recentVideo}
              onOpenVideo={onOpenVideo}
              onDeleteVideo={onDeleteVideo}
              recentLabel={formatTimeAgo(recentVideo.updated_at)}
            />
          </div>
        </section>
      )}

      {/* Streamer filter chips */}
      <div className="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          onClick={() => onSelectStreamer("all")}
          className={cn(
            "px-3.5 py-2 sm:px-3 sm:py-1 rounded-full text-[13px] sm:text-[12px] font-semibold border cursor-pointer transition-colors",
            selectedStreamer === "all"
              ? "bg-[var(--accent-tint)] border-[var(--accent)] text-[var(--accent-text)]"
              : "bg-[var(--bg-surface)] border-[var(--border)] text-[var(--text-secondary)] hover:border-[var(--border-strong)]",
          )}
        >
          전체 <span className="tabular opacity-75">{videos.length}</span>
        </button>

        {streamers.map((s) => (
          <button
            key={s.id}
            type="button"
            onClick={() => onSelectStreamer(s.id)}
            className={cn(
              "px-3 py-2 sm:px-2.5 sm:py-1 rounded-full text-[13px] sm:text-[12px] font-semibold border cursor-pointer transition-colors inline-flex items-center gap-1.5",
              selectedStreamer === s.id
                ? "bg-[var(--accent-tint)] border-[var(--accent)] text-[var(--accent-text)]"
                : "bg-[var(--bg-surface)] border-[var(--border)] text-[var(--text-secondary)] hover:border-[var(--border-strong)]",
            )}
          >
            {s.avatar_url && !failedAvatars[s.id] && (
              <img
                src={s.avatar_url}
                alt=""
                onError={() => setFailedAvatars((p) => ({ ...p, [s.id]: true }))}
                className="w-4 h-4 rounded-full object-cover shrink-0"
              />
            )}
            <span>{s.name || s.id}</span>
            <span className="tabular text-[11px] opacity-75">{s.count}</span>
          </button>
        ))}
      </div>

      {/* Video Grid */}
      {filtered.length === 0 ? (
        <div className="rounded-[var(--radius-lg)] border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] py-14 px-4 text-center">
          <p className="text-[14.5px] font-semibold text-[var(--text-secondary)] m-0">
            재생 가능한 MP4 영상이 없습니다
          </p>
          <p className="text-[12px] text-[var(--text-tertiary)] mt-1.5 m-0">
            녹화 후 MP4 변환이 완료되거나 VOD 복구로 내려받은 영상이 자동으로 표시됩니다.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3.5">
          {filtered.map((v) => (
            <VideoCard
              key={v.id}
              video={v}
              onOpenVideo={onOpenVideo}
              onDeleteVideo={onDeleteVideo}
            />
          ))}
        </div>
      )}
    </div>
  );
}
