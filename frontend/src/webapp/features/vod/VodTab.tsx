// 역할: VOD 복구 탭의 SullyGnome 링크 입력·분석 오케스트레이션 및 대기열/카드 목록 배치 컴포넌트

import React, { useMemo, useState } from "react";
import { apiRequest } from "@/shared/api/client";
import { AppIcon, AppIcons, Button, Input, Panel, Textarea } from "@/shared/components/ui";
import { useToast } from "@/shared/components/ui/ToastProvider";
import { ACTIVE_JOB_STATUSES } from "@/shared/constants/jobStatus";
import { DiskBanner, DiskPill } from "@/webapp/components/DiskBanner";
import type { UnifiedState, VodCardItem, VodJobItem } from "@/webapp/types";
import { VodCardList } from "./components/VodCardList";
import { VodJobList } from "./components/VodJobList";

const SULLY_STREAM_RE = /sullygnome\.com\/channel\/[a-zA-Z0-9_]+.*\/stream\/\d+/i;

const STATUS_RANK: Record<string, number> = {
  downloading: 0,
  muxing: 0,
  preparing: 1,
  queued: 2,
  failed: 3,
  cancelled: 4,
  completed: 5,
};

export function VodTab({
  state,
  onRefreshState,
}: {
  state: UnifiedState;
  onRefreshState: () => void;
}) {
  const { showToast } = useToast();
  const [linksText, setLinksText] = useState("");
  const [customSgId, setCustomSgId] = useState("");
  const [analyzing, setAnalyzing] = useState(false);
  const [selectedQualities, setSelectedQualities] = useState<Record<string, string>>({});

  const activeJobWarning = useMemo(
    () =>
      state.vod_jobs.find((j) => ACTIVE_JOB_STATUSES.has(j.status) && j.disk_warning)?.disk_warning ||
      state.vod_cards.find((c) => c.disk_warning)?.disk_warning ||
      null,
    [state.vod_jobs, state.vod_cards],
  );

  const sortedJobs = useMemo(() => {
    return [...state.vod_jobs].sort((a, b) => {
      const ra = STATUS_RANK[a.status] ?? 9;
      const rb = STATUS_RANK[b.status] ?? 9;
      if (ra !== rb) return ra - rb;
      if (ra <= 2) return (a.created_at || 0) - (b.created_at || 0);
      return (b.updated_at || b.created_at || 0) - (a.updated_at || a.created_at || 0);
    });
  }, [state.vod_jobs]);

  const hasFinishedJobs = state.vod_jobs.some((j) => !ACTIVE_JOB_STATUSES.has(j.status));
  const maxConcurrent = Number(state.config?.vod_max_concurrent || 1);

  const runAnalyze = async (rawText: string) => {
    const clean = rawText.trim();
    if (!clean) {
      showToast("SullyGnome 방송 링크를 입력하세요.", "warn");
      return;
    }
    setAnalyzing(true);
    try {
      const autoEnqueue = state.config?.vod_auto_enqueue !== false;
      const res = await apiRequest<{ accepted?: number; invalid?: string[] }>("/api/vod/analyze", {
        method: "POST",
        body: { text: clean, auto_enqueue: autoEnqueue },
      });
      setLinksText("");
      const inv = res.invalid?.length ? ` (무시됨 ${res.invalid.length}줄)` : "";
      showToast(`VOD 링크 ${res.accepted ?? 0}건 분석 시작${inv}`, "ok");
      onRefreshState();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "분석 실패", "err");
    } finally {
      setAnalyzing(false);
    }
  };

  const handlePaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const pasted = (e.clipboardData?.getData("text") || "").trim();
    if (!pasted || !SULLY_STREAM_RE.test(pasted)) return;
    const el = e.currentTarget;
    const replacesAll = !el.value.trim() || (el.selectionStart === 0 && el.selectionEnd === el.value.length);
    if (replacesAll) {
      e.preventDefault();
      setLinksText(pasted);
      void runAnalyze(pasted);
    }
  };

  const openSullyGnome = (id: string) => {
    window.open(`https://sullygnome.com/channel/${encodeURIComponent(id)}/streams`, "_blank", "noopener,noreferrer");
  };

  const handleCustomSgSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const id = customSgId.trim().toLowerCase();
    if (!/^[a-z0-9_]{2,25}$/.test(id)) {
      showToast("유효한 트위치 ID (영문/숫자/_ 2~25자)를 입력하세요.", "warn");
      return;
    }
    openSullyGnome(id);
    setCustomSgId("");
  };

  const handleEnqueueFromCard = async (card: VodCardItem) => {
    const chosenId = selectedQualities[card.key] || card.default_quality || card.qualities[0]?.id;
    const qObj = card.qualities.find((q) => q.id === chosenId) || card.qualities[0];
    if (!qObj) {
      showToast("다운로드 가능한 화질 정보가 없습니다.", "warn");
      return;
    }
    try {
      await apiRequest("/api/vod/downloads", {
        method: "POST",
        body: {
          card_key: card.key,
          streamer_login: card.streamer_login,
          streamer_display_name: card.streamer_display_name,
          title: card.title,
          started_at: card.started_at,
          duration_seconds: card.duration_seconds,
          quality_id: qObj.id,
          quality_label: qObj.label,
          m3u8_url: qObj.url,
          unmuted_m3u8_url: qObj.unmuted_url ?? null,
          is_muted_source: Boolean(qObj.is_muted_source),
        },
      });
      showToast(`대기열에 추가됨: ${card.title.slice(0, 32)}`, "ok");
      onRefreshState();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "대기열 추가 실패", "err");
    }
  };

  const handleJobAction = async (job: VodJobItem, action: "cancel" | "retry" | "open-folder" | "delete") => {
    try {
      if (action === "delete") {
        await apiRequest(`/api/vod/downloads/${encodeURIComponent(job.id)}`, { method: "DELETE" });
      } else {
        await apiRequest(`/api/vod/downloads/${encodeURIComponent(job.id)}/${action}`, { method: "POST" });
      }
      onRefreshState();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "작업 처리 실패", "err");
    }
  };

  return (
    <div className="flex flex-col gap-3">
      <DiskBanner disk={state.disk} thresholdGb={30} activeWarning={activeJobWarning} />

      <div className="grid grid-cols-1 md:grid-cols-[290px_1fr] gap-3 items-start">
        <div className="flex flex-col gap-3">
          <Panel>
            <div className="flex items-center justify-between gap-2">
              <strong className="text-[13.5px]">SullyGnome 바로가기</strong>
              <DiskPill disk={state.disk} thresholdGb={30} />
            </div>
            <div className="flex flex-wrap gap-1.5">
              {state.streamers.map((s) => (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => openSullyGnome(s.id)}
                  className="px-2.5 py-1.5 rounded-[var(--radius-sm)] bg-[var(--bg-inset)] hover:bg-[var(--accent-container)] hover:text-[var(--accent-on-container)] text-[12px] font-semibold inline-flex items-center gap-1 transition-colors cursor-pointer"
                >
                  <span>{s.name || s.id}</span>
                  <AppIcon icon={AppIcons.externalLink} size="xs" className="opacity-60" />
                </button>
              ))}
            </div>
            <form onSubmit={handleCustomSgSubmit} className="flex gap-1.5">
              <Input
                uiSize="sm"
                type="text"
                value={customSgId}
                onChange={(e) => setCustomSgId(e.target.value)}
                placeholder="직접 트위치 ID 입력"
                className="flex-1 min-w-0"
              />
              <Button type="submit" size="sm" variant="secondary">
                열기
              </Button>
            </form>
          </Panel>

          <Panel>
            <strong className="text-[13.5px]">VOD 링크 분석 · 다운로드</strong>
            <Textarea
              rows={5}
              value={linksText}
              onChange={(e) => setLinksText(e.target.value)}
              onPaste={handlePaste}
              placeholder="SullyGnome 방송 URL을 붙여넣으세요 (줄바꿈으로 다중 입력)"
              className="font-mono text-[12px] resize-y"
            />
            <div className="flex items-center justify-between gap-2">
              <Button size="sm" variant="ghost" onClick={() => setLinksText("")} disabled={!linksText}>
                비우기
              </Button>
              <Button size="sm" variant="primary" disabled={analyzing} onClick={() => void runAnalyze(linksText)}>
                {analyzing ? "분석 중..." : "상태 판별 · 다운로드 시작"}
              </Button>
            </div>
          </Panel>
        </div>

        <div className="flex flex-col gap-3 min-w-0">
          <VodJobList
            jobs={sortedJobs}
            maxConcurrent={maxConcurrent}
            hasFinishedJobs={hasFinishedJobs}
            onJobAction={handleJobAction}
            onClearFinished={() =>
              apiRequest("/api/vod/downloads/clear-finished", { method: "POST" }).then(() => onRefreshState())
            }
          />
          <VodCardList
            cards={state.vod_cards}
            jobs={state.vod_jobs}
            selectedQualities={selectedQualities}
            onSelectQuality={(cardKey, qualityId) =>
              setSelectedQualities((prev) => ({ ...prev, [cardKey]: qualityId }))
            }
            onEnqueueCard={handleEnqueueFromCard}
            onDeleteCard={(cardKey) =>
              apiRequest(`/api/vod/cards/${encodeURIComponent(cardKey)}`, { method: "DELETE" }).then(() =>
                onRefreshState(),
              )
            }
            onClearCards={() =>
              apiRequest("/api/vod/cards/clear", { method: "POST" }).then(() => onRefreshState())
            }
          />
        </div>
      </div>
    </div>
  );
}
