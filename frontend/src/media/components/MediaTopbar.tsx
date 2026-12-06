// 역할: 미디어 아카이브 서버 상단 바 및 탭·검색·정렬 컨트롤 컴포넌트

import {
  AppIcon,
  AppIcons,
  IconButton,
  Input,
  MediaBrandIcon,
  Select,
} from "@/shared/components/ui";
import { cn } from "@/shared/utils/cn";
import { formatBytes } from "@/shared/utils/format";
import type { MediaTab } from "@/media/types";

export function MediaTopbar({
  activeTab,
  onSelectTab,
  totalVideos,
  totalBytes,
  searchQuery,
  onSearchChange,
  sortOrder,
  onSortChange,
  isRefreshing,
  onRefresh,
}: {
  activeTab: MediaTab;
  onSelectTab: (tab: MediaTab) => void;
  totalVideos: number;
  totalBytes: number;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  sortOrder: "newest" | "oldest";
  onSortChange: (s: "newest" | "oldest") => void;
  isRefreshing: boolean;
  onRefresh: () => void;
}) {
  return (
    <header className="sticky top-0 z-30 bg-[var(--bg-surface)] border-b border-[var(--border)]">
      <div className="max-w-[1380px] mx-auto px-3 sm:px-4 min-h-[48px] flex flex-wrap md:flex-nowrap items-center justify-between gap-2.5 py-1.5 md:py-0">
        <div className="flex items-center gap-2 min-w-0">
          <div className="inline-flex items-center justify-center text-[var(--accent)] shrink-0">
            <MediaBrandIcon />
          </div>
          <h1 className="m-0 text-[15px] font-bold tracking-tight whitespace-nowrap">
            서버 영상 보관함
          </h1>
          <span className="hidden md:inline text-[12px] text-[var(--text-tertiary)] tabular whitespace-nowrap">
            {totalVideos}개 · {formatBytes(totalBytes)}
          </span>
        </div>

        <nav
          role="tablist"
          aria-label="화면 전환"
          className="inline-flex items-stretch gap-1 h-[40px] md:h-[48px] shrink-0 mr-auto"
        >
          {[
            { key: "archive" as const, label: "보관함" },
            { key: "watchlist" as const, label: "볼 영상" },
          ].map((t) => {
            const isActive = activeTab === t.key;
            return (
              <button
                key={t.key}
                type="button"
                role="tab"
                aria-selected={isActive}
                onClick={() => onSelectTab(t.key)}
                className={cn(
                  "relative px-3.5 sm:px-3 inline-flex items-center text-[14px] sm:text-[13px] font-semibold cursor-pointer transition-colors",
                  isActive
                    ? "text-[var(--text-primary)]"
                    : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]",
                )}
              >
                <span>{t.label}</span>
                {isActive && (
                  <span className="absolute left-1.5 right-1.5 bottom-0 h-[2px] rounded-t bg-[var(--accent)]" />
                )}
              </button>
            );
          })}
        </nav>

        {activeTab === "archive" && (
          <div className="flex items-center gap-1.5 w-full sm:w-auto">
            <Input
              uiSize="sm"
              type="search"
              value={searchQuery}
              onChange={(e) => onSearchChange(e.target.value)}
              placeholder="파일명, 날짜 검색"
              className="flex-1 sm:w-[190px]"
            />
            <Select
              uiSize="sm"
              value={sortOrder}
              onChange={(e) => onSortChange(e.target.value as "newest" | "oldest")}
              aria-label="정렬"
            >
              <option value="newest">최신순</option>
              <option value="oldest">오래된순</option>
            </Select>
            <IconButton
              variant="secondary"
              onClick={onRefresh}
              title="목록 새로고침"
              aria-label="목록 새로고침"
            >
              <AppIcon
                icon={AppIcons.refresh}
                className={cn("w-4 h-4 sm:w-3.5 sm:h-3.5", isRefreshing && "animate-spin")}
              />
            </IconButton>
          </div>
        )}
      </div>
    </header>
  );
}
