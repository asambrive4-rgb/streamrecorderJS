import React, { useState } from "react";
import { Copy, ExternalLink, GripVertical, Pencil, RefreshCw, Trash2 } from "lucide-react";
import { cn } from "@/shared/utils/cn";
import {
  formatWlDate,
  hashChannelColor,
  PLATFORM_META,
  type WatchlistFolder,
  type WatchlistItem,
  type WatchlistViewMode,
} from "./watchlistHelpers";

export function WatchlistCard({
  item,
  folder,
  viewMode,
  allowReorder,
  refetching,
  onOpen,
  onFilterChannel,
  onFilterPlatform,
  onFilterFolder,
  onRefetch,
  onEdit,
  onCopy,
  onDelete,
  onReorder,
}: {
  item: WatchlistItem;
  folder?: WatchlistFolder;
  viewMode: WatchlistViewMode;
  allowReorder: boolean;
  refetching: boolean;
  onOpen: (item: WatchlistItem) => void;
  onFilterChannel: (channel: string) => void;
  onFilterPlatform: (platform: string) => void;
  onFilterFolder: (folderId: string) => void;
  onRefetch: (item: WatchlistItem) => void;
  onEdit: (item: WatchlistItem) => void;
  onCopy: (item: WatchlistItem) => void;
  onDelete: (item: WatchlistItem) => void;
  onReorder: (sourceId: string, targetId: string, insertBefore: boolean) => void;
}) {
  const [dragPos, setDragPos] = useState<"top" | "bottom" | null>(null);
  const [imgFailed, setImgFailed] = useState(false);

  const pMeta = PLATFORM_META[item.platform] ?? PLATFORM_META.other;
  const chColor = item.channel ? hashChannelColor(item.channel) : "#6B8EF2";

  const handleDragStart = (e: React.DragEvent) => {
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", item.id);
  };

  const handleDragOver = (e: React.DragEvent) => {
    if (!allowReorder || !e.dataTransfer.types.includes("text/plain")) return;
    e.preventDefault();
    const rect = e.currentTarget.getBoundingClientRect();
    const isTop = e.clientY - rect.top < rect.height / 2;
    setDragPos(isTop ? "top" : "bottom");
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    const pos = dragPos;
    setDragPos(null);
    if (!allowReorder) return;
    const sourceId = e.dataTransfer.getData("text/plain");
    if (sourceId && sourceId !== item.id) {
      onReorder(sourceId, item.id, pos !== "bottom");
    }
  };

  return (
    <article
      draggable
      onDragStart={handleDragStart}
      onDragOver={handleDragOver}
      onDragLeave={() => setDragPos(null)}
      onDrop={handleDrop}
      className={cn(
        "relative rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)] transition-colors",
        viewMode === "list"
          ? "flex items-center gap-3 p-2.5"
          : "flex flex-col overflow-hidden",
        dragPos === "top" && "border-t-2 border-t-[var(--accent)]",
        dragPos === "bottom" && "border-b-2 border-b-[var(--accent)]",
      )}
    >
      {viewMode === "list" && allowReorder && (
        <span
          title="드래그하여 순서 변경"
          className="hidden sm:inline-flex text-[var(--text-tertiary)] cursor-grab active:cursor-grabbing shrink-0"
        >
          <GripVertical className="w-4 h-4" />
        </span>
      )}

      {/* Thumbnail */}
      <button
        type="button"
        onClick={() => onOpen(item)}
        className={cn(
          "relative overflow-hidden bg-[var(--bg-inset)] shrink-0 cursor-pointer group",
          viewMode === "list"
            ? "w-[132px] h-[74px] rounded-[var(--radius-sm)] border border-[var(--border)]"
            : "w-full aspect-video border-b border-[var(--border)]",
        )}
      >
        {item.thumbnail && !imgFailed ? (
          <img
            src={item.thumbnail}
            alt=""
            loading="lazy"
            onError={() => setImgFailed(true)}
            className="w-full h-full object-cover group-hover:scale-[1.02] transition-transform duration-150"
          />
        ) : (
          <div className="w-full h-full flex items-center justify-center text-[11px] font-bold text-[var(--text-tertiary)] px-2 text-center">
            {pMeta.label}
          </div>
        )}
        {item.isPlaylist && (
          <span className="absolute right-1.5 bottom-1.5 px-1.5 py-0.5 rounded bg-black/75 text-white text-[10px] font-semibold">
            {item.platform === "patreon" ? "컬렉션" : "목록"}
          </span>
        )}
      </button>

      {/* Content */}
      <div className={cn("flex-1 min-w-0 flex flex-col gap-1", viewMode === "grid" && "p-3")}>
        <div className="flex flex-wrap items-center gap-1.5 text-[11.5px]">
          {item.channel ? (
            <button
              type="button"
              onClick={() => onFilterChannel(item.channel)}
              className="inline-flex items-center gap-1 font-semibold text-[var(--text-primary)] hover:text-[var(--accent-text)] cursor-pointer"
            >
              <span
                className="w-4 h-4 rounded-full inline-flex items-center justify-center text-[10px] font-bold text-white shrink-0"
                style={{ backgroundColor: chColor }}
              >
                {item.channel.charAt(0).toUpperCase()}
              </span>
              <span className="truncate max-w-[120px]">{item.channel}</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={() => onEdit(item)}
              className="text-[11px] text-[var(--text-tertiary)] hover:text-[var(--accent-text)] cursor-pointer"
            >
              + 스트리머 지정
            </button>
          )}

          <button
            type="button"
            onClick={() => onFilterPlatform(item.platform)}
            className={cn("px-1.5 py-0.5 rounded text-[10.5px] font-semibold cursor-pointer", pMeta.badgeClass)}
          >
            {pMeta.label}
          </button>

          {folder && (
            <button
              type="button"
              onClick={() => onFilterFolder(folder.id)}
              className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-[var(--bg-inset)] border border-[var(--border)] text-[10.5px] text-[var(--text-secondary)] hover:border-[var(--border-strong)] cursor-pointer"
            >
              <span
                className="w-1.5 h-1.5 rounded-full"
                style={{ backgroundColor: folder.color }}
              />
              <span>{folder.name}</span>
            </button>
          )}

          <span className="text-[var(--text-tertiary)] tabular ml-auto">
            {formatWlDate(item.createdAt)}
          </span>
        </div>

        <button
          type="button"
          onClick={() => onOpen(item)}
          title={item.title}
          className="text-left font-semibold text-[13.5px] text-[var(--text-primary)] hover:text-[var(--accent-text)] line-clamp-2 leading-snug cursor-pointer"
        >
          {item.title || item.url}
        </button>

        {item.memo && (
          <p className="text-[12px] text-[var(--text-secondary)] truncate m-0">
            {item.memo}
          </p>
        )}

        {/* Actions */}
        <div
          className={cn(
            "flex items-center gap-1 pt-1",
            viewMode === "grid" ? "mt-auto justify-end border-t border-[var(--border)] pt-2" : "",
          )}
        >
          {!item.isLocal && (
            <button
              type="button"
              title="정보 다시 불러오기"
              aria-label="정보 다시 불러오기"
              disabled={refetching}
              onClick={() => onRefetch(item)}
              className="h-10 w-10 sm:h-8 sm:w-8 inline-flex items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)] cursor-pointer"
            >
              <RefreshCw className={`w-4 h-4 sm:w-3.5 sm:h-3.5 ${refetching ? "animate-spin" : ""}`} />
            </button>
          )}
          <button
            type="button"
            title="편집"
            aria-label="편집"
            onClick={() => onEdit(item)}
            className="h-10 w-10 sm:h-8 sm:w-8 inline-flex items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)] cursor-pointer"
          >
            <Pencil className="w-4 h-4 sm:w-3.5 sm:h-3.5" />
          </button>
          <button
            type="button"
            title="주소 복사"
            aria-label="주소 복사"
            onClick={() => onCopy(item)}
            className="h-10 sm:h-8 px-3 sm:px-2.5 inline-flex items-center gap-1 rounded-[var(--radius-sm)] text-[13px] sm:text-[12px] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)] cursor-pointer"
          >
            <Copy className="w-3.5 h-3.5 sm:w-3 sm:h-3" />
            복사
          </button>
          <button
            type="button"
            title="삭제"
            aria-label="삭제"
            onClick={() => onDelete(item)}
            className="h-10 w-10 sm:h-8 sm:w-8 inline-flex items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--status-red-tint)] hover:text-[var(--status-red-text)] cursor-pointer"
          >
            <Trash2 className="w-4 h-4 sm:w-3.5 sm:h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => onOpen(item)}
            className="ml-auto h-10 sm:h-8 px-3.5 sm:px-2.5 inline-flex items-center gap-1 rounded-[var(--radius-sm)] bg-[var(--accent-tint)] text-[var(--accent-text)] hover:bg-[var(--accent)] hover:text-white text-[13px] sm:text-[12px] font-semibold transition-colors cursor-pointer"
          >
            <ExternalLink className="w-3.5 h-3.5 sm:w-3 sm:h-3" />
            열기
          </button>
        </div>
      </div>
    </article>
  );
}
