// 역할: 볼 영상 목록 플랫폼 탭, 검색, 정렬, 보기 전환 및 폴더/백업 드롭다운 바 컴포넌트

import { useRef } from "react";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { AppIcon, AppIcons, Input, Select } from "@/shared/components/ui";
import { cn } from "@/shared/utils/cn";
import type { WatchlistSort, WatchlistViewMode } from "./watchlistHelpers";

export function WatchlistFilters({
  platformCounts,
  activePlatform,
  onSelectPlatform,
  searchQuery,
  onSearchChange,
  sortMode,
  onSortChange,
  viewMode,
  onToggleView,
  onCreateFolder,
  onExportJson,
  onImportJsonFile,
}: {
  platformCounts: Record<string, number>;
  activePlatform: string;
  onSelectPlatform: (p: string) => void;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  sortMode: WatchlistSort;
  onSortChange: (s: WatchlistSort) => void;
  viewMode: WatchlistViewMode;
  onToggleView: () => void;
  onCreateFolder: () => void;
  onExportJson: () => void;
  onImportJsonFile: (file: File) => void;
}) {
  const importRef = useRef<HTMLInputElement>(null);

  const platforms = [
    { key: "all", label: "전체", count: platformCounts.all ?? 0 },
    { key: "youtube", label: "YouTube", count: platformCounts.youtube ?? 0 },
    { key: "patreon", label: "Patreon", count: platformCounts.patreon ?? 0 },
    { key: "streamrecorderJS", label: "녹화", count: platformCounts.streamrecorderJS ?? 0 },
    { key: "other", label: "기타", count: platformCounts.other ?? 0 },
  ];

  return (
    <div className="flex flex-wrap items-center justify-between gap-2.5">
      <div className="inline-flex flex-wrap items-center gap-1 p-1 rounded-[var(--radius-md)] bg-[var(--bg-inset)]">
        {platforms.map((p) => {
          const isSel = activePlatform === p.key;
          return (
            <button
              key={p.key}
              type="button"
              onClick={() => onSelectPlatform(p.key)}
              className={cn(
                "px-3 py-2 sm:px-2.5 sm:py-1.5 rounded-[var(--radius-sm)] text-[13px] sm:text-[12px] font-semibold transition-colors cursor-pointer inline-flex items-center gap-1.5",
                isSel
                  ? "bg-[var(--accent)] text-[var(--accent-on)]"
                  : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]",
              )}
            >
              <span>{p.label}</span>
              <span
                className={cn(
                  "tabular text-[11px]",
                  isSel ? "text-[var(--accent-on)]/80" : "text-[var(--text-tertiary)]",
                )}
              >
                {p.count}
              </span>
            </button>
          );
        })}
      </div>

      <div className="flex flex-wrap items-center gap-1.5 w-full sm:w-auto">
        <div className="relative flex-1 sm:flex-none">
          <AppIcon
            icon={AppIcons.search}
            size="sm"
            className="text-[var(--text-tertiary)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none"
          />
          <Input
            uiSize="sm"
            type="search"
            value={searchQuery}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="제목 · 채널 · 메모 검색"
            className="h-10 sm:h-8 pl-8 pr-3 w-full sm:w-[190px] text-[14px] sm:text-[12.5px]"
          />
        </div>

        <Select
          uiSize="sm"
          value={sortMode}
          onChange={(e) => onSortChange(e.target.value as WatchlistSort)}
          aria-label="정렬 방식"
          className="w-auto h-10 sm:h-8 px-2.5 sm:px-2 text-[14px] sm:text-[12.5px]"
        >
          <option value="manual">수동 순서</option>
          <option value="newest">최신순</option>
          <option value="oldest">오래된순</option>
          <option value="title">제목순</option>
        </Select>

        <button
          type="button"
          onClick={onToggleView}
          title={viewMode === "grid" ? "리스트 보기로 전환" : "그리드 보기로 전환"}
          aria-label={viewMode === "grid" ? "리스트 보기로 전환" : "그리드 보기로 전환"}
          className="h-10 w-10 sm:h-8 sm:w-8 inline-flex items-center justify-center rounded-[var(--radius-sm)] bg-[var(--bg-inset)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)] transition-colors cursor-pointer shrink-0"
        >
          <AppIcon icon={viewMode === "grid" ? AppIcons.list : AppIcons.layoutGrid} size="md" />
        </button>

        <DropdownMenu.Root>
          <DropdownMenu.Trigger asChild>
            <button
              type="button"
              aria-label="더보기 메뉴"
              className="h-10 w-10 sm:h-8 sm:w-8 inline-flex items-center justify-center rounded-[var(--radius-sm)] bg-[var(--bg-inset)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)] transition-colors cursor-pointer shrink-0"
            >
              <AppIcon icon={AppIcons.moreHorizontal} size="md" />
            </button>
          </DropdownMenu.Trigger>
          <DropdownMenu.Portal>
            <DropdownMenu.Content
              align="end"
              sideOffset={6}
              className="z-[160] min-w-[196px] p-1.5 rounded-[var(--radius-md)] bg-[var(--bg-elevated)] shadow-[var(--shadow-popover)] text-[14px] sm:text-[13px] outline-none"
            >
              <DropdownMenu.Item
                onSelect={onCreateFolder}
                className="flex items-center gap-2 min-h-[44px] sm:min-h-[34px] px-3 py-2.5 sm:px-2.5 sm:py-2 rounded-[var(--radius-sm)] text-[var(--text-primary)] hover:bg-[var(--bg-inset)] outline-none cursor-pointer"
              >
                <AppIcon icon={AppIcons.folderPlus} size="sm" className="w-4 h-4 sm:w-3.5 sm:h-3.5 text-[var(--text-secondary)]" />
                <span>+ 새 폴더 만들기</span>
              </DropdownMenu.Item>
              <DropdownMenu.Item
                onSelect={onExportJson}
                className="flex items-center gap-2 min-h-[44px] sm:min-h-[34px] px-3 py-2.5 sm:px-2.5 sm:py-2 rounded-[var(--radius-sm)] text-[var(--text-primary)] hover:bg-[var(--bg-inset)] outline-none cursor-pointer"
              >
                <AppIcon icon={AppIcons.download} size="sm" className="w-4 h-4 sm:w-3.5 sm:h-3.5 text-[var(--text-secondary)]" />
                <span>JSON 백업 내보내기</span>
              </DropdownMenu.Item>
              <DropdownMenu.Item
                onSelect={() => importRef.current?.click()}
                className="flex items-center gap-2 min-h-[44px] sm:min-h-[34px] px-3 py-2.5 sm:px-2.5 sm:py-2 rounded-[var(--radius-sm)] text-[var(--text-primary)] hover:bg-[var(--bg-inset)] outline-none cursor-pointer"
              >
                <AppIcon icon={AppIcons.upload} size="sm" className="w-4 h-4 sm:w-3.5 sm:h-3.5 text-[var(--text-secondary)]" />
                <span>JSON 백업 가져오기</span>
              </DropdownMenu.Item>
            </DropdownMenu.Content>
          </DropdownMenu.Portal>
        </DropdownMenu.Root>

        <input
          ref={importRef}
          type="file"
          accept=".json,application/json"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) onImportJsonFile(f);
          }}
        />
      </div>
    </div>
  );
}
