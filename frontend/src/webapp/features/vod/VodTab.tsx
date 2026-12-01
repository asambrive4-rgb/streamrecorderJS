import React, { useMemo, useState } from "react";
import { BookmarkPlus, ExternalLink, FolderOpen, RotateCcw, Trash2, X } from "lucide-react";
import { apiRequest } from "@/shared/api/client";
import { Badge } from "@/shared/components/ui/Primitives";
import { Button } from "@/shared/components/ui/Button";
import { useToast } from "@/shared/components/ui/ToastProvider";
import { quickAddToWatchlist } from "@/shared/components/watchlist/watchlistHelpers";
import { cn } from "@/shared/utils/cn";
import { formatBytes, formatDuration, formatSpeed, formatVodDate } from "@/shared/utils/format";
import { DiskBanner, DiskPill } from "@/webapp/components/DiskBanner";
import type { UnifiedState, VodCardItem, VodJobItem } from "@/webapp/types";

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

const CARD_BADGE: Record<string, { label: string; tone: "muted" | "accent" | "green" | "amber" | "red" }> = {
  analyzing: { label: "분석 중", tone: "accent" },
  alive: { label: "생존", tone: "green" },
  muted: { label: "음소거", tone: "amber" },
  blocked_403: { label: "접근 제한", tone: "red" },
  expired: { label: "만료/불가", tone: "muted" },
};

