import React, { useMemo, useState } from "react";
import { BookmarkPlus, FolderOpen, RotateCcw, Trash2 } from "lucide-react";
import { apiRequest } from "@/shared/api/client";
import { Badge } from "@/shared/components/ui/Primitives";
import { Button } from "@/shared/components/ui/Button";
import { useToast } from "@/shared/components/ui/ToastProvider";
import { quickAddToWatchlist } from "@/shared/components/watchlist/watchlistHelpers";
import { cn } from "@/shared/utils/cn";
import { formatTimeAgo } from "@/shared/utils/format";
import { DiskBanner, DiskPill } from "@/webapp/components/DiskBanner";
import type { PatreonJobItem, UnifiedState } from "@/webapp/types";

const ACTIVE_PATREON = new Set(["queued", "preparing", "downloading", "muxing"]);

const JOB_BADGE: Record<string, { label: string; tone: "muted" | "accent" | "green" | "amber" | "red" }> = {
  queued: { label: "대기 중", tone: "muted" },
  preparing: { label: "분석 중", tone: "accent" },
  downloading: { label: "다운로드 중", tone: "accent" },
  muxing: { label: "MP4 병합", tone: "amber" },
  completed: { label: "완료", tone: "green" },
  failed: { label: "실패", tone: "red" },
  cancelled: { label: "취소됨", tone: "muted" },
};

