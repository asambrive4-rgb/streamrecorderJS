// 역할: 앱 전역 토글 스위치 및 상태 배지 프리미티브 컴포넌트

import React from "react";
import * as SwitchPrimitive from "@radix-ui/react-switch";
import { cn } from "@/shared/utils/cn";

export interface SwitchProps {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  disabled?: boolean;
  id?: string;
  "aria-label"?: string;
}

export function Switch({ checked, onCheckedChange, disabled, id, ...props }: SwitchProps) {
  return (
    <SwitchPrimitive.Root
      id={id}
      checked={checked}
      onCheckedChange={onCheckedChange}
      disabled={disabled}
      aria-label={props["aria-label"]}
      className={cn(
        "relative inline-flex h-[26px] w-[46px] sm:h-[22px] sm:w-[38px] shrink-0 cursor-pointer items-center rounded-full border-0 transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-[var(--accent)] disabled:opacity-50 disabled:cursor-not-allowed",
        checked ? "bg-[var(--accent)]" : "bg-[var(--switch-off)]",
      )}
    >
      <SwitchPrimitive.Thumb
        className={cn(
          "pointer-events-none block h-[20px] w-[20px] sm:h-[16px] sm:w-[16px] rounded-full bg-white shadow-sm transition-transform duration-150",
          checked ? "translate-x-[22px] sm:translate-x-[18px]" : "translate-x-[2px]",
        )}
      />
    </SwitchPrimitive.Root>
  );
}

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  tone?: "muted" | "accent" | "red" | "green" | "amber";
}

export function Badge({ tone = "muted", className, children, ...props }: BadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 px-2 py-0.5 rounded-[var(--radius-xs)] text-[11.5px] font-semibold leading-tight whitespace-nowrap",
        tone === "muted" && "bg-[var(--bg-inset)] text-[var(--text-secondary)]",
        tone === "accent" && "bg-[var(--accent-tint)] text-[var(--accent-text)]",
        tone === "red" && "bg-[var(--status-red-tint)] text-[var(--status-red-text)]",
        tone === "green" && "bg-[var(--status-green-tint)] text-[var(--status-green-text)]",
        tone === "amber" && "bg-[var(--status-amber-tint)] text-[var(--status-amber-text)]",
        className,
      )}
      {...props}
    >
      {children}
    </span>
  );
}
