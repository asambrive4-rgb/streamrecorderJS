// 역할: 디스크 여유 공간 경고 배너 및 상태 알약 배지 컴포넌트

import { AppIcon, AppIcons } from "@/shared/components/ui";
import type { DiskSpace } from "@/webapp/types";

export function DiskBanner({
  disk,
  thresholdGb,
  activeWarning,
}: {
  disk: DiskSpace | undefined;
  thresholdGb: number;
  activeWarning?: string | null;
}) {
  const freeGb = Number(disk?.free_gb ?? 0);
  const lowDisk = disk && Number.isFinite(freeGb) && freeGb < thresholdGb;
  const warningText = activeWarning || (lowDisk ? `저장 공간 여유가 부족합니다 (${freeGb.toFixed(1)} GB 남음, 권장 ${thresholdGb} GB 이상).` : "");

  return (
    <>
      {warningText && (
        <div className="flex items-center gap-2 px-3 py-2 rounded-[var(--radius-md)] border border-[var(--amber-border)] bg-[var(--status-amber-tint)] text-[var(--status-amber-text)] text-[12.5px] font-medium">
          <AppIcon icon={AppIcons.alert} size="md" />
          <span>{warningText}</span>
        </div>
      )}
    </>
  );
}

export function DiskPill({
  disk,
  thresholdGb,
}: {
  disk: DiskSpace | undefined;
  thresholdGb: number;
}) {
  const freeGb = Number(disk?.free_gb ?? 0);
  const low = disk && Number.isFinite(freeGb) && freeGb < thresholdGb;
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11.5px] font-semibold tabular border ${
        low
          ? "bg-[var(--status-amber-tint)] border-[var(--amber-border)] text-[var(--status-amber-text)]"
          : "bg-[var(--bg-inset)] border-[var(--border)] text-[var(--text-secondary)]"
      }`}
    >
      <AppIcon icon={AppIcons.hardDrive} size="xs" />
      <span>여유 {Number.isFinite(freeGb) ? `${freeGb.toFixed(1)} GB` : "-"}</span>
    </span>
  );
}
