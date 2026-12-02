import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BookmarkPlus, ExternalLink, FolderOpen, RefreshCw, Search, Trash2 } from "lucide-react";
import { apiRequest } from "@/shared/api/client";
import { Badge } from "@/shared/components/ui/Primitives";
import { Button } from "@/shared/components/ui/Button";
import { ConfirmDialog, type ConfirmDialogState } from "@/shared/components/ui/Modal";
import { useToast } from "@/shared/components/ui/ToastProvider";
import { quickAddToWatchlist } from "@/shared/components/watchlist/watchlistHelpers";
import { cn } from "@/shared/utils/cn";
import type { LibraryFileItem, LibraryScanPayload, UnifiedState } from "@/webapp/types";

interface LibraryApiPayload {
  library: LibraryScanPayload;
  converter: UnifiedState["converter"];
  disk: UnifiedState["disk"];
}

export function LibraryTab({
  state,
  isActive,
  libraryVersion,
  onRefreshState,
}: {
  state: UnifiedState;
  isActive: boolean;
  libraryVersion: number;
  onRefreshState: () => void;
}) {
  const { showToast } = useToast();
  const queryClient = useQueryClient();

  const [typeFilter, setTypeFilter] = useState<"all" | "pending_ts" | "mp4">("all");
  const [streamerFilter, setStreamerFilter] = useState("all");
  const [rawSearch, setRawSearch] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [rawSelectedPaths, setSelectedPaths] = useState<Set<string>>(new Set());
  const [confirmState, setConfirmState] = useState<ConfirmDialogState | null>(null);

  useEffect(() => {
    const t = window.setTimeout(() => setSearchQuery(rawSearch.trim().toLowerCase()), 150);
    return () => window.clearTimeout(t);
  }, [rawSearch]);

  const { data, isFetching, refetch } = useQuery({
    queryKey: ["main-library"],
    queryFn: ({ signal }) => apiRequest<LibraryApiPayload>("/api/library", { signal }),
    enabled: isActive,
  });

  useEffect(() => {
    if (!isActive || libraryVersion === 0) return;
    const t = window.setTimeout(() => {
      void queryClient.invalidateQueries({ queryKey: ["main-library"] });
    }, 350);
    return () => window.clearTimeout(t);
  }, [libraryVersion, isActive, queryClient]);

  const library = data?.library;
  const files = useMemo(() => library?.files ?? [], [library?.files]);

  // Derive pruned selection without triggering setState inside an effect
  const selectedPaths = useMemo(() => {
    const validConvertible = new Set(
      files.filter((f) => f.ext === ".ts" && !f.is_recording).map((f) => f.rel_path),
    );
    const next = new Set<string>();
    for (const p of rawSelectedPaths) {
      if (validConvertible.has(p)) next.add(p);
    }
    return next;
  }, [files, rawSelectedPaths]);

  const filteredFiles = useMemo(() => {
    return files.filter((f) => {
      if (streamerFilter !== "all" && f.streamer_id !== streamerFilter) return false;
      if (typeFilter === "pending_ts" && !(f.ext === ".ts" && !f.has_mp4)) return false;
      if (typeFilter === "mp4" && f.ext !== ".mp4") return false;
      if (searchQuery) {
        const hay = `${f.filename} ${f.streamer_name || ""} ${f.streamer_id}`.toLowerCase();
        if (!hay.includes(searchQuery)) return false;
      }
      return true;
    });
  }, [files, streamerFilter, typeFilter, searchQuery]);

  const convertibleVisible = useMemo(
    () => filteredFiles.filter((f) => f.ext === ".ts" && !f.is_recording),
    [filteredFiles],
  );
  const hasAnyConvertible = useMemo(
    () => files.some((f) => f.ext === ".ts" && !f.is_recording),
    [files],
  );

  const allVisibleSelected =
    convertibleVisible.length > 0 &&
    convertibleVisible.every((f) => selectedPaths.has(f.rel_path));

  const conv = state.converter;
  const unconvertedCount = Number(library?.unconverted_ts_count ?? 0);

  const enqueueConvert = async (
    mode: "selected" | "all",
    relPaths?: string[],
    forceOverwrite = false,
  ) => {
    try {
      const res = await apiRequest<{ added?: number; message?: string }>("/api/convert", {
        method: "POST",
        body:
          mode === "all"
            ? { mode: "all", streamer_id: streamerFilter === "all" ? "" : streamerFilter }
            : { mode: "selected", rel_paths: relPaths ?? [], force_overwrite: forceOverwrite },
      });
      showToast(res.message || `${res.added ?? 0}건 변환 대기열 등록`, "ok");
      onRefreshState();
      void refetch();
    } catch (err: any) {
      showToast(err?.message || "변환 요청 실패", "err");
    }
  };

  const handleDeleteFile = (f: LibraryFileItem) => {
    setConfirmState({
      open: true,
      title: "파일 삭제",
      message: `${f.filename} (${f.size_label || ""}) 파일을 영구 삭제할까요?`,
      confirmLabel: "삭제",
      danger: true,
      onConfirm: () => {
        const prevData = queryClient.getQueryData<LibraryApiPayload>(["main-library"]);
        queryClient.setQueryData<LibraryApiPayload>(["main-library"], (prev) => {
          if (!prev) return prev;
          const lib = prev.library;
          const nextFiles = lib.files.filter((x) => x.rel_path !== f.rel_path);
          const removed = lib.files.length - nextFiles.length;
          if (!removed) return prev;
          return {
            ...prev,
            library: {
              ...lib,
              files: nextFiles,
              total_count: nextFiles.length,

            },
          };
        });
        void apiRequest<{ message?: string }>(`/api/library/file?p=${encodeURIComponent(f.rel_path)}`, {
          method: "DELETE",
        })
          .then(() => {
            showToast(`삭제됨: ${f.filename}`, "ok");
            void refetch();
          })
          .catch((err: any) => {
            if (prevData) queryClient.setQueryData(["main-library"], prevData);
            showToast(err?.message || "삭제 실패", "err");
          });
      },
    });
  };

  return (
    <div className="flex flex-col gap-3">
      {/* Conversion Progress Banner */}
      {conv?.is_converting && (
        <section className="rounded-[var(--radius-lg)] border border-[rgba(48,164,108,0.4)] bg-[var(--status-green-tint)] p-3.5 flex flex-col gap-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <Badge tone="green">MP4 변환 중</Badge>
              <span className="font-semibold text-[13px] truncate">{conv.current_file}</span>
            </div>
            <div className="flex items-center gap-2 text-[12px] tabular">
              <span>
                {conv.speed || ""} · {conv.done_count ?? 0}/{conv.total_count ?? 0}
              </span>
              <Button
                size="xs"
                variant="danger"
                onClick={() =>
                  void apiRequest("/api/convert/cancel", { method: "POST" }).then(() =>
                    onRefreshState(),
                  )
                }
              >
                중지
              </Button>
            </div>
          </div>
          <div className="h-1.5 rounded-full bg-black/20 overflow-hidden">
            <div
              className="h-full bg-[var(--status-green)] transition-all duration-150"
              style={{ width: `${Math.min(100, Math.max(0, Number(conv.progress || 0)))}%` }}
            />
          </div>
        </section>
      )}

      {/* Main Library Panel */}
      <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-3.5 flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <strong className="text-[14.5px]">보관함 · MP4</strong>
            <span className="text-[12px] text-[var(--text-tertiary)] tabular">
              총 {library?.total_count ?? files.length}개 ({library?.total_size_label ?? "0 B"})
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <Button
              size="sm"
              variant="secondary"
              onClick={() =>
                void apiRequest("/api/files/open-folder", {
                  method: "POST",
                  body: { streamer_id: streamerFilter === "all" ? "" : streamerFilter },
                })
              }
            >
              <FolderOpen className="w-3.5 h-3.5" />
              폴더 열기
            </Button>
            <Button size="sm" variant="ghost" onClick={() => void refetch()} disabled={isFetching}>
              <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? "animate-spin" : ""}`} />
            </Button>
          </div>
        </div>

        {/* Contextual Conversion Bar */}
        {(unconvertedCount > 0 || selectedPaths.size > 0) && (
          <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-inset)]">
            <span className="text-[12.5px] text-[var(--text-secondary)] tabular">
              미변환 TS {unconvertedCount}개 · 선택됨 {selectedPaths.size}개
            </span>
            <div className="flex items-center gap-2">
              <Button
                size="xs"
                variant="secondary"
                disabled={selectedPaths.size === 0}
                onClick={() => void enqueueConvert("selected", Array.from(selectedPaths), false)}
              >
                선택 변환 ({selectedPaths.size})
              </Button>
              <Button
                size="xs"
                variant="primary"
                disabled={unconvertedCount === 0}
                onClick={() => void enqueueConvert("all")}
              >
                전체 MP4 변환
              </Button>
            </div>
          </div>
        )}

        {/* Filters */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex p-1 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-inset)] gap-1">
            {[
              { key: "all", label: "전체" },
              { key: "pending_ts", label: "미변환 TS" },
              { key: "mp4", label: "MP4" },
            ].map((t) => (
              <button
                key={t.key}
                type="button"
                onClick={() => setTypeFilter(t.key as "all" | "pending_ts" | "mp4")}
                className={cn(
                  "px-3 py-2 sm:px-2.5 sm:py-1 rounded-[var(--radius-sm)] text-[13px] sm:text-[12px] font-semibold cursor-pointer transition-colors",
                  typeFilter === t.key
                    ? "bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-[var(--shadow-subtle)]"
                    : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]",
                )}
              >
                {t.label}
              </button>
            ))}
          </div>

          <div className="relative w-full sm:w-auto">
            <Search className="w-3.5 h-3.5 text-[var(--text-tertiary)] absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="search"
              value={rawSearch}
              onChange={(e) => setRawSearch(e.target.value)}
              placeholder="파일명 · 스트리머 검색"
              className="h-10 sm:h-8 pl-8 pr-2.5 w-full sm:w-[210px] rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[14px] sm:text-[12.5px] outline-none focus:border-[var(--accent)]"
            />
          </div>
        </div>

        {/* Streamer Chips */}
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => {
              setStreamerFilter("all");
              setSelectedPaths(new Set());
            }}
            className={cn(
              "px-3 py-2 sm:px-2.5 sm:py-1 rounded-full text-[13px] sm:text-[12px] font-semibold border cursor-pointer",
              streamerFilter === "all"
                ? "bg-[var(--accent-tint)] border-[var(--accent)] text-[var(--accent-text)]"
                : "bg-[var(--bg-inset)] border-[var(--border)] text-[var(--text-secondary)]",
            )}
          >
            전체
          </button>
          {(library?.streamers ?? []).map((s) => (
            <button
              key={s.id}
              type="button"
              onClick={() => {
                setStreamerFilter(s.id);
                setSelectedPaths(new Set());
              }}
              className={cn(
                "px-3 py-2 sm:px-2.5 sm:py-1 rounded-full text-[13px] sm:text-[12px] font-semibold border cursor-pointer inline-flex items-center gap-1",
                streamerFilter === s.id
                  ? "bg-[var(--accent-tint)] border-[var(--accent)] text-[var(--accent-text)]"
                  : "bg-[var(--bg-inset)] border-[var(--border)] text-[var(--text-secondary)]",
              )}
            >
              <span>{s.name || s.id}</span>
              <span className="tabular text-[11px] opacity-75">{s.count}</span>
            </button>
          ))}
        </div>

        {/* Table */}
        {filteredFiles.length === 0 ? (
          <div className="py-10 text-center text-[13px] text-[var(--text-tertiary)]">
            표시할 녹화·변환 파일이 없습니다.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-[12.5px]">
              <thead>
                <tr className="border-b border-[var(--border)] text-[11.5px] text-[var(--text-tertiary)]">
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
                          setSelectedPaths(next);
                        }}
                        aria-label="전체 선택"
                      />
                    </th>
                  )}
                  <th className="py-2 pr-3 font-semibold">파일</th>
                  <th className="py-2 px-2 font-semibold w-[96px]">크기</th>
                  <th className="py-2 pl-2 font-semibold text-right w-[220px]">작업</th>
                </tr>
              </thead>
              <tbody>
                {filteredFiles.map((f) => {
                  const canConvert = f.ext === ".ts" && !f.is_recording;
                  return (
                    <tr
                      key={f.rel_path}
                      className="border-b border-[var(--border)] last:border-b-0 hover:bg-[var(--bg-surface-hover)]"
                    >
                      {hasAnyConvertible && (
                        <td className="py-2 pr-2">
                          {canConvert && (
                            <input
                              type="checkbox"
                              checked={selectedPaths.has(f.rel_path)}
                              onChange={(e) => {
                                const next = new Set(selectedPaths);
                                if (e.target.checked) next.add(f.rel_path);
                                else next.delete(f.rel_path);
                                setSelectedPaths(next);
                              }}
                              aria-label={`${f.filename} 선택`}
                            />
                          )}
                        </td>
                      )}
                      <td className="py-2 pr-3">
                        <div className="flex items-center gap-2.5 min-w-0">
                          {f.thumb_url && (
                            <img
                              src={f.thumb_url}
                              alt=""
                              loading="lazy"
                              className="w-[64px] h-[36px] rounded object-cover shrink-0 border border-[var(--border)] bg-[var(--bg-inset)]"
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
                              onClick={() =>
                                void enqueueConvert("selected", [f.rel_path], Boolean(f.has_mp4))
                              }
                            >
                              {f.has_mp4 ? "재변환" : "변환"}
                            </Button>
                          )}
                          <Button
                            size="xs"
                            variant="ghost"
                            title="볼 영상에 추가"
                            aria-label="볼 영상에 추가"
                            className="min-w-[36px] min-h-[36px] sm:min-w-0 sm:min-h-0"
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
                            <BookmarkPlus className="w-4 h-4 sm:w-3.5 sm:h-3.5" />
                          </Button>
                          <Button
                            size="xs"
                            variant="ghost"
                            title="기본 앱으로 열기"
                            aria-label="기본 앱으로 열기"
                            className="min-w-[36px] min-h-[36px] sm:min-w-0 sm:min-h-0"
                            onClick={() =>
                              void apiRequest("/api/files/open-external", {
                                method: "POST",
                                body: { rel_path: f.rel_path },
                              })
                            }
                          >
                            <ExternalLink className="w-4 h-4 sm:w-3.5 sm:h-3.5" />
                          </Button>
                          <Button
                            size="xs"
                            variant="ghost"
                            title="폴더에서 보기"
                            aria-label="폴더에서 보기"
                            className="min-w-[36px] min-h-[36px] sm:min-w-0 sm:min-h-0"
                            onClick={() =>
                              void apiRequest("/api/files/open-folder", {
                                method: "POST",
                                body: { rel_path: f.rel_path },
                              })
                            }
                          >
                            <FolderOpen className="w-4 h-4 sm:w-3.5 sm:h-3.5" />
                          </Button>
                          <Button
                            size="xs"
                            variant="ghost"
                            title="삭제"
                            aria-label="삭제"
                            className="min-w-[36px] min-h-[36px] sm:min-w-0 sm:min-h-0"
                            disabled={Boolean(f.is_recording)}
                            onClick={() => handleDeleteFile(f)}
                          >
                            <Trash2 className="w-4 h-4 sm:w-3.5 sm:h-3.5 text-[var(--status-red-text)]" />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <ConfirmDialog state={confirmState} onClose={() => setConfirmState(null)} />
    </div>
  );
}
