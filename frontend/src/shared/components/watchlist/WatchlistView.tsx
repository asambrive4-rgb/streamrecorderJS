import { useCallback, useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest } from "@/shared/api/client";
import { ConfirmDialog, PromptDialog, type ConfirmDialogState, type PromptDialogState } from "@/shared/components/ui/Modal";
import { useToast } from "@/shared/components/ui/ToastProvider";
import { copyTextWithFallback } from "@/shared/utils/format";
import { cn } from "@/shared/utils/cn";
import { WatchlistCard } from "./WatchlistCard";
import { WatchlistChips } from "./WatchlistChips";
import { WatchlistFilters } from "./WatchlistFilters";
import { WatchlistEditModal, WatchlistFolderModal } from "./WatchlistModals";
import { WatchlistQuickAdd } from "./WatchlistQuickAdd";
import {
  normalizeWatchlistState,
  WATCHLIST_CACHE_KEY,
  type WatchlistFolder,
  type WatchlistItem,
  type WatchlistSort,
  type WatchlistState,
  type WatchlistViewMode,
} from "./watchlistHelpers";

export interface WatchlistViewProps {
  externalState?: WatchlistState | null;
  extraStreamers?: string[];
  isActive: () => boolean;
  isBlocked?: () => boolean;
  onOpenLocal?: (item: WatchlistItem) => Promise<void> | void;
  onStateChanged?: (next: WatchlistState) => void;
}

