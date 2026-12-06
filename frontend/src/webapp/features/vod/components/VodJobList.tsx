// 역할: VOD 다운로드 대기열 목록 및 작업 상태/제어 카드 컴포넌트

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
import { formatBytes, formatSpeed, formatVodDate } from "@/shared/utils/format";
import type { VodJobItem } from "@/webapp/types";

interface VodJobListProps {
  jobs: VodJobItem[];
  maxConcurrent: number;
  hasFinishedJobs: boolean;
  onJobAction: (job: VodJobItem, action: "cancel" | "retry" | "open-folder" | "delete") => void | Promise<void>;
  onClearFinished: () => void | Promise<void>;
}

export function VodJobList({
  jobs,
  maxConcurrent,
  hasFinishedJobs,
  onJobAction,
  onClearFinished,
}: VodJobListProps) {
  const { showToast } = useToast();

  return (
    <Panel>
      <SectionHeader
        title="다운로드 대기열"
        description={`${jobs.length} · 동시 ${maxConcurrent}개 · 탭 닫아도 유지`}
        actions={
          <div className="flex items-center gap-1.5">
            <Button size="xs" variant="ghost" disabled={!hasFinishedJobs} onClick={() => void onClearFinished()}>
              완료 정리
            </Button>
            <Button
              size="xs"
              variant="secondary"
              onClick={() => void apiRequest("/api/files/open-folder", { method: "POST", body: {} })}
            >
              <AppIcon icon={AppIcons.folderOpen} size="xs" />
              저장 폴더
            </Button>
          </div>
        }
      />

      {jobs.length === 0 ? (
        <EmptyState title="대기 중인 VOD 다운로드가 없습니다." className="py-8" />
      ) : (
        <div className="flex flex-col gap-2">
          {jobs.map((job) => {
            const jb = JOB_STATUS_BADGE[job.status] ?? { label: job.status, tone: "muted" as const };
            const isActive = ACTIVE_JOB_STATUSES.has(job.status);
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
                      <span className="font-semibold text-[13px] truncate">{job.title}</span>
                    </div>
                    <div className="text-[11.5px] text-[var(--text-tertiary)] mt-0.5 tabular">
                      @{job.streamer_login} · {job.quality_label}
                      {job.started_at ? ` · ${formatVodDate(job.started_at)}` : ""}
                    </div>
                  </div>

                  <div className="flex items-center gap-1 shrink-0">
                    {isActive ? (
                      <Button size="xs" variant="danger" onClick={() => void onJobAction(job, "cancel")}>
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
                            <AppIcon icon={AppIcons.bookmarkAdd} size="xs" />
                            볼 영상
                          </Button>
                        )}
                        {job.status === "completed" && (
                          <Button size="xs" variant="secondary" onClick={() => void onJobAction(job, "open-folder")}>
                            폴더
                          </Button>
                        )}
                        {(job.status === "failed" || job.status === "cancelled") && (
                          <Button size="xs" variant="secondary" onClick={() => void onJobAction(job, "retry")}>
                            <AppIcon icon={AppIcons.retry} size="xs" />
                            재시도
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
                    {pct.toFixed(1)}% · {formatSpeed(job.speed_bps)} ·{" "}
                    {formatBytes(job.file_size_bytes || job.downloaded_bytes)}
                  </span>
                </div>
                {job.disk_warning && (
                  <div className="text-[11.5px] text-[var(--status-amber-text)]">{job.disk_warning}</div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </Panel>
  );
}
