import { RefreshCw } from "lucide-react";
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
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" aria-hidden="true">
              <rect x="2" y="4" width="20" height="16" rx="4" stroke="currentColor" strokeWidth="1.8" />
              <polygon points="10,8.5 10,15.5 16,12" fill="currentColor" />
            </svg>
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
            <input
              type="search"
              value={searchQuery}
              onChange={(e) => onSearchChange(e.target.value)}
              placeholder="파일명, 날짜 검색"
              className="flex-1 sm:w-[190px] h-10 sm:h-8 px-2.5 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] text-[14px] sm:text-[12.5px] outline-none focus:border-[var(--accent)]"
            />
            <select
              value={sortOrder}
              onChange={(e) => onSortChange(e.target.value as "newest" | "oldest")}
              aria-label="정렬"
              className="h-10 sm:h-8 px-2.5 sm:px-2 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] text-[14px] sm:text-[12.5px] outline-none"
            >
              <option value="newest">최신순</option>
              <option value="oldest">오래된순</option>
            </select>
            <button
              type="button"
              onClick={onRefresh}
              title="목록 새로고침"
              aria-label="목록 새로고침"
              className="h-10 w-10 sm:h-8 sm:w-8 inline-flex items-center justify-center rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer shrink-0"
            >
              <RefreshCw className={`w-4 h-4 sm:w-3.5 sm:h-3.5 ${isRefreshing ? "animate-spin" : ""}`} />
            </button>
          </div>
        )}
      </div>
    </header>
  );
}