export function WatchlistView({
  externalState,
  extraStreamers = [],
  isActive,
  isBlocked = () => false,
  onOpenLocal,
  onStateChanged,
}: WatchlistViewProps) {
  const { showToast } = useToast();
  const qc = useQueryClient();

  const [cachedInitial] = useState<WatchlistState>(() => {
    try {
      const cached = sessionStorage.getItem(WATCHLIST_CACHE_KEY);
      if (cached) return normalizeWatchlistState(JSON.parse(cached));
    } catch {
      // ignore
    }
    return normalizeWatchlistState(null);
  });

  const { data: fetchedState, isFetched } = useQuery({
    queryKey: ["shared-watchlist"],
    queryFn: () => apiRequest<WatchlistState>("/api/watchlist"),
    enabled: !externalState,
  });

  const baseState = useMemo(() => {
    if (externalState) return normalizeWatchlistState(externalState);
    if (fetchedState) return normalizeWatchlistState(fetchedState);
    return cachedInitial;
  }, [externalState, fetchedState, cachedInitial]);

  const [pendingDeleteIds, setPendingDeleteIds] = useState<Record<string, true>>({});
  const state = useMemo(() => {
    if (!Object.keys(pendingDeleteIds).length) return baseState;
    return { ...baseState, items: baseState.items.filter((it) => !pendingDeleteIds[it.id]) };
  }, [baseState, pendingDeleteIds]);

  const hasLoaded = Boolean(externalState) || isFetched;

  useEffect(() => {
    if (!hasLoaded) return;
    try {
      sessionStorage.setItem(WATCHLIST_CACHE_KEY, JSON.stringify(state));
    } catch {
      // ignore
    }
    onStateChanged?.(state);
  }, [hasLoaded, state, onStateChanged]);

  const [activePlatform, setActivePlatform] = useState("all");
  const [activeStreamer, setActiveStreamer] = useState("all");
  const [activeFolder, setActiveFolder] = useState("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [refetchingIds, setRefetchingIds] = useState<Record<string, boolean>>({});

  const [editingItem, setEditingItem] = useState<WatchlistItem | null>(null);
  const [folderModalOpen, setFolderModalOpen] = useState(false);
  const [editingFolder, setEditingFolder] = useState<WatchlistFolder | null>(null);
  const [confirmState, setConfirmState] = useState<ConfirmDialogState | null>(null);
  const [promptState, setPromptState] = useState<PromptDialogState | null>(null);

  const reload = useCallback(async () => {
    if (!externalState) {
      await qc.invalidateQueries({ queryKey: ["shared-watchlist"] });
    } else {
      try {
        const data = await apiRequest<WatchlistState>("/api/watchlist");
        onStateChanged?.(normalizeWatchlistState(data));
      } catch {
        // SSE will sync
      }
    }
  }, [externalState, qc, onStateChanged]);

  const folderMap = useMemo(() => {
    const map = new Map<string, WatchlistFolder>();
    for (const f of state.folders) map.set(f.id, f);
    return map;
  }, [state.folders]);

  const channelOptions = useMemo(() => {
    const seen = new Map<string, string>();
    const push = (v: string) => {
      const clean = String(v || "").trim();
      if (clean && !seen.has(clean.toLowerCase())) seen.set(clean.toLowerCase(), clean);
    };
    state.streamers.forEach(push);
    state.items.forEach((it) => push(it.channel));
    extraStreamers.forEach(push);
    return Array.from(seen.values());
  }, [state.streamers, state.items, extraStreamers]);

  const {
    platformCounts,
    streamerList,
    streamerCounts,
    unassignedStreamerCount,
    folderCounts,
    unassignedFolderCount,
    filteredItems,
  } = useMemo(() => {
    const pCounts: Record<string, number> = {
      all: state.items.length,
      youtube: 0,
      patreon: 0,
      streamrecorderJS: 0,
      other: 0,
    };
    const sCounts: Record<string, number> = {};
    const fCounts: Record<string, number> = {};
    let noStreamer = 0;
    let noFolder = 0;

    state.streamers.forEach((s) => {
      sCounts[s] = 0;
    });

    for (const it of state.items) {
      pCounts[it.platform] = (pCounts[it.platform] || 0) + 1;
      if (it.channel) {
        sCounts[it.channel] = (sCounts[it.channel] || 0) + 1;
      } else {
        noStreamer += 1;
      }
      if (it.folderId && folderMap.has(it.folderId)) {
        fCounts[it.folderId] = (fCounts[it.folderId] || 0) + 1;
      } else {
        noFolder += 1;
      }
    }

    const sList = Object.keys(sCounts).sort((a, b) => {
      const diff = (sCounts[b] || 0) - (sCounts[a] || 0);
      return diff !== 0 ? diff : a.localeCompare(b, "ko");
    });

    const q = searchQuery.trim().toLowerCase();
    const filtered = state.items.filter((it) => {
      if (activePlatform !== "all" && it.platform !== activePlatform) return false;
      if (activeStreamer === "__none__" && it.channel) return false;
      if (activeStreamer !== "all" && activeStreamer !== "__none__" && it.channel !== activeStreamer) {
        return false;
      }
      if (activeFolder === "__none__" && it.folderId && folderMap.has(it.folderId)) return false;
      if (activeFolder !== "all" && activeFolder !== "__none__" && it.folderId !== activeFolder) {
        return false;
      }
      if (q) {
        const fName = folderMap.get(it.folderId)?.name ?? "";
        const hay = `${it.title} ${it.channel} ${it.url} ${it.memo} ${fName}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const sortMode = state.settings.sort;
    const sorted = [...filtered].sort((a, b) => {
      if (sortMode === "newest") return (b.createdAt || 0) - (a.createdAt || 0);
      if (sortMode === "oldest") return (a.createdAt || 0) - (b.createdAt || 0);
      if (sortMode === "title") return (a.title || "").localeCompare(b.title || "", "ko");
      return (a.order ?? 0) - (b.order ?? 0);
    });

    return {
      platformCounts: pCounts,
      streamerList: sList,
      streamerCounts: sCounts,
      unassignedStreamerCount: noStreamer,
      folderCounts: fCounts,
      unassignedFolderCount: noFolder,
      filteredItems: sorted,
    };
  }, [state, folderMap, searchQuery, activePlatform, activeStreamer, activeFolder]);

  const handleOpenItem = async (item: WatchlistItem) => {
    if (item.isLocal) {
      if (onOpenLocal) {
        await onOpenLocal(item);
        return;
      }
      try {
        await apiRequest("/api/watchlist/open-local", { method: "POST", body: { path: item.url } });
      } catch (err: any) {
        showToast(err?.message || "로컬 파일을 열 수 없습니다.", "err");
      }
      return;
    }
    window.open(item.url, "_blank", "noopener,noreferrer");
  };

  const handleCopyItem = async (item: WatchlistItem) => {
    const ok = await copyTextWithFallback(item.url);
    showToast(ok ? "주소를 복사했습니다." : "클립보드 복사 실패", ok ? "ok" : "warn");
  };

  const handleRefetch = async (item: WatchlistItem) => {
    setRefetchingIds((p) => ({ ...p, [item.id]: true }));
    try {
      await apiRequest(`/api/watchlist/items/${encodeURIComponent(item.id)}/refetch`, {
        method: "POST",
      });
      showToast("메타데이터를 갱신했습니다.", "ok");
      void reload();
    } catch (err: any) {
      showToast(err?.message || "갱신 실패", "err");
    } finally {
      setRefetchingIds((p) => ({ ...p, [item.id]: false }));
    }
  };

  const handleDelete = async (item: WatchlistItem) => {
    const origIdx = Math.max(0, state.items.findIndex((x) => x.id === item.id));
    const clearPending = () =>
      setPendingDeleteIds((p) => {
        const rest = { ...p };
        delete rest[item.id];
        return rest;
      });
    setPendingDeleteIds((p) => ({ ...p, [item.id]: true }));
    try {
      await apiRequest(`/api/watchlist/items/${encodeURIComponent(item.id)}`, { method: "DELETE" });
      await reload();
      clearPending();
      showToast(`삭제됨: ${(item.title || item.url).slice(0, 28)}`, "ok", {
        durationMs: 5500,
        action: {
          label: "되돌리기",
          onClick: () => {
            void apiRequest("/api/watchlist/items/restore", {
              method: "POST",
              body: { item, index: origIdx },
            }).then(() => reload());
          },
        },
      });
    } catch (err: any) {
      clearPending();
      showToast(err?.message || "삭제 실패", "err");
    }
  };

  const handleReorder = async (sourceId: string, targetId: string, insertBefore: boolean) => {
    try {
      await apiRequest("/api/watchlist/items/reorder", {
        method: "POST",
        body: { source_id: sourceId, target_id: targetId, insert_before: insertBefore },
      });
      void reload();
    } catch (err: any) {
      showToast(err?.message || "순서 변경 실패", "err");
    }
  };

  const handleDropItemToStreamer = async (itemId: string, streamer: string) => {
    try {
      await apiRequest(`/api/watchlist/items/${encodeURIComponent(itemId)}`, {
        method: "PUT",
        body: { channel: streamer },
      });
      showToast(streamer ? `'${streamer}' 스트리머로 이동했습니다.` : "스트리머 지정을 해제했습니다.", "ok");
      void reload();
    } catch (err: any) {
      showToast(err?.message || "이동 실패", "err");
    }
  };

  const handleDropItemToFolder = async (itemId: string, folderId: string) => {
    try {
      await apiRequest(`/api/watchlist/items/${encodeURIComponent(itemId)}`, {
        method: "PUT",
        body: { folderId },
      });
      const fname = folderId ? folderMap.get(folderId)?.name : "";
      showToast(fname ? `'${fname}' 폴더로 이동했습니다.` : "미분류로 이동했습니다.", "ok");
      void reload();
    } catch (err: any) {
      showToast(err?.message || "폴더 이동 실패", "err");
    }
  };

  const handleSortChange = async (sort: WatchlistSort) => {
    try {
      await apiRequest("/api/watchlist/settings", { method: "POST", body: { sort } });
      void reload();
    } catch (err: any) {
      showToast(err?.message || "정렬 저장 실패", "err");
    }
  };

  const handleToggleView = async () => {
    const nextView: WatchlistViewMode = state.settings.view === "grid" ? "list" : "grid";
    try {
      await apiRequest("/api/watchlist/settings", { method: "POST", body: { view: nextView } });
      void reload();
    } catch (err: any) {
      showToast(err?.message || "보기 전환 실패", "err");
    }
  };

  const handleExportJson = () => {
    const blob = new Blob([JSON.stringify(state, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    const today = new Date().toISOString().slice(0, 10);
    a.href = url;
    a.download = `볼_영상_목록_백업_${today}.json`;
    a.click();
    URL.revokeObjectURL(url);
    showToast("JSON 백업을 내보냈습니다.", "ok");
  };

  const handleImportJsonFile = async (file: File) => {
    try {
      const parsed = JSON.parse(await file.text());
      const doImport = async (mode: "merge" | "replace") => {
        const res = await apiRequest<{ imported?: number; total?: number }>("/api/watchlist/import", {
          method: "POST",
          body: { data: parsed, mode },
        });
        showToast(`${res.imported ?? 0}개 가져옴 (총 ${res.total ?? 0}개)`, "ok");
        void reload();
      };

      if (state.items.length > 0) {
        setConfirmState({
          open: true,
          title: "JSON 백업 가져오기",
          message: `현재 ${state.items.length}개의 항목이 있습니다.\n기존 목록에 병합(Merge)할까요? (취소 후 교체 원할 시 기존 항목을 먼저 비우세요)`,
          confirmLabel: "병합하여 가져오기",
          onConfirm: () => void doImport("merge"),
        });
      } else {
        await doImport("replace");
      }
    } catch (err: any) {
      showToast(err?.message || "올바른 JSON 백업 파일이 아닙니다.", "err");
    }
  };

  const viewMode: WatchlistViewMode = state.settings.view === "grid" ? "grid" : "list";
  const allowReorder =
    state.settings.sort === "manual" &&
    activePlatform === "all" &&
    activeStreamer === "all" &&
    activeFolder === "all" &&
    !searchQuery.trim();

  return (
    <div className="flex flex-col gap-3">
      <WatchlistQuickAdd
        folders={state.folders}
        channelOptions={channelOptions}
        activeStreamer={activeStreamer}
        activeFolder={activeFolder}
        autoAddOnPaste={state.settings.auto_add_on_paste}
        isActive={isActive}
        isBlocked={() => isBlocked() || Boolean(editingItem) || folderModalOpen}
        onMutated={() => void reload()}
      />

      <WatchlistFilters
        platformCounts={platformCounts}
        activePlatform={activePlatform}
        onSelectPlatform={setActivePlatform}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        sortMode={(state.settings.sort as WatchlistSort) || "manual"}
        onSortChange={(s) => void handleSortChange(s)}
        viewMode={viewMode}
        onToggleView={() => void handleToggleView()}
        onCreateFolder={() => {
          setEditingFolder(null);
          setFolderModalOpen(true);
        }}
        onExportJson={handleExportJson}
        onImportJsonFile={(f) => void handleImportJsonFile(f)}
      />

      <WatchlistChips
        totalCount={state.items.length}
        streamerList={streamerList}
        streamerCounts={streamerCounts}
        unassignedStreamerCount={unassignedStreamerCount}
        activeStreamer={activeStreamer}
        onSelectStreamer={setActiveStreamer}
        onAddStreamer={() =>
          setPromptState({
            open: true,
            title: "스트리머 추가",
            label: "스트리머 / 채널 이름",
            placeholder: "예: zukivors",
            onSubmit: (val) => {
              const name = val.trim();
              if (!name) return;
              void apiRequest("/api/watchlist/streamers", { method: "POST", body: { name } })
                .then(() => reload())
                .catch((err: any) => showToast(err?.message || "추가 실패", "err"));
            },
          })
        }
        onRenameStreamer={(oldName) =>
          setPromptState({
            open: true,
            title: "스트리머 이름 변경",
            label: "새 이름",
            initialValue: oldName,
            onSubmit: (val) => {
              const next = val.trim();
              if (!next || next === oldName) return;
              void apiRequest("/api/watchlist/streamers/rename", {
                method: "PUT",
                body: { old_name: oldName, new_name: next },
              })
                .then(() => {
                  if (activeStreamer === oldName) setActiveStreamer(next);
                  return reload();
                })
                .catch((err: any) => showToast(err?.message || "수정 실패", "err"));
            },
          })
        }
        onDeleteStreamer={(name) =>
          setConfirmState({
            open: true,
            title: "스트리머 제거",
            message: `'${name}' 스트리머 태그를 목록과 항목에서 제거할까요?`,
            confirmLabel: "제거",
            danger: true,
            onConfirm: () => {
              void apiRequest(`/api/watchlist/streamers/${encodeURIComponent(name)}`, {
                method: "DELETE",
              }).then(() => {
                if (activeStreamer === name) setActiveStreamer("all");
                return reload();
              });
            },
          })
        }
        onDropItemToStreamer={(id, s) => void handleDropItemToStreamer(id, s)}
        folders={state.folders}
        folderCounts={folderCounts}
        unassignedFolderCount={unassignedFolderCount}
        activeFolder={activeFolder}
        onSelectFolder={setActiveFolder}
        onNewFolder={() => {
          setEditingFolder(null);
          setFolderModalOpen(true);
        }}
        onEditFolder={(f) => {
          setEditingFolder(f);
          setFolderModalOpen(true);
        }}
        onDeleteFolder={(f) =>
          setConfirmState({
            open: true,
            title: "폴더 삭제",
            message: `'${f.name}' 폴더를 삭제할까요? (내부 영상은 미분류로 남습니다)`,
            confirmLabel: "삭제",
            danger: true,
            onConfirm: () => {
              void apiRequest(`/api/watchlist/folders/${encodeURIComponent(f.id)}`, {
                method: "DELETE",
              }).then(() => {
                if (activeFolder === f.id) setActiveFolder("all");
                return reload();
              });
            },
          })
        }
        onDropItemToFolder={(id, fid) => void handleDropItemToFolder(id, fid)}
      />

      {filteredItems.length === 0 ? (
        hasLoaded ? (
          <div className="rounded-[var(--radius-lg)] border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] py-12 px-4 text-center">
            <p className="text-[14px] font-semibold text-[var(--text-secondary)] m-0">
              {state.items.length === 0 ? "아직 저장된 볼 영상이 없습니다" : "조건에 맞는 영상이 없습니다"}
            </p>
            <p className="text-[12px] text-[var(--text-tertiary)] mt-1 m-0">
              YouTube · Patreon · 녹화 파일 경로를 위 입력창에 붙여넣으면 자동으로 등록됩니다.
            </p>
          </div>
        ) : null
      ) : (
        <div
          className={cn(
            viewMode === "grid"
              ? "grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3"
              : "flex flex-col gap-2",
          )}
        >
          {filteredItems.map((it) => (
            <WatchlistCard
              key={it.id}
              item={it}
              folder={folderMap.get(it.folderId)}
              viewMode={viewMode}
              allowReorder={allowReorder}
              refetching={Boolean(refetchingIds[it.id])}
              onOpen={(x) => void handleOpenItem(x)}
              onFilterChannel={setActiveStreamer}
              onFilterPlatform={setActivePlatform}
              onFilterFolder={setActiveFolder}
              onRefetch={(x) => void handleRefetch(x)}
              onEdit={setEditingItem}
              onCopy={(x) => void handleCopyItem(x)}
              onDelete={(x) => void handleDelete(x)}
              onReorder={(src, tgt, before) => void handleReorder(src, tgt, before)}
            />
          ))}
        </div>
      )}

      <WatchlistEditModal
        item={editingItem}
        folders={state.folders}
        channelOptions={channelOptions}
        onClose={() => setEditingItem(null)}
        onSaved={() => void reload()}
      />
      <WatchlistFolderModal
        open={folderModalOpen}
        editingFolder={editingFolder}
        onClose={() => setFolderModalOpen(false)}
        onSaved={() => void reload()}
      />
      <ConfirmDialog state={confirmState} onClose={() => setConfirmState(null)} />
      <PromptDialog state={promptState} onClose={() => setPromptState(null)} />
    </div>
  );
}
