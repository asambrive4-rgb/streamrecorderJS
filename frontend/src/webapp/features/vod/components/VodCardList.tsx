// 역할: 분석된 VOD 방송 카드 그리드 및 화질 선택/다운로드 등록 컴포넌트

import { AppIcon, AppIcons, Badge, Button, IconButton, Panel, SectionHeader, Select } from "@/shared/components/ui";
import { useToast } from "@/shared/components/ui/ToastProvider";
import { quickAddToWatchlist } from "@/shared/components/watchlist/watchlistHelpers";
import { ACTIVE_JOB_STATUSES, VOD_CARD_STATUS_BADGE } from "@/shared/constants/jobStatus";
import { cn } from "@/shared/utils/cn";
import { formatDuration, formatVodDate } from "@/shared/utils/format";
import type { VodCardItem, VodJobItem } from "@/webapp/types";

interface VodCardListProps {
  cards: VodCardItem[];
  jobs: VodJobItem[];
  selectedQualities: Record<string, string>;
  onSelectQuality: (cardKey: string, qualityId: string) => void;
  onEnqueueCard: (card: VodCardItem) => void | Promise<void>;
  onDeleteCard: (cardKey: string) => void | Promise<void>;
  onClearCards: () => void | Promise<void>;
}

export function VodCardList({
  cards,
  jobs,
  selectedQualities,
  onSelectQuality,
  onEnqueueCard,
  onDeleteCard,
  onClearCards,
}: VodCardListProps) {
  const { showToast } = useToast();

  if (cards.length === 0) return null;

  return (
    <Panel>
      <SectionHeader
        title="분석된 방송"
        count={cards.length}
        actions={
          <Button size="xs" variant="ghost" onClick={() => void onClearCards()}>
            목록 비우기
          </Button>
        }
      />

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-2.5">
        {cards.map((card) => {
          const cb = VOD_CARD_STATUS_BADGE[card.status] ?? { label: card.status, tone: "muted" as const };
          const recoverable = card.status === "alive" || card.status === "muted";
          const hasActiveJob = jobs.some((j) => j.card_key === card.key && ACTIVE_JOB_STATUSES.has(j.status));
          const chosenQuality = selectedQualities[card.key] || card.default_quality || card.qualities[0]?.id || "";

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
                  <IconButton
                    aria-label="카드 삭제"
                    size="sm"
                    variant="ghost"
                    className="w-6 h-6"
                    onClick={() => void onDeleteCard(card.key)}
                  >
                    <AppIcon icon={AppIcons.close} size="sm" />
                  </IconButton>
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
                <div className="text-[11.5px] text-[var(--status-amber-text)]">{card.disk_warning}</div>
              )}

              <div className="flex flex-wrap items-center gap-1.5 pt-1 mt-auto">
                {recoverable && card.qualities.length > 0 && (
                  <Select
                    uiSize="sm"
                    value={chosenQuality}
                    onChange={(e) => onSelectQuality(card.key, e.target.value)}
                    className="w-auto h-7 text-[12px] bg-[var(--bg-surface)]"
                  >
                    {card.qualities.map((q) => (
                      <option key={q.id} value={q.id}>
                        {q.label}
                      </option>
                    ))}
                  </Select>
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
                  onClick={() => void onEnqueueCard(card)}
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
    </Panel>
  );
}
