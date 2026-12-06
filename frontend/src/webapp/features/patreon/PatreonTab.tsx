// 역할: Patreon·YouTube 다운로더 탭의 URL 입력, 인증 패널 및 대기열/크리에이터 배치 컴포넌트

import React, { useMemo, useState } from "react";
import { apiRequest } from "@/shared/api/client";
import { Button, Panel, Textarea } from "@/shared/components/ui";
import { useToast } from "@/shared/components/ui/ToastProvider";
import { ACTIVE_JOB_STATUSES } from "@/shared/constants/jobStatus";
import { cn } from "@/shared/utils/cn";
import { formatTimeAgo } from "@/shared/utils/format";
import { DiskBanner, DiskPill } from "@/webapp/components/DiskBanner";
import type { PatreonJobItem, UnifiedState } from "@/webapp/types";
import { PatreonAuthPanel } from "./components/PatreonAuthPanel";
import { PatreonJobList } from "./components/PatreonJobList";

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
  const hasFinished = state.patreon_jobs.some((j) => !ACTIVE_JOB_STATUSES.has(j.status));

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
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "대기열 추가 실패", "err");
    } finally {
      setSubmitting(false);
    }
  };

  const handlePaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    if (state.config?.patreon_auto_enqueue === false) return;
    const pasted = (e.clipboardData?.getData("text") || "").trim();
    if (!pasted || !/(?:patreon\.com|youtube\.com|youtu\.be)\//i.test(pasted)) return;
    const el = e.currentTarget;
    const replacesAll = !el.value.trim() || (el.selectionStart === 0 && el.selectionEnd === el.value.length);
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
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "인증 요청 실패", "err");
    }
  };

  const handleJobAction = async (job: PatreonJobItem, action: "cancel" | "retry" | "open-folder" | "delete") => {
    try {
      if (action === "delete") {
        await apiRequest(`/api/patreon/downloads/${encodeURIComponent(job.id)}`, { method: "DELETE" });
      } else {
        await apiRequest(`/api/patreon/downloads/${encodeURIComponent(job.id)}/${action}`, { method: "POST" });
      }
      onRefreshState();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : "작업 처리 실패", "err");
    }
  };

  return (
    <div className="flex flex-col gap-3">
      <DiskBanner disk={pDisk} thresholdGb={10} />

      <div className="grid grid-cols-1 md:grid-cols-[290px_1fr] gap-3 items-start">
        <div className="flex flex-col gap-3">
          <PatreonAuthPanel auth={auth} onAuthAction={handleAuthAction} />

          <Panel className={cn(isAuthed ? "order-1" : "order-2")}>
            <div className="flex items-center justify-between gap-2">
              <strong className="text-[13.5px]">Patreon / YouTube URL 추가</strong>
              <DiskPill disk={pDisk} thresholdGb={10} />
            </div>
            <Textarea
              rows={5}
              value={linksText}
              onChange={(e) => setLinksText(e.target.value)}
              onPaste={handlePaste}
              placeholder="Patreon 또는 YouTube(영상/재생목록/채널) URL을 입력하세요 (줄바꿈 구분)"
              className="font-mono text-[12px] resize-y"
            />
            <div className="flex items-center justify-between gap-2">
              <Button size="sm" variant="ghost" onClick={() => setLinksText("")} disabled={!linksText}>
                비우기
              </Button>
              <Button size="sm" variant="primary" disabled={submitting} onClick={() => void enqueueUrls(linksText)}>
                {submitting ? "등록 중..." : "대기열 추가 · 다운로드 시작"}
              </Button>
            </div>
          </Panel>
        </div>

        <div className="flex flex-col gap-3 min-w-0">
          <PatreonJobList
            jobs={reversedJobs}
            hasFinished={hasFinished}
            onJobAction={handleJobAction}
            onAuthLogin={() => handleAuthAction("login")}
            onClearFinished={() =>
              apiRequest("/api/patreon/downloads/clear-finished", { method: "POST" }).then(() => onRefreshState())
            }
          />

          {state.patreon_creators.length > 0 && (
            <Panel className="gap-2">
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
                        <span className="text-[11.5px] text-[var(--text-tertiary)] tabular">({c.video_count}개)</span>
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
            </Panel>
          )}
        </div>
      </div>
    </div>
  );
}
