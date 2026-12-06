// 역할: 볼 영상 목록의 항목/폴더/정렬/드래그 이동/백업 입출력 액션 및 상태 관리 훅

import { useState } from "react";
import { apiRequest } from "@/shared/api/client";
import type { ConfirmDialogState } from "@/shared/components/ui/Modal";
import { useToast } from "@/shared/components/ui/ToastProvider";
import { copyTextWithFallback } from "@/shared/utils/format";
import type {
  WatchlistFolder,
  WatchlistItem,
  WatchlistSort,
  WatchlistState,
  WatchlistViewMode,
} from "../watchlistHelpers";

export function useWatchlistActions({
  state,
  folderMap,
  reload,
  onOpenLocal,
  setConfirmState,
}: {
  state: WatchlistState;
  folderMap: Map<string, WatchlistFolder>;
  reload: () => Promise<void>;
  onOpenLocal?: (item: WatchlistItem) => Promise<void> | void;
  setConfirmState: (next: ConfirmDialogState | null) => void;
}) {
  const { showToast } = useToast();
  const [pendingDeleteIds, setPendingDeleteIds] = useState<Record<string, true>>({});
  const [refetchingIds, setRefetchingIds] = useState<Record<string, boolean>>({});

  const handleOpenItem = async (item: WatchlistItem) => {
    if (item.isLocal) {
      if (onOpenLocal) {
        await onOpenLocal(item);
        return;
      }
      try {
        await apiRequest("/api/watchlist/open-local", { method: "POST", body: { path: item.url } });
      } catch (err: unknown) {
        showToast(err instanceof Error ? err.message : "로컬 파일을 열 수 없습니다.", "err");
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
      await apiRequest(`/api/watchlist/items/${encodeURIComponent(item.id)}/refetch`, { method: "POST" });
      showToast("메타데이터를 갱신했습니다.", "ok");
      void reload();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "갱신 실패", "err");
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
    } catch (err: unknown) {
      clearPending();
      showToast(err instanceof Error ? err.message : "삭제 실패", "err");
    }
  };

  const handleReorder = async (sourceId: string, targetId: string, insertBefore: boolean) => {
    try {
      await apiRequest("/api/watchlist/items/reorder", {
        method: "POST",
        body: { source_id: sourceId, target_id: targetId, insert_before: insertBefore },
      });
      void reload();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "순서 변경 실패", "err");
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
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "이동 실패", "err");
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
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "폴더 이동 실패", "err");
    }
  };

  const handleSortChange = async (sort: WatchlistSort) => {
    try {
      await apiRequest("/api/watchlist/settings", { method: "POST", body: { sort } });
      void reload();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "정렬 저장 실패", "err");
    }
  };

  const handleToggleView = async () => {
    const nextView: WatchlistViewMode = state.settings.view === "grid" ? "list" : "grid";
    try {
      await apiRequest("/api/watchlist/settings", { method: "POST", body: { view: nextView } });
      void reload();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "보기 전환 실패", "err");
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
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "올바른 JSON 백업 파일이 아닙니다.", "err");
    }
  };

  return {
    pendingDeleteIds,
    refetchingIds,
    handleOpenItem,
    handleCopyItem,
    handleRefetch,
    handleDelete,
    handleReorder,
    handleDropItemToStreamer,
    handleDropItemToFolder,
    handleSortChange,
    handleToggleView,
    handleExportJson,
    handleImportJsonFile,
  };
}
