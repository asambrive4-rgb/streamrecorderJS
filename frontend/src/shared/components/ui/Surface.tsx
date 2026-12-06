// 역할: 카드·패널·섹션 헤더·빈 상태·진행률 바 공통 레이아웃 프리미티브

import React from "react";
import { cn } from "@/shared/utils/cn";

export function Panel({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section
      className={cn(
        "rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)]",
        className,
      )}
    >
      {children}
    </section>
  );
}

export function SectionHeader({
  title,
  count,
  description,
  actions,
  className,
}: {
  title: React.ReactNode;
  count?: React.ReactNode;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex items-center justify-between gap-2", className)}>
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <h3 className="m-0 text-[14px] font-bold text-[var(--text-primary)]">{title}</h3>
          {count !== undefined && count !== null && (
            <span className="text-[12px] text-[var(--text-tertiary)] tabular">{count}</span>
          )}
        </div>
        {description && (
          <p className="m-0 mt-0.5 text-[12px] text-[var(--text-tertiary)]">{description}</p>
        )}
      </div>
      {actions && <div className="flex items-center gap-1.5 shrink-0">{actions}</div>}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
  dashed = true,
  className,
}: {
  title: React.ReactNode;
  description?: React.ReactNode;
  action?: React.ReactNode;
  dashed?: boolean;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "rounded-[var(--radius-lg)] bg-[var(--bg-surface)] py-10 px-4 text-center",
        dashed
          ? "border border-dashed border-[var(--border-strong)]"
          : "border border-[var(--border)]",
        className,
      )}
    >
      <p className="m-0 text-[13.5px] font-semibold text-[var(--text-secondary)]">{title}</p>
      {description && (
        <p className="m-0 mt-1 text-[12px] text-[var(--text-tertiary)]">{description}</p>
      )}
      {action && <div className="mt-3 flex justify-center">{action}</div>}
    </div>
  );
}

export function ProgressBar({
  value,
  tone = "accent",
  className,
}: {
  value: number;
  tone?: "accent" | "green" | "amber" | "red";
  className?: string;
}) {
  const pct = Math.min(100, Math.max(0, Number(value || 0)));
  return (
    <div className={cn("h-1.5 rounded-full bg-[var(--bg-inset)] overflow-hidden", className)}>
      <div
        className={cn(
          "h-full transition-[width] duration-200",
          tone === "accent" && "bg-[var(--accent)]",
          tone === "green" && "bg-[var(--status-green)]",
          tone === "amber" && "bg-[var(--status-amber)]",
          tone === "red" && "bg-[var(--status-red)]",
        )}
        style={{ width: `${pct}%` }}
      />
    </div>
  );
}
