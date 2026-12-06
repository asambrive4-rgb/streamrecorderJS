// 역할: 보관함 녹화·변환 파일 테이블 및 개별 파일 작업 버튼 목록 컴포넌트

import { AppIcon, AppIcons, Badge, Button, EmptyState, IconButton } from "@/shared/components/ui";
import { useToast } from "@/shared/components/ui/ToastProvider";
import { quickAddToWatchlist } from "@/shared/components/watchlist/watchlistHelpers";
import { apiRequest } from "@/shared/api/client";
import type { LibraryFileItem } from "@/webapp/types";

interface LibraryFileListProps {
  files: LibraryFileItem[];
  convertibleVisible: LibraryFileItem[];
  hasAnyConvertible: boolean;
  allVisibleSelected: boolean;
  selectedPaths: Set<string>;
  onSelectionChange: (next: Set<string>) => void;
  onConvertFile: (file: LibraryFileItem) => void | Promise<void>;
  onDeleteFile: (file: LibraryFileItem) => void;
}

export function LibraryFileList({
  files,
  convertibleVisible,
  hasAnyConvertible,
  allVisibleSelected,
  selectedPaths,
  onSelectionChange,
  onConvertFile,
  onDeleteFile,
}: LibraryFileListProps) {
  const { showToast } = useToast();

  if (files.length === 0) {
    return <EmptyState title="표시할 녹화·변환 파일이 없습니다." className="py-10" />;
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-left text-[12.5px]">
        <thead>
          <tr className="text-[11.5px] text-[var(--text-tertiary)]">
            {hasAnyConvertible && (
              <th className="py-2 pr-2 w-7">
                <input
                  type="checkbox"
                  checked={allVisibleSelected}
                  onChange={(e) => {
                    const next = new Set(selectedPaths);
                    if (e.target.checked) {
                      convertibleVisible.forEach((f) => next.add(f.rel_path));
                    } else {
                      convertibleVisible.forEach((f) => next.delete(f.rel_path));
                    }
                    onSelectionChange(next);
                  }}
                  aria-label="전체 선택"
                  className="accent-[var(--accent)]"
                />
              </th>
            )}
            <th className="py-2 pr-3 font-semibold">파일</th>
            <th className="py-2 px-2 font-semibold w-[96px]">크기</th>
            <th className="py-2 pl-2 font-semibold text-right w-[220px]">작업</th>
          </tr>
        </thead>
        <tbody>
          {files.map((f) => {
            const canConvert = f.ext === ".ts" && !f.is_recording;
            return (
              <tr
                key={f.rel_path}
                className="rounded-[var(--radius-sm)] hover:bg-[var(--bg-inset)]/70 transition-colors"
              >
                {hasAnyConvertible && (
                  <td className="py-2.5 pr-2">
                    {canConvert && (
                      <input
                        type="checkbox"
                        checked={selectedPaths.has(f.rel_path)}
                        onChange={(e) => {
                          const next = new Set(selectedPaths);
                          if (e.target.checked) next.add(f.rel_path);
                          else next.delete(f.rel_path);
                          onSelectionChange(next);
                        }}
                        aria-label={`${f.filename} 선택`}
                        className="accent-[var(--accent)]"
                      />
                    )}
                  </td>
                )}
                <td className="py-2.5 pr-3">
                  <div className="flex items-center gap-2.5 min-w-0">
                    {f.thumb_url && (
                      <img
                        src={f.thumb_url}
                        alt=""
                        loading="lazy"
                        className="w-[64px] h-[36px] rounded-[var(--radius-xs)] object-cover shrink-0 bg-[var(--bg-inset)]"
                      />
                    )}
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() =>
                            void apiRequest("/api/files/open-external", {
                              method: "POST",
                              body: { rel_path: f.rel_path },
                            })
                          }
                          className="font-semibold text-[var(--text-primary)] hover:text-[var(--accent-text)] text-left truncate max-w-[420px] cursor-pointer"
                        >
                          {f.filename}
                        </button>
                        {f.is_recording ? (
                          <Badge tone="red">● 녹화 중</Badge>
                        ) : f.ext === ".ts" && !f.has_mp4 ? (
                          <Badge tone="amber">미변환 TS</Badge>
                        ) : f.ext === ".ts" ? (
                          <Badge tone="muted">원본 TS</Badge>
                        ) : f.is_vod ? (
                          <Badge tone="green">VOD</Badge>
                        ) : null}
                      </div>
                      <div className="text-[11.5px] text-[var(--text-tertiary)] mt-0.5">
                        {f.streamer_name || f.streamer_id} · {f.modified_label || ""}
                      </div>
                    </div>
                  </div>
                </td>
                <td className="py-2 px-2 mono tabular text-[var(--text-secondary)] whitespace-nowrap">
                  {f.size_label || ""}
                </td>
                <td className="py-2 pl-2 text-right whitespace-nowrap">
                  <div className="inline-flex items-center gap-1">
                    {canConvert && (
                      <Button
                        size="xs"
                        variant={f.has_mp4 ? "ghost" : "secondary"}
                        onClick={() => void onConvertFile(f)}
                      >
                        {f.has_mp4 ? "재변환" : "변환"}
                      </Button>
                    )}
                    <IconButton
                      variant="ghost"
                      title="볼 영상에 추가"
                      aria-label="볼 영상에 추가"
                      className="min-w-[36px] min-h-[36px] sm:min-w-0 sm:min-h-0 w-auto h-auto px-1.5 py-1"
                      onClick={() =>
                        void quickAddToWatchlist(
                          {
                            url: f.rel_path,
                            title: f.filename,
                            channel: f.streamer_name || f.streamer_id,
                            platform: "streamrecorderJS",
                          },
                          showToast,
                        )
                      }
                    >
                      <AppIcon icon={AppIcons.bookmarkAdd} size="sm" />
                    </IconButton>
                    <IconButton
                      variant="ghost"
                      title="기본 앱으로 열기"
                      aria-label="기본 앱으로 열기"
                      className="min-w-[36px] min-h-[36px] sm:min-w-0 sm:min-h-0 w-auto h-auto px-1.5 py-1"
                      onClick={() =>
                        void apiRequest("/api/files/open-external", {
                          method: "POST",
                          body: { rel_path: f.rel_path },
                        })
                      }
                    >
                      <AppIcon icon={AppIcons.externalLink} size="sm" />
                    </IconButton>
                    <IconButton
                      variant="ghost"
                      title="폴더에서 보기"
                      aria-label="폴더에서 보기"
                      className="min-w-[36px] min-h-[36px] sm:min-w-0 sm:min-h-0 w-auto h-auto px-1.5 py-1"
                      onClick={() =>
                        void apiRequest("/api/files/open-folder", {
                          method: "POST",
                          body: { rel_path: f.rel_path },
                        })
                      }
                    >
                      <AppIcon icon={AppIcons.folderOpen} size="sm" />
                    </IconButton>
                    <IconButton
                      variant="danger"
                      title="삭제"
                      aria-label="삭제"
                      className="min-w-[36px] min-h-[36px] sm:min-w-0 sm:min-h-0 w-auto h-auto px-1.5 py-1 text-[var(--status-red-text)]"
                      disabled={Boolean(f.is_recording)}
                      onClick={() => onDeleteFile(f)}
                    >
                      <AppIcon icon={AppIcons.delete} size="sm" />
                    </IconButton>
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
