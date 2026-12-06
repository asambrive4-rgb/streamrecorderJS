// 역할: 보관함 탭의 파일 필터링, 변환 대기열 요청 및 파일 삭제 상태 관리 컴포넌트

import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "@/shared/api/client";
import {
  AppIcon,
  AppIcons,
  Button,
  ConfirmDialog,
  Input,
  Panel,
  SectionHeader,
  type ConfirmDialogState,
} from "@/shared/components/ui";
import { useToast } from "@/shared/components/ui/ToastProvider";
import { cn } from "@/shared/utils/cn";
import type { LibraryFileItem, LibraryScanPayload, UnifiedState } from "@/webapp/types";
import { ConverterActionBar, ConverterStatusBanner } from "./components/ConverterStatusPanel";
import { LibraryFileList } from "./components/LibraryFileList";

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
    convertibleVisible.length > 0 && convertibleVisible.every((f) => selectedPaths.has(f.rel_path));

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
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "변환 요청 실패", "err");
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
          if (lib.files.length === nextFiles.length) return prev;
          return {
            ...prev,
            library: { ...lib, files: nextFiles, total_count: nextFiles.length },
          };
        });
        void apiRequest<{ message?: string }>(`/api/library/file?p=${encodeURIComponent(f.rel_path)}`, {
          method: "DELETE",
        })
          .then(() => {
            showToast(`삭제됨: ${f.filename}`, "ok");
            void refetch();
          })
          .catch((err: unknown) => {
            if (prevData) queryClient.setQueryData(["main-library"], prevData);
            showToast(err instanceof Error ? err.message : "삭제 실패", "err");
          });
      },
    });
  };

  return (
    <div className="flex flex-col gap-3">
      <ConverterStatusBanner
        converter={conv}
        onCancel={() => apiRequest("/api/convert/cancel", { method: "POST" }).then(() => onRefreshState())}
      />

      <Panel className="gap-3">
        <SectionHeader
          title="보관함 · MP4"
          description={`총 ${library?.total_count ?? files.length}개 (${library?.total_size_label ?? "0 B"})`}
          actions={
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
                <AppIcon icon={AppIcons.folderOpen} size="sm" />
                폴더 열기
              </Button>
              <Button size="sm" variant="ghost" onClick={() => void refetch()} disabled={isFetching} aria-label="새로고침">
                <AppIcon icon={AppIcons.refresh} size="sm" className={isFetching ? "animate-spin" : ""} />
              </Button>
            </div>
          }
        />

        <ConverterActionBar
          unconvertedCount={unconvertedCount}
          selectedCount={selectedPaths.size}
          onConvertSelected={() => enqueueConvert("selected", Array.from(selectedPaths), false)}
          onConvertAll={() => enqueueConvert("all")}
        />

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex p-1 rounded-[var(--radius-md)] bg-[var(--bg-inset)] gap-1">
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
                  "px-3 py-2 sm:px-3 sm:py-1.5 rounded-[var(--radius-sm)] text-[13px] sm:text-[12px] font-semibold cursor-pointer transition-colors",
                  typeFilter === t.key
                    ? "bg-[var(--accent)] text-[var(--accent-on)]"
                    : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]",
                )}
              >
                {t.label}
              </button>
            ))}
          </div>

          <div className="relative w-full sm:w-auto">
            <AppIcon
              icon={AppIcons.search}
              size="sm"
              className="text-[var(--text-tertiary)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none"
            />
            <Input
              uiSize="sm"
              type="search"
              value={rawSearch}
              onChange={(e) => setRawSearch(e.target.value)}
              placeholder="파일명 · 스트리머 검색"
              className="h-10 sm:h-8 pl-8 pr-3 w-full sm:w-[210px] text-[14px] sm:text-[12.5px]"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => {
              setStreamerFilter("all");
              setSelectedPaths(new Set());
            }}
            className={cn(
              "px-3 py-2 sm:px-3 sm:py-1.5 rounded-[var(--radius-sm)] text-[13px] sm:text-[12px] font-semibold transition-colors cursor-pointer",
              streamerFilter === "all"
                ? "bg-[var(--accent)] text-[var(--accent-on)]"
                : "bg-[var(--bg-inset)] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]",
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
                "px-3 py-2 sm:px-3 sm:py-1.5 rounded-[var(--radius-sm)] text-[13px] sm:text-[12px] font-semibold transition-colors cursor-pointer inline-flex items-center gap-1.5",
                streamerFilter === s.id
                  ? "bg-[var(--accent)] text-[var(--accent-on)]"
                  : "bg-[var(--bg-inset)] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]",
              )}
            >
              <span>{s.name || s.id}</span>
              <span className="tabular text-[11px] opacity-75">{s.count}</span>
            </button>
          ))}
        </div>

        <LibraryFileList
          files={filteredFiles}
          convertibleVisible={convertibleVisible}
          hasAnyConvertible={hasAnyConvertible}
          allVisibleSelected={allVisibleSelected}
          selectedPaths={selectedPaths}
          onSelectionChange={setSelectedPaths}
          onConvertFile={(f) => enqueueConvert("selected", [f.rel_path], Boolean(f.has_mp4))}
          onDeleteFile={handleDeleteFile}
        />
      </Panel>

      <ConfirmDialog state={confirmState} onClose={() => setConfirmState(null)} />
    </div>
  );
}