export function PatreonTab({
  state,
  onRefreshState,
}: {
  state: UnifiedState;
  onRefreshState: () => void;
}) {
  const { showToast } = useToast();
  const [linksText, setLinksText] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const auth = state.patreon_auth;
  const pDisk = state.patreon_disk || state.disk;
  const isAuthed = Boolean(auth?.authenticated);
  const reversedJobs = useMemo(() => [...state.patreon_jobs].reverse(), [state.patreon_jobs]);
  const hasFinished = state.patreon_jobs.some((j) => !ACTIVE_PATREON.has(j.status));

  const enqueueUrls = async (rawText: string) => {
    const clean = rawText.trim();
    if (!clean) {
      showToast("Patreon 또는 YouTube URL을 입력하세요.", "warn");
      return;
    }
    setSubmitting(true);
    try {
      await apiRequest("/api/patreon/downloads", {
        method: "POST",
        body: {
          text: clean,
          skip_duplicates: state.config?.patreon_skip_duplicates ?? true,
          include_embeds: state.config?.patreon_include_embeds ?? true,
        },
      });
      setLinksText("");
      showToast("다운로드 대기열에 추가했습니다.", "ok");
      onRefreshState();
    } catch (err: any) {
      showToast(err?.message || "대기열 추가 실패", "err");
    } finally {
      setSubmitting(false);
    }
  };

  const handlePaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    if (state.config?.patreon_auto_enqueue === false) return;
    const pasted = (e.clipboardData?.getData("text") || "").trim();
    if (!pasted || !/(?:patreon\.com|youtube\.com|youtu\.be)\//i.test(pasted)) return;
    const el = e.currentTarget;
    const replacesAll =
      !el.value.trim() || (el.selectionStart === 0 && el.selectionEnd === el.value.length);
    if (replacesAll) {
      e.preventDefault();
      setLinksText(pasted);
      void enqueueUrls(pasted);
    }
  };

  const handleAuthAction = async (endpoint: "login" | "cancel-login" | "verify") => {
    try {
      await apiRequest(`/api/patreon/auth/${endpoint}`, { method: "POST" });
      onRefreshState();
    } catch (err: any) {
      showToast(err?.message || "인증 요청 실패", "err");
    }
  };

  const handleJobAction = async (job: PatreonJobItem, action: "cancel" | "retry" | "open-folder" | "delete") => {
    try {
      if (action === "delete") {
        await apiRequest(`/api/patreon/downloads/${encodeURIComponent(job.id)}`, { method: "DELETE" });
      } else {
        await apiRequest(`/api/patreon/downloads/${encodeURIComponent(job.id)}/${action}`, {
          method: "POST",
        });
      }
      onRefreshState();
    } catch (err: any) {
      showToast(err?.message || "작업 처리 실패", "err");
    }
  };

  const authCard = (
    <section
      className={cn(
        "rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-3.5",
        isAuthed ? "order-2" : "order-1",
      )}
    >
      {isAuthed ? (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <span className="w-2 h-2 rounded-full bg-[var(--status-green)] shrink-0" />
            <span className="text-[12.5px] font-semibold truncate">
              {auth.user_name || "Patreon"} 연동됨
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <Button size="xs" variant="ghost" onClick={() => void handleAuthAction("verify")}>
              확인
            </Button>
            <Button size="xs" variant="secondary" onClick={() => void handleAuthAction("login")}>
              재로그인
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-col gap-2.5">
          <div className="flex items-center justify-between gap-2">
            <strong className="text-[13.5px]">Patreon 계정 연동</strong>
            <Badge
              tone={
                auth?.status === "logging_in"
                  ? "accent"
                  : auth?.status === "expired"
                    ? "red"
                    : "amber"
              }
            >
              {auth?.status === "logging_in"
                ? "로그인 대기 중"
                : auth?.status === "expired"
                  ? "세션 만료"
                  : "인증 필요"}
            </Badge>
          </div>
          <p className="text-[12px] text-[var(--text-secondary)] m-0 leading-relaxed">
            {auth?.message || "전용 브라우저 창으로 Patreon에 로그인하면 자동으로 쿠키가 연동됩니다."}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            {auth?.status === "logging_in" ? (
              <Button size="sm" variant="danger" onClick={() => void handleAuthAction("cancel-login")}>
                로그인 창 닫기
              </Button>
            ) : (
              <Button size="sm" variant="primary" onClick={() => void handleAuthAction("login")}>
                {auth?.status === "expired" ? "인증 갱신 (다시 로그인)" : "Patreon 로그인"}
              </Button>
            )}
            <Button size="sm" variant="secondary" onClick={() => void handleAuthAction("verify")}>
              확인
            </Button>
          </div>
        </div>
      )}
    </section>
  );

  const inputCard = (
    <section
      className={cn(
        "rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-3.5 flex flex-col gap-2.5",
        isAuthed ? "order-1" : "order-2",
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <strong className="text-[13.5px]">Patreon / YouTube URL 추가</strong>
        <DiskPill disk={pDisk} thresholdGb={10} />
      </div>
      <textarea
        rows={5}
        value={linksText}
        onChange={(e) => setLinksText(e.target.value)}
        onPaste={handlePaste}
        placeholder="Patreon 또는 YouTube(영상/재생목록/채널) URL을 입력하세요 (줄바꿈 구분)"
        className="w-full p-2.5 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] font-mono text-[12px] outline-none focus:border-[var(--accent)] resize-y"
      />
      <div className="flex items-center justify-between gap-2">
        <Button size="sm" variant="ghost" onClick={() => setLinksText("")} disabled={!linksText}>
          비우기
        </Button>
        <Button
          size="sm"
          variant="primary"
          disabled={submitting}
          onClick={() => void enqueueUrls(linksText)}
        >
          {submitting ? "등록 중..." : "대기열 추가 · 다운로드 시작"}
        </Button>
      </div>
    </section>
  );

  return (
    <div className="flex flex-col gap-3">
      <DiskBanner disk={pDisk} thresholdGb={10} />

      <div className="grid grid-cols-1 md:grid-cols-[290px_1fr] gap-3 items-start">
        <div className="flex flex-col gap-3">
          {authCard}
          {inputCard}
        </div>

        <div className="flex flex-col gap-3 min-w-0">
          {/* Queue */}
          <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-3.5 flex flex-col gap-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <strong className="text-[14px]">Patreon 다운로드 대기열</strong>
                <span className="text-[12px] text-[var(--text-tertiary)] tabular">
                  {state.patreon_jobs.length}
                </span>
              </div>
              <div className="flex items-center gap-1.5">
                <Button
                  size="xs"
                  variant="ghost"
                  disabled={!hasFinished}
                  onClick={() =>
                    void apiRequest("/api/patreon/downloads/clear-finished", { method: "POST" }).then(
                      () => onRefreshState(),
                    )
                  }
                >
                  완료 정리
                </Button>
                <Button
                  size="xs"
                  variant="secondary"
                  onClick={() =>
                    void apiRequest("/api/patreon/creators/open-folder", { method: "POST", body: {} })
                  }
                >
                  <FolderOpen className="w-3 h-3" />
                  저장 폴더
                </Button>
              </div>
            </div>

            {reversedJobs.length === 0 ? (
              <div className="py-8 text-center text-[12.5px] text-[var(--text-tertiary)]">
                대기 중인 Patreon 다운로드가 없습니다.
              </div>
            ) : (
              <div className="flex flex-col gap-2">
                {reversedJobs.map((job) => {
                  const jb = JOB_BADGE[job.status] ?? { label: job.status, tone: "muted" };
                  const isActive = ACTIVE_PATREON.has(job.status);
                  const KIND_LABELS: Record<string, string> = {
                    creator: "크리에이터",
                    post: "게시물",
                    video: "YouTube",
                    playlist: "YouTube 재생목록",
                    channel: "YouTube 채널",
                    stream: "Patreaction",
                  };
                  const kindLbl = KIND_LABELS[job.kind] ?? "오류";
                  const isYoutube = job.source === "youtube";
                  const isPatreaction = job.source === "patreaction";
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
                            <Badge tone="muted">{kindLbl}</Badge>
                            <span className="font-semibold text-[13px] truncate">
                              {job.title || job.url}
                            </span>
                          </div>
                          <div className="text-[11.5px] text-[var(--text-tertiary)] mt-0.5 tabular">
                            {job.creator_name || "-"}
                            {job.total_items > 1
                              ? ` · 항목 ${job.current_item_index}/${job.total_items}`
                              : ""}
                          </div>
                          {job.current_item_title && (
                            <div className="text-[11.5px] text-[var(--text-secondary)] truncate mt-0.5">
                              현재: {job.current_item_title}
                            </div>
                          )}
                        </div>

                        <div className="flex items-center gap-1 shrink-0">
                          {job.url && job.kind !== "invalid" && (
                            <Button
                              size="xs"
                              variant="ghost"
                              onClick={() =>
                                void quickAddToWatchlist(
                                  {
                                    url: job.url,
                                    title: job.title,
                                    channel: job.creator_name,
                                    platform: isYoutube ? "youtube" : isPatreaction ? "other" : "patreon",
                                  },
                                  showToast,
                                )
                              }
                            >
                              <BookmarkPlus className="w-3 h-3" />
                              볼 영상
                            </Button>
                          )}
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
                              {job.status === "failed" && job.error_code === "auth_required" && !isYoutube && !isPatreaction && (
                                <Button
                                  size="xs"
                                  variant="primary"
                                  onClick={() => void handleAuthAction("login")}
                                >
                                  인증 갱신
                                </Button>
                              )}
                              {(job.status === "failed" || job.status === "cancelled") &&
                                job.kind !== "invalid" && (
                                  <Button
                                    size="xs"
                                    variant="secondary"
                                    onClick={() => void handleJobAction(job, "retry")}
                                  >
                                    <RotateCcw className="w-3 h-3" />
                                    재시도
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
                          {pct.toFixed(0)}% · 완료 {job.downloaded_count} · 건너뜀{" "}
                          {job.skipped_count}
                          {job.speed_text ? ` · ${job.speed_text}` : ""}
                          {job.size_text ? ` · ${job.size_text}` : ""}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* Recent Creators */}
          {state.patreon_creators.length > 0 && (
            <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-3.5 flex flex-col gap-2">
              <strong className="text-[14px]">최근 크리에이터</strong>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {state.patreon_creators.map((c) => (
                  <div
                    key={c.key}
                    className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-inset)] p-2.5 flex items-center justify-between gap-2"
                  >
                    <div className="min-w-0">
                      <div className="font-semibold text-[13px] truncate">
                        {c.name}{" "}
                        <span className="text-[11.5px] text-[var(--text-tertiary)] tabular">
                          ({c.video_count}개)
                        </span>
                      </div>
                      <div className="text-[11.5px] text-[var(--text-secondary)] truncate">
                        {formatTimeAgo(c.last_downloaded_at)} · {c.last_title}
                      </div>
                    </div>
                    <Button
                      size="xs"
                      variant="secondary"
                      onClick={() =>
                        void apiRequest("/api/patreon/creators/open-folder", {
                          method: "POST",
                          body: { folder: c.folder },
                        })
                      }
                    >
                      폴더 열기
                    </Button>
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
