// 역할: 볼 영상 스트리머·폴더 필터 칩 및 드래그 이동 타깃 컴포넌트

import React, { useState } from "react";
import { AppIcon, AppIcons } from "@/shared/components/ui";
import { DEFAULT_ACCENT_COLOR } from "@/shared/constants/palette";
import { cn } from "@/shared/utils/cn";
import type { WatchlistFolder } from "./watchlistHelpers";

export function WatchlistChips({
  totalCount,
  streamerList,
  streamerCounts,
  unassignedStreamerCount,
  activeStreamer,
  onSelectStreamer,
  onAddStreamer,
  onRenameStreamer,
  onDeleteStreamer,
  onDropItemToStreamer,
  folders,
  folderCounts,
  unassignedFolderCount,
  activeFolder,
  onSelectFolder,
  onNewFolder,
  onEditFolder,
  onDeleteFolder,
  onDropItemToFolder,
}: {
  totalCount: number;
  streamerList: string[];
  streamerCounts: Record<string, number>;
  unassignedStreamerCount: number;
  activeStreamer: string;
  onSelectStreamer: (s: string) => void;
  onAddStreamer: () => void;
  onRenameStreamer: (name: string) => void;
  onDeleteStreamer: (name: string) => void;
  onDropItemToStreamer: (itemId: string, streamer: string) => void;
  folders: WatchlistFolder[];
  folderCounts: Record<string, number>;
  unassignedFolderCount: number;
  activeFolder: string;
  onSelectFolder: (id: string) => void;
  onNewFolder: () => void;
  onEditFolder: (f: WatchlistFolder) => void;
  onDeleteFolder: (f: WatchlistFolder) => void;
  onDropItemToFolder: (itemId: string, folderId: string) => void;
}) {
  const [dragTarget, setDragTarget] = useState<string | null>(null);

  const handleDragOver = (key: string, e: React.DragEvent) => {
    if (!e.dataTransfer.types.includes("text/plain")) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    if (dragTarget !== key) setDragTarget(key);
  };

  return (
    <div className="flex flex-col gap-2">
      {/* Streamer filter chips */}
      <div className="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          onClick={() => onSelectStreamer("all")}
          className={cn(
            "px-3.5 py-2 sm:px-3 sm:py-1.5 rounded-[var(--radius-sm)] text-[13px] sm:text-[12px] font-semibold transition-colors cursor-pointer inline-flex items-center gap-1.5",
            activeStreamer === "all"
              ? "bg-[var(--accent)] text-[var(--accent-on)]"
              : "bg-[var(--bg-surface)] text-[var(--text-secondary)] shadow-[var(--shadow-subtle)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]",
          )}
        >
          <span>전체</span>
          <span className="tabular text-[11px] opacity-80">{totalCount}</span>
        </button>

        {streamerList.map((s) => {
          const dropKey = `s:${s}`;
          const isSel = activeStreamer === s;
          return (
            <div
              key={s}
              onDragOver={(e) => handleDragOver(dropKey, e)}
              onDragLeave={() => setDragTarget(null)}
              onDrop={(e) => {
                e.preventDefault();
                setDragTarget(null);
                const id = e.dataTransfer.getData("text/plain");
                if (id) onDropItemToStreamer(id, s);
              }}
              className={cn(
                "group inline-flex items-center rounded-[var(--radius-sm)] text-[13px] sm:text-[12px] font-semibold transition-all",
                isSel
                  ? "bg-[var(--accent)] text-[var(--accent-on)]"
                  : "bg-[var(--bg-surface)] text-[var(--text-secondary)] shadow-[var(--shadow-subtle)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]",
                dragTarget === dropKey && "bg-[var(--accent)] text-[var(--accent-on)] scale-[1.03]",
              )}
            >
              <button
                type="button"
                onClick={() => onSelectStreamer(s)}
                className="pl-3.5 pr-2 py-2 sm:pl-3 sm:pr-2 sm:py-1.5 inline-flex items-center gap-1.5 cursor-pointer"
              >
                <span>{s}</span>
                <span className="tabular text-[11px] opacity-80">{streamerCounts[s] ?? 0}</span>
              </button>
              <span className="hidden group-hover:inline-flex group-focus-within:inline-flex items-center pr-1.5 gap-0.5">
                <button
                  type="button"
                  title="이름 수정"
                  aria-label="이름 수정"
                  onClick={() => onRenameStreamer(s)}
                  className={cn(
                    "p-1.5 sm:p-1 rounded-[var(--radius-xs)] cursor-pointer",
                    isSel ? "hover:bg-[var(--accent-on)]/15" : "hover:bg-[var(--bg-inset)]",
                  )}
                >
                  <AppIcon icon={AppIcons.edit} className="w-3.5 h-3.5 sm:w-3 sm:h-3" />
                </button>
                <button
                  type="button"
                  title="스트리머 제거"
                  aria-label="스트리머 제거"
                  onClick={() => onDeleteStreamer(s)}
                  className={cn(
                    "p-1.5 sm:p-1 rounded-[var(--radius-xs)] cursor-pointer",
                    isSel ? "hover:bg-[var(--accent-on)]/15" : "hover:text-[var(--status-red-text)]",
                  )}
                >
                  <AppIcon icon={AppIcons.close} className="w-3.5 h-3.5 sm:w-3 sm:h-3" />
                </button>
              </span>
            </div>
          );
        })}

        {unassignedStreamerCount > 0 && (
          <button
            type="button"
            onDragOver={(e) => handleDragOver("s:__none__", e)}
            onDragLeave={() => setDragTarget(null)}
            onDrop={(e) => {
              e.preventDefault();
              setDragTarget(null);
              const id = e.dataTransfer.getData("text/plain");
              if (id) onDropItemToStreamer(id, "");
            }}
            onClick={() => onSelectStreamer("__none__")}
            className={cn(
              "px-3.5 py-2 sm:px-3 sm:py-1.5 rounded-[var(--radius-sm)] text-[13px] sm:text-[12px] font-semibold transition-colors cursor-pointer inline-flex items-center gap-1.5",
              activeStreamer === "__none__"
                ? "bg-[var(--accent)] text-[var(--accent-on)]"
                : "bg-[var(--bg-surface)] text-[var(--text-tertiary)] shadow-[var(--shadow-subtle)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]",
              dragTarget === "s:__none__" && "bg-[var(--accent)] text-[var(--accent-on)] scale-[1.03]",
            )}
          >
            <span>미지정</span>
            <span className="tabular text-[11px] opacity-80">{unassignedStreamerCount}</span>
          </button>
        )}

        <button
          type="button"
          onClick={onAddStreamer}
          className="px-3.5 py-2 sm:px-3 sm:py-1.5 rounded-[var(--radius-sm)] text-[13px] sm:text-[12px] font-semibold bg-[var(--bg-inset)] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)] transition-colors cursor-pointer inline-flex items-center gap-1"
        >
          <AppIcon icon={AppIcons.add} className="w-3.5 h-3.5 sm:w-3 sm:h-3" />
          추가
        </button>
      </div>

      {/* Folder filter chips */}
      {folders.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => onSelectFolder("all")}
            className={cn(
              "px-3.5 py-2 sm:px-3 sm:py-1.5 rounded-[var(--radius-sm)] text-[12.5px] sm:text-[11.5px] font-semibold transition-colors cursor-pointer",
              activeFolder === "all"
                ? "bg-[var(--accent)] text-[var(--accent-on)]"
                : "bg-[var(--bg-inset)] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]",
            )}
          >
            전체 폴더
          </button>
          <button
            type="button"
            onDragOver={(e) => handleDragOver("f:__none__", e)}
            onDragLeave={() => setDragTarget(null)}
            onDrop={(e) => {
              e.preventDefault();
              setDragTarget(null);
              const id = e.dataTransfer.getData("text/plain");
              if (id) onDropItemToFolder(id, "");
            }}
            onClick={() => onSelectFolder("__none__")}
            className={cn(
              "px-3.5 py-2 sm:px-3 sm:py-1.5 rounded-[var(--radius-sm)] text-[12.5px] sm:text-[11.5px] font-semibold transition-colors cursor-pointer inline-flex items-center gap-1.5",
              activeFolder === "__none__"
                ? "bg-[var(--accent)] text-[var(--accent-on)]"
                : "bg-[var(--bg-inset)] text-[var(--text-tertiary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]",
              dragTarget === "f:__none__" && "bg-[var(--accent)] text-[var(--accent-on)] scale-[1.03]",
            )}
          >
            <span>미분류</span>
            <span className="tabular text-[11px] opacity-80">{unassignedFolderCount}</span>
          </button>

          {folders.map((f) => {
            const dropKey = `f:${f.id}`;
            const isSel = activeFolder === f.id;
            return (
              <div
                key={f.id}
                onDragOver={(e) => handleDragOver(dropKey, e)}
                onDragLeave={() => setDragTarget(null)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragTarget(null);
                  const id = e.dataTransfer.getData("text/plain");
                  if (id) onDropItemToFolder(id, f.id);
                }}
                className={cn(
                  "group inline-flex items-center rounded-[var(--radius-sm)] text-[12.5px] sm:text-[11.5px] font-semibold transition-all",
                  isSel
                    ? "bg-[var(--accent)] text-[var(--accent-on)]"
                    : "bg-[var(--bg-inset)] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]",
                  dragTarget === dropKey && "bg-[var(--accent)] text-[var(--accent-on)] scale-[1.03]",
                )}
              >
                <button
                  type="button"
                  onClick={() => onSelectFolder(f.id)}
                  className="pl-3.5 pr-2 py-2 sm:pl-3 sm:pr-2 sm:py-1.5 inline-flex items-center gap-1.5 cursor-pointer"
                >
                  <span
                    className="w-2 h-2 rounded-full shrink-0"
                    style={{ backgroundColor: f.color || DEFAULT_ACCENT_COLOR }}
                  />
                  <span>{f.name}</span>
                  <span className="tabular text-[11px] opacity-80">{folderCounts[f.id] ?? 0}</span>
                </button>
                <span className="hidden group-hover:inline-flex group-focus-within:inline-flex items-center pr-1.5 gap-0.5">
                  <button
                    type="button"
                    title="폴더 수정"
                    aria-label="폴더 수정"
                    onClick={() => onEditFolder(f)}
                    className={cn(
                      "p-1.5 sm:p-1 rounded-[var(--radius-xs)] cursor-pointer",
                      isSel ? "hover:bg-[var(--accent-on)]/15" : "hover:bg-[var(--bg-surface)]",
                    )}
                  >
                    <AppIcon icon={AppIcons.edit} className="w-3.5 h-3.5 sm:w-3 sm:h-3" />
                  </button>
                  <button
                    type="button"
                    title="폴더 삭제"
                    aria-label="폴더 삭제"
                    onClick={() => onDeleteFolder(f)}
                    className={cn(
                      "p-1.5 sm:p-1 rounded-[var(--radius-xs)] cursor-pointer",
                      isSel ? "hover:bg-[var(--accent-on)]/15" : "hover:text-[var(--status-red-text)]",
                    )}
                  >
                    <AppIcon icon={AppIcons.close} className="w-3.5 h-3.5 sm:w-3 sm:h-3" />
                  </button>
                </span>
              </div>
            );
          })}

          <button
            type="button"
            onClick={onNewFolder}
            className="px-3.5 py-2 sm:px-3 sm:py-1.5 rounded-[var(--radius-sm)] text-[12.5px] sm:text-[11.5px] font-semibold bg-[var(--bg-inset)] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)] transition-colors cursor-pointer"
          >
            + 새 폴더
          </button>
        </div>
      )}
    </div>
  );
}
