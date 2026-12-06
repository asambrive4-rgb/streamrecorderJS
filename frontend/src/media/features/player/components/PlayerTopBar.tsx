// 역할: 플레이어 상단 제목·메타정보·더보기 메뉴·뒤로가기 HUD 바 컴포넌트

import { AppIcon, AppIcons } from "@/shared/components/ui";
import { cn } from "@/shared/utils/cn";
import { formatBytes } from "@/shared/utils/format";
import type { MediaVideoItem } from "@/media/types";

export function PlayerTopBar({
  videoItem,
  hudActive,
  moreMenuOpen,
  onToggleMoreMenu,
  onClose,
  onRestartFromBeginning,
  onDeleteVideo,
}: {
  videoItem: MediaVideoItem;
  hudActive: boolean;
  moreMenuOpen: boolean;
  onToggleMoreMenu: () => void;
  onClose: () => void;
  onRestartFromBeginning: () => void;
  onDeleteVideo: () => void;
}) {
  return (
    <div
      className={cn(
        "p-3 sm:px-4 bg-gradient-to-b from-black/75 to-transparent flex items-center justify-between gap-3",
        hudActive ? "pointer-events-auto" : "pointer-events-none",
      )}
      style={{
        paddingTop: "max(0.75rem, env(safe-area-inset-top))",
        paddingLeft: "max(0.75rem, env(safe-area-inset-left))",
        paddingRight: "max(0.75rem, env(safe-area-inset-right))",
      }}
    >
      <div className="flex items-center gap-2.5 min-w-0">
        <button
          type="button"
          aria-label="뒤로가기"
          onClick={onClose}
          className="w-10 h-10 sm:w-9 sm:h-9 rounded-full inline-flex items-center justify-center hover:bg-white/15 cursor-pointer shrink-0"
        >
          <AppIcon icon={AppIcons.back} size="lg" />
        </button>
        <div className="min-w-0">
          <div className="font-bold text-[14px] truncate">{videoItem.title || videoItem.filename}</div>
          <div className="text-[11.5px] text-white/70 truncate tabular">
            {videoItem.streamer_name || videoItem.streamer_id}
            {videoItem.date ? ` · ${videoItem.date}` : ""} · {formatBytes(videoItem.size_bytes)}
          </div>
        </div>
      </div>

      <div className="relative shrink-0">
        <button
          type="button"
          aria-label="플레이어 메뉴"
          onClick={onToggleMoreMenu}
          className="w-10 h-10 sm:w-9 sm:h-9 rounded-full inline-flex items-center justify-center hover:bg-white/15 cursor-pointer"
        >
          <AppIcon icon={AppIcons.more} size="lg" />
        </button>
        {moreMenuOpen && (
          <div className="absolute right-0 mt-1 w-44 p-1 rounded-[var(--radius-md)] border border-white/15 bg-zinc-900/95 shadow-xl flex flex-col">
            <button
              type="button"
              onClick={onRestartFromBeginning}
              className="flex items-center min-h-[44px] sm:min-h-[36px] text-left px-3.5 py-2.5 sm:py-2 text-[14px] sm:text-[13px] rounded hover:bg-white/10 cursor-pointer"
            >
              처음부터 재생
            </button>
            <button
              type="button"
              onClick={onDeleteVideo}
              className="flex items-center min-h-[44px] sm:min-h-[36px] text-left px-3.5 py-2.5 sm:py-2 text-[14px] sm:text-[13px] text-red-400 rounded hover:bg-red-500/15 cursor-pointer"
            >
              영상 삭제
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
