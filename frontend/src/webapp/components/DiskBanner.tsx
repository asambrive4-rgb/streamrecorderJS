import { AlertTriangle, HardDrive } from "lucide-react";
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
          <AlertTriangle className="w-4 h-4 shrink-0" />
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
      <HardDrive className="w-3 h-3" />
      <span>여유 {Number.isFinite(freeGb) ? `${freeGb.toFixed(1)} GB` : "-"}</span>
    </span>
  );
}