const JOB_BADGE: Record<string, { label: string; tone: "muted" | "accent" | "green" | "amber" | "red" }> = {
  queued: { label: "대기 중", tone: "muted" },
  preparing: { label: "플레이리스트 분석", tone: "accent" },
  downloading: { label: "다운로드 중", tone: "accent" },
  muxing: { label: "MP4 병합 중", tone: "amber" },
  completed: { label: "완료", tone: "green" },
  failed: { label: "실패", tone: "red" },
  cancelled: { label: "취소됨", tone: "muted" },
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
      state.vod_jobs.find((j) => STATUS_RANK[j.status] <= 2 && j.disk_warning)?.disk_warning ||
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

  const hasFinishedJobs = state.vod_jobs.some((j) => (STATUS_RANK[j.status] ?? 9) >= 3);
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
    } catch (err: any) {
      showToast(err?.message || "분석 실패", "err");
    } finally {
      setAnalyzing(false);
    }
  };

  const handlePaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const pasted = (e.clipboardData?.getData("text") || "").trim();
    if (!pasted || !SULLY_STREAM_RE.test(pasted)) return;
    const el = e.currentTarget;
    const replacesAll =
      !el.value.trim() || (el.selectionStart === 0 && el.selectionEnd === el.value.length);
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
    } catch (err: any) {
      showToast(err?.message || "대기열 추가 실패", "err");
    }
  };

  const handleJobAction = async (job: VodJobItem, action: "cancel" | "retry" | "open-folder" | "delete") => {
    try {
      if (action === "delete") {
        await apiRequest(`/api/vod/downloads/${encodeURIComponent(job.id)}`, { method: "DELETE" });
      } else {
        await apiRequest(`/api/vod/downloads/${encodeURIComponent(job.id)}/${action}`, {
          method: "POST",
        });
      }
      onRefreshState();
    } catch (err: any) {
      showToast(err?.message || "작업 처리 실패", "err");
    }
  };

  return (
    <div className="flex flex-col gap-3">
      <DiskBanner disk={state.disk} thresholdGb={30} activeWarning={activeJobWarning} />

      <div className="grid grid-cols-1 md:grid-cols-[290px_1fr] gap-3 items-start">
        {/* Left Column: SullyGnome Launcher + Link Input */}
        <div className="flex flex-col gap-3">
          <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-3.5 flex flex-col gap-2.5">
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
                  className="px-2.5 py-1 rounded-full border border-[var(--border)] bg-[var(--bg-inset)] hover:border-[var(--accent)] text-[12px] font-semibold inline-flex items-center gap-1 cursor-pointer"
                >
                  <span>{s.name || s.id}</span>
                  <ExternalLink className="w-3 h-3 text-[var(--text-tertiary)]" />
                </button>
              ))}
            </div>
            <form onSubmit={handleCustomSgSubmit} className="flex gap-1.5">
              <input
                type="text"
                value={customSgId}
                onChange={(e) => setCustomSgId(e.target.value)}
                placeholder="직접 트위치 ID 입력"
                className="flex-1 min-w-0 h-8 px-2.5 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[12.5px] outline-none focus:border-[var(--accent)]"
              />
              <Button type="submit" size="sm" variant="secondary" className="h-8">
                열기
              </Button>
            </form>
          </section>

          <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-3.5 flex flex-col gap-2.5">
            <strong className="text-[13.5px]">VOD 링크 분석 · 다운로드</strong>
            <textarea
              rows={5}
              value={linksText}
              onChange={(e) => setLinksText(e.target.value)}
              onPaste={handlePaste}
              placeholder="SullyGnome 방송 URL을 붙여넣으세요 (줄바꿈으로 다중 입력)"
              className="w-full p-2.5 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] font-mono text-[12px] outline-none focus:border-[var(--accent)] resize-y"
            />
            <div className="flex items-center justify-between gap-2">
              <Button size="sm" variant="ghost" onClick={() => setLinksText("")} disabled={!linksText}>
                비우기
              </Button>
              <Button
                size="sm"
                variant="primary"
                disabled={analyzing}
                onClick={() => void runAnalyze(linksText)}
              >
                {analyzing ? "분석 중..." : "상태 판별 · 다운로드 시작"}
              </Button>
            </div>
          </section>
        </div>

        {/* Right Column: Download Queue + Analyzed Cards */}
        <div className="flex flex-col gap-3 min-w-0">
          {/* Queue */}
          <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-3.5 flex flex-col gap-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <strong className="text-[14px]">다운로드 대기열</strong>
                <span className="text-[12px] text-[var(--text-tertiary)] tabular">
                  {state.vod_jobs.length} · 동시 {maxConcurrent}개 · 탭 닫아도 유지
                </span>
              </div>
              <div className="flex items-center gap-1.5">
                <Button
                  size="xs"
                  variant="ghost"
                  disabled={!hasFinishedJobs}
                  onClick={() =>
                    void apiRequest("/api/vod/downloads/clear-finished", { method: "POST" }).then(() =>
                      onRefreshState(),
                    )
                  }
                >
                  완료 정리
                </Button>
                <Button
                  size="xs"
                  variant="secondary"
                  onClick={() =>
                    void apiRequest("/api/files/open-folder", { method: "POST", body: {} })
                  }
                >
                  <FolderOpen className="w-3 h-3" />
                  저장 폴더
                </Button>
              </div>
            </div>

            {sortedJobs.length === 0 ? (
              <div className="py-8 text-center text-[12.5px] text-[var(--text-tertiary)]">
                대기 중인 VOD 다운로드가 없습니다.
              </div>
            ) : (
              <div className="flex flex-col gap-2">
                {sortedJobs.map((job) => {
                  const jb = JOB_BADGE[job.status] ?? { label: job.status, tone: "muted" };
                  const isActive = (STATUS_RANK[job.status] ?? 9) <= 2;
                  const pct = Math.max(0, Math.min(100, Number(job.progress || 0)));
                  return (
                    <div
                      key={job.id}
                      className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-inset)] p-3 flex flex-col gap-2"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <Badge tone={jb.tone}>{jb.label}</Badge>
                            <span className="font-semibold text-[13px] truncate">{job.title}</span>
                          </div>
                          <div className="text-[11.5px] text-[var(--text-tertiary)] mt-0.5 tabular">
                            @{job.streamer_login} · {job.quality_label}
                            {job.started_at ? ` · ${formatVodDate(job.started_at)}` : ""}
                          </div>
                        </div>

                        <div className="flex items-center gap-1 shrink-0">
                          {isActive ? (
                            <Button
                              size="xs"
                              variant="danger"
                              onClick={() => void handleJobAction(job, "cancel")}
                            >
                              취소
                            </Button>
                          ) : (
                            <>
                              {job.status === "completed" && job.output_path && (
                                <Button
                                  size="xs"
                                  variant="ghost"
                                  onClick={() =>
                                    void quickAddToWatchlist(
                                      {
                                        url: job.output_path || "",
                                        title: job.title,
                                        channel: job.streamer_display_name || job.streamer_login,
                                        platform: "streamrecorderJS",
                                      },
                                      showToast,
                                    )
                                  }
                                >
                                  <BookmarkPlus className="w-3 h-3" />
                                  볼 영상
                                </Button>
                              )}
                              {job.status === "completed" && (
                                <Button
                                  size="xs"
                                  variant="secondary"
                                  onClick={() => void handleJobAction(job, "open-folder")}
                                >
                                  폴더
                                </Button>
                              )}
                              {(job.status === "failed" || job.status === "cancelled") && (
                                <Button
                                  size="xs"
                                  variant="secondary"
                                  onClick={() => void handleJobAction(job, "retry")}
                                >
                                  <RotateCcw className="w-3 h-3" />
                                  재시도
                                </Button>
                              )}
                              <Button
                                size="xs"
                                variant="ghost"
                                onClick={() => void handleJobAction(job, "delete")}
                              >
                                <Trash2 className="w-3 h-3" />
                              </Button>
                            </>
                          )}
                        </div>
                      </div>

                      <div className="h-1.5 rounded-full bg-[var(--bg-surface)] overflow-hidden">
                        <div
                          className={cn(
                            "h-full transition-all duration-150",
                            job.status === "completed"
                              ? "bg-[var(--status-green)]"
                              : job.status === "failed"
                                ? "bg-[var(--status-red)]"
                                : "bg-[var(--accent)]",
                          )}
                          style={{ width: `${pct}%` }}
                        />
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2 text-[11.5px] text-[var(--text-secondary)] tabular">
                        <span className={job.error ? "text-[var(--status-red-text)]" : ""}>
                          {job.error || job.phase_message}
                        </span>
                        <span>
                          {pct.toFixed(1)}% · {formatSpeed(job.speed_bps)} ·{" "}
                          {formatBytes(job.file_size_bytes || job.downloaded_bytes)}
                        </span>
                      </div>
                      {job.disk_warning && (
                        <div className="text-[11.5px] text-[var(--status-amber-text)]">
                          {job.disk_warning}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* Analyzed Broadcast Cards */}
          {state.vod_cards.length > 0 && (
            <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-3.5 flex flex-col gap-2.5">
              <div className="flex items-center justify-between">
                <strong className="text-[14px]">분석된 방송 ({state.vod_cards.length})</strong>
                <Button
                  size="xs"
                  variant="ghost"
                  onClick={() =>
                    void apiRequest("/api/vod/cards/clear", { method: "POST" }).then(() =>
                      onRefreshState(),
                    )
                  }
                >
                  목록 비우기
                </Button>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-2.5">
                {state.vod_cards.map((card) => {
                  const cb = CARD_BADGE[card.status] ?? { label: card.status, tone: "muted" };
                  const recoverable = card.status === "alive" || card.status === "muted";
                  const hasActiveJob = state.vod_jobs.some(
                    (j) => j.card_key === card.key && (STATUS_RANK[j.status] ?? 9) <= 2,
                  );
                  const chosenQuality =
                    selectedQualities[card.key] || card.default_quality || card.qualities[0]?.id || "";

                  return (
                    <div
                      key={card.key}
                      className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-inset)] p-3 flex flex-col gap-2"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <Badge tone={cb.tone}>{cb.label}</Badge>
                        <div className="flex items-center gap-1.5">
                          <a
                            href={card.source_url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-[11.5px] text-[var(--accent-text)] hover:underline"
                          >
                            원본 ↗
                          </a>
                          <button
                            type="button"
                            onClick={() =>
                              void apiRequest(`/api/vod/cards/${encodeURIComponent(card.key)}`, {
                                method: "DELETE",
                              }).then(() => onRefreshState())
                            }
                            className="p-0.5 text-[var(--text-tertiary)] hover:text-[var(--text-primary)] cursor-pointer"
                            aria-label="카드 삭제"
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>

                      <div className="font-semibold text-[13px] line-clamp-2">{card.title}</div>
                      <div className="text-[11.5px] text-[var(--text-tertiary)] tabular">
                        @{card.streamer_login}
                        {card.started_at ? ` · ${formatVodDate(card.started_at)}` : ""}
                        {card.duration_seconds ? ` · ${formatDuration(card.duration_seconds)}` : ""}
                        {card.estimated_size_gb ? ` · ~${card.estimated_size_gb.toFixed(1)} GB` : ""}
                      </div>

                      <div
                        className={cn(
                          "text-[11.5px]",
                          card.status === "muted"
                            ? "text-[var(--status-amber-text)]"
                            : card.status === "blocked_403"
                              ? "text-[var(--status-red-text)]"
                              : "text-[var(--text-secondary)]",
                        )}
                      >
                        {card.reason}
                      </div>

                      {card.disk_warning && (
                        <div className="text-[11.5px] text-[var(--status-amber-text)]">
                          {card.disk_warning}
                        </div>
                      )}

                      <div className="flex flex-wrap items-center gap-1.5 pt-1 mt-auto">
                        {recoverable && card.qualities.length > 0 && (
                          <select
                            value={chosenQuality}
                            onChange={(e) =>
                              setSelectedQualities((p) => ({ ...p, [card.key]: e.target.value }))
                            }
                            className="h-7 px-2 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-surface)] text-[12px]"
                          >
                            {card.qualities.map((q) => (
                              <option key={q.id} value={q.id}>
                                {q.label}
                              </option>
                            ))}
                          </select>
                        )}
                        <Button
                          size="xs"
                          variant="ghost"
                          onClick={() =>
                            void quickAddToWatchlist(
                              {
                                url: card.source_url,
                                title: card.title,
                                channel: card.streamer_display_name || card.streamer_login,
                                platform: "streamrecorderJS",
                              },
                              showToast,
                            )
                          }
                        >
                          + 볼 영상
                        </Button>
                        <Button
                          size="xs"
                          variant="primary"
                          className="ml-auto"
                          disabled={!recoverable || card.qualities.length === 0}
                          onClick={() => void handleEnqueueFromCard(card)}
                        >
                          {card.status === "analyzing"
                            ? "분석 중"
                            : !recoverable
                              ? "다운로드 불가"
                              : hasActiveJob
                                ? "추가 등록"
                                : "다운로드"}
                        </Button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
