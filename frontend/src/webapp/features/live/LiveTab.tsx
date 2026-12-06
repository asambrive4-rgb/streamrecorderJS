// 역할: 라이브 녹화 탭 오케스트레이터(스트리머 선택·녹화 제어·로그·모달 조율)

import { useEffect, useMemo, useState } from "react";
import { apiRequest } from "@/shared/api/client";
import { ConfirmDialog, type ConfirmDialogState, useToast } from "@/shared/components/ui";
import type { DashboardTab, RecordingSession, StreamerProfile, UnifiedState } from "@/webapp/types";
import { ActiveSessionsStrip, LiveLogPanel } from "./components/LiveLogPanel";
import { StreamerHeroPanel } from "./components/StreamerHeroPanel";
import { StreamerSidebar } from "./components/StreamerSidebar";
import {
  isSessionActivelyRecording,
  resolveStreamerStatus,
  sortStreamersByStatus,
  summarizeLiveCounts,
  type StreamerStatusKind,
} from "./liveState";
import { StreamerModal } from "./StreamerModal";

export function LiveTab({
  state,
  onOptimisticSelect,
  onJumpSettings,
  onRefreshState,
  onModalOpenChange,
}: {
  state: UnifiedState;
  onOptimisticSelect: (sid: string) => void;
  onJumpSettings: (tab: DashboardTab) => void;
  onRefreshState: () => void;
  onModalOpenChange?: (open: boolean) => void;
}) {
  const { showToast } = useToast();
  const [modalOpen, setModalOpen] = useState(false);
  const [editingStreamer, setEditingStreamer] = useState<StreamerProfile | null>(null);
  const [moreOpen, setMoreOpen] = useState(false);
  const [logsExpanded, setLogsExpanded] = useState(false);
  const [refreshingLive, setRefreshingLive] = useState(false);
  const [confirmState, setConfirmState] = useState<ConfirmDialogState | null>(null);

  useEffect(() => {
    onModalOpenChange?.(modalOpen);
  }, [modalOpen, onModalOpenChange]);

  const recMap = useMemo(() => {
    const m = new Map<string, RecordingSession>();
    for (const r of state.recordings) m.set(r.streamer_id, r);
    return m;
  }, [state.recordings]);

  const sortedStreamers = useMemo(
    () => sortStreamersByStatus(state.streamers, recMap),
    [state.streamers, recMap],
  );

  const counts = useMemo(
    () => summarizeLiveCounts(state.streamers, recMap),
    [state.streamers, recMap],
  );

  const selected = useMemo(
    () =>
      state.streamers.find((s) => s.id === state.selected_streamer_id) ||
      state.streamers[0] ||
      null,
    [state.streamers, state.selected_streamer_id],
  );

  const selectedRec = selected ? recMap.get(selected.id) ?? null : null;
  const selectedStatus: StreamerStatusKind = selected
    ? resolveStreamerStatus(selected, selectedRec)
    : "checking";

  const handleSelectStreamer = async (sid: string) => {
    onOptimisticSelect(sid);
    try {
      await apiRequest("/api/streamers/select", { method: "POST", body: { id: sid } });
    } catch (err: any) {
      showToast(err?.message || "스트리머 선택 실패", "err");
    }
  };

  const handleRefreshLive = async () => {
    setRefreshingLive(true);
    try {
      await apiRequest("/api/streamers/refresh-live", { method: "POST" });
      showToast("라이브 상태를 새로고침합니다.", "ok");
    } catch (err: any) {
      showToast(err?.message || "새로고침 실패", "err");
    } finally {
      window.setTimeout(() => setRefreshingLive(false), 600);
    }
  };

  const handleToggleRec = async (sid: string) => {
    const active = recMap.get(sid);
    const targetStreamer = state.streamers.find((s) => s.id === sid);
    try {
      if (active) {
        const activelyRecording = isSessionActivelyRecording(active);
        await apiRequest("/api/recording/stop", { method: "POST", body: { streamer_id: sid } });
        showToast(
          activelyRecording
            ? `@${sid} 녹화를 안전 종료합니다.`
            : `@${sid} 방송 대기를 취소합니다.`,
          "ok",
        );
      } else {
        await apiRequest("/api/recording/start", { method: "POST", body: { streamer_id: sid } });
        showToast(
          targetStreamer?.is_live === true
            ? `@${sid} 라이브 녹화를 시작합니다.`
            : `@${sid} 방송 시작 자동 대기를 시작합니다.`,
          "ok",
        );
      }
      onRefreshState();
    } catch (err: any) {
      showToast(err?.message || "녹화 제어 실패", "err");
    }
  };

  const handleSplit = async (sid: string) => {
    try {
      const res = await apiRequest<{ message?: string }>("/api/recording/split", {
        method: "POST",
        body: { streamer_id: sid },
      });
      showToast(res.message || "세그먼트를 분할했습니다.", "ok");
    } catch (err: any) {
      showToast(err?.message || "분할 실패", "err");
    }
  };

  const handleOpenFolder = async (sid: string) => {
    try {
      await apiRequest("/api/files/open-folder", { method: "POST", body: { streamer_id: sid } });
    } catch (err: any) {
      showToast(err?.message || "폴더 열기 실패", "err");
    }
  };

  const handleClearLogs = async () => {
    try {
      await apiRequest("/api/logs/clear", { method: "POST" });
      onRefreshState();
    } catch (err: any) {
      showToast(err?.message || "로그 지우기 실패", "err");
    }
  };

  const handleDeleteStreamer = (target: StreamerProfile) => {
    setConfirmState({
      open: true,
      title: "스트리머 삭제",
      message: `@${target.id} 스트리머 프로필을 삭제할까요?`,
      confirmLabel: "삭제",
      danger: true,
      onConfirm: () => {
        void apiRequest(`/api/streamers/${encodeURIComponent(target.id)}`, {
          method: "DELETE",
        })
          .then(() => {
            showToast("스트리머를 삭제했습니다.", "ok");
            onRefreshState();
          })
          .catch((err: any) => showToast(err?.message || "삭제 실패", "err"));
      },
    });
  };

  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-1 md:grid-cols-[276px_1fr] gap-3 items-start">
        <StreamerSidebar
          streamers={sortedStreamers}
          selectedId={selected?.id}
          recMap={recMap}
          counts={counts}
          refreshingLive={refreshingLive}
          onRefreshLive={() => void handleRefreshLive()}
          onOpenAddModal={() => {
            setEditingStreamer(null);
            setModalOpen(true);
          }}
          onSelectStreamer={(sid) => void handleSelectStreamer(sid)}
          onToggleRec={(sid) => void handleToggleRec(sid)}
        />

        <div className="flex flex-col gap-3 min-w-0">
          <StreamerHeroPanel
            selected={selected}
            selectedRec={selectedRec}
            selectedStatus={selectedStatus}
            config={state.config || {}}
            moreOpen={moreOpen}
            onMoreOpenChange={setMoreOpen}
            onOpenAddModal={() => {
              setEditingStreamer(null);
              setModalOpen(true);
            }}
            onEditStreamer={(s) => {
              setEditingStreamer(s);
              setModalOpen(true);
            }}
            onDeleteStreamer={handleDeleteStreamer}
            onToggleRec={(sid) => void handleToggleRec(sid)}
            onSplit={(sid) => void handleSplit(sid)}
            onOpenFolder={(sid) => void handleOpenFolder(sid)}
            onJumpSettings={onJumpSettings}
          />

          <LiveLogPanel
            logs={state.logs}
            expanded={logsExpanded}
            onToggleExpanded={() => setLogsExpanded((v) => !v)}
            onClearLogs={() => void handleClearLogs()}
          />

          <ActiveSessionsStrip
            recordings={state.recordings}
            selectedId={selected?.id}
            onSelectStreamer={(sid) => void handleSelectStreamer(sid)}
            onToggleRec={(sid) => void handleToggleRec(sid)}
          />
        </div>
      </div>

      <StreamerModal
        open={modalOpen}
        editing={editingStreamer}
        onClose={() => setModalOpen(false)}
        onSaved={onRefreshState}
      />
      <ConfirmDialog state={confirmState} onClose={() => setConfirmState(null)} />
    </div>
  );
}
