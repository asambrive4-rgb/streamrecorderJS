// 역할: Patreon/YouTube 다운로드 대기열 카드 목록 및 작업 제어 컴포넌트

import {
  AppIcon,
  AppIcons,
  Badge,
  Button,
  EmptyState,
  IconButton,
  Panel,
  ProgressBar,
  SectionHeader,
} from "@/shared/components/ui";
import { useToast } from "@/shared/components/ui/ToastProvider";
import { quickAddToWatchlist } from "@/shared/components/watchlist/watchlistHelpers";
import { ACTIVE_JOB_STATUSES, JOB_STATUS_BADGE } from "@/shared/constants/jobStatus";
import { apiRequest } from "@/shared/api/client";
import { cn } from "@/shared/utils/cn";
import type { PatreonJobItem } from "@/webapp/types";

const KIND_LABELS: Record<string, string> = {
  creator: "크리에이터",
  post: "게시물",
  video: "YouTube",
  playlist: "YouTube 재생목록",
  channel: "YouTube 채널",
  stream: "Patreaction",
};

interface PatreonJobListProps {
  jobs: PatreonJobItem[];
  hasFinished: boolean;
  onJobAction: (job: PatreonJobItem, action: "cancel" | "retry" | "open-folder" | "delete") => void | Promise<void>;
  onAuthLogin: () => void | Promise<void>;
  onClearFinished: () => void | Promise<void>;
}

export function PatreonJobList({
  jobs,
  hasFinished,
  onJobAction,
  onAuthLogin,
  onClearFinished,
}: PatreonJobListProps) {
  const { showToast } = useToast();

  return (
    <Panel>
      <SectionHeader
        title="Patreon 다운로드 대기열"
        count={jobs.length}
        actions={
          <div className="flex items-center gap-1.5">
            <Button size="xs" variant="ghost" disabled={!hasFinished} onClick={() => void onClearFinished()}>
              완료 정리
            </Button>
            <Button
              size="xs"
              variant="secondary"
              onClick={() => void apiRequest("/api/patreon/creators/open-folder", { method: "POST", body: {} })}
            >
              <AppIcon icon={AppIcons.folderOpen} size="xs" />
              저장 폴더
            </Button>
          </div>
        }
      />

      {jobs.length === 0 ? (
        <EmptyState title="대기 중인 Patreon 다운로드가 없습니다." className="py-8" />
      ) : (
        <div className="flex flex-col gap-2">
          {jobs.map((job) => {
            const jb = JOB_STATUS_BADGE[job.status] ?? { label: job.status, tone: "muted" as const };
            const isActive = ACTIVE_JOB_STATUSES.has(job.status);
            const kindLbl = KIND_LABELS[job.kind] ?? "오류";
            const isYoutube = job.source === "youtube";
            const isPatreaction = job.source === "patreaction";
            const pct = Math.max(0, Math.min(100, Number(job.progress || 0)));
            const progressTone =
              job.status === "completed" ? "green" : job.status === "failed" ? "red" : "accent";

            return (
              <div
                key={job.id}
                className={cn(
                  "rounded-[var(--radius-md)] bg-[var(--bg-inset)] p-3.5 flex flex-col gap-2",
                  isActive && "bg-[var(--accent-tint)]",
                  job.status === "failed" && "bg-[var(--status-red-tint)]/75",
                )}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge tone={jb.tone}>{jb.label}</Badge>
                      <Badge tone="muted">{kindLbl}</Badge>
                      <span className="font-semibold text-[13px] truncate">{job.title || job.url}</span>
                    </div>
                    <div className="text-[11.5px] text-[var(--text-tertiary)] mt-0.5 tabular">
                      {job.creator_name || "-"}
                      {job.total_items > 1 ? ` · 항목 ${job.current_item_index}/${job.total_items}` : ""}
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
                        <AppIcon icon={AppIcons.bookmarkAdd} size="xs" />
                        볼 영상
                      </Button>
                    )}
                    {isActive ? (
                      <Button size="xs" variant="danger" onClick={() => void onJobAction(job, "cancel")}>
                        취소
                      </Button>
                    ) : (
                      <>
                        {job.status === "failed" &&
                          job.error_code === "auth_required" &&
                          !isYoutube &&
                          !isPatreaction && (
                            <Button size="xs" variant="primary" onClick={() => void onAuthLogin()}>
                              인증 갱신
                            </Button>
                          )}
                        {(job.status === "failed" || job.status === "cancelled") && job.kind !== "invalid" && (
                          <Button size="xs" variant="secondary" onClick={() => void onJobAction(job, "retry")}>
                            <AppIcon icon={AppIcons.retry} size="xs" />
                            재시도
                          </Button>
                        )}
                        {job.status === "completed" && (
                          <Button size="xs" variant="secondary" onClick={() => void onJobAction(job, "open-folder")}>
                            폴더
                          </Button>
                        )}
                        <IconButton
                          aria-label="작업 삭제"
                          size="sm"
                          variant="ghost"
                          onClick={() => void onJobAction(job, "delete")}
                        >
                          <AppIcon icon={AppIcons.delete} size="xs" />
                        </IconButton>
                      </>
                    )}
                  </div>
                </div>

                <ProgressBar value={pct} tone={progressTone} />

                <div className="flex flex-wrap items-center justify-between gap-2 text-[11.5px] text-[var(--text-secondary)] tabular">
                  <span className={job.error ? "text-[var(--status-red-text)]" : ""}>
                    {job.error || job.phase_message}
                  </span>
                  <span>
                    {pct.toFixed(0)}% · 완료 {job.downloaded_count} · 건너뜀 {job.skipped_count}
                    {job.speed_text ? ` · ${job.speed_text}` : ""}
                    {job.size_text ? ` · ${job.size_text}` : ""}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Panel>
  );
}
