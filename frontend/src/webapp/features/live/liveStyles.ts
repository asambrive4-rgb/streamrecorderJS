// 역할: 스트리머 상태별 테두리·배경·배지·아바타 스타일 매핑 유틸

import type { StreamerStatusKind } from "./liveState";

export function pad2(n: number): string {
  return String(Math.max(0, n)).padStart(2, "0");
}

export function getHeroBorderClass(status: StreamerStatusKind): string {
  switch (status) {
    case "recording":
      return "border-[var(--danger-border-strong)]";
    case "waiting_connecting":
    case "waiting":
      return "border-[var(--amber-border)]";
    case "live_unrecorded":
      return "border-[var(--green-border)]";
    default:
      return "border-[var(--border)]";
  }
}

export function getRowSurfaceClass(status: StreamerStatusKind, isSelected: boolean): string {
  if (isSelected) {
    return "bg-[var(--bg-elevated)] ring-1 ring-inset ring-[var(--border-strong)]";
  }
  switch (status) {
    case "recording":
      return "bg-[var(--status-red-tint)]/45 hover:bg-[var(--status-red-tint)]/65";
    case "waiting_connecting":
    case "waiting":
      return "bg-[var(--status-amber-tint)]/35 hover:bg-[var(--status-amber-tint)]/55";
    case "live_unrecorded":
      return "bg-[var(--status-green-tint)]/35 hover:bg-[var(--status-green-tint)]/55";
    default:
      return "hover:bg-[var(--bg-surface-hover)]";
  }
}

export function getRowRailClass(status: StreamerStatusKind, isSelected: boolean): string | null {
  switch (status) {
    case "recording":
      return "bg-[var(--status-red)]";
    case "waiting_connecting":
    case "waiting":
      return "bg-[var(--status-amber)]";
    case "live_unrecorded":
      return "bg-[var(--status-green)]";
    default:
      return isSelected ? "bg-[var(--accent)]" : null;
  }
}

export function getSidebarBadge(
  status: StreamerStatusKind,
): { label: string; className: string } | null {
  switch (status) {
    case "recording":
      return {
        label: "REC",
        className: "bg-[var(--status-red)] text-white",
      };
    case "waiting_connecting":
      return {
        label: "연결",
        className:
          "bg-[var(--status-amber-tint)] text-[var(--status-amber-text)] border border-[var(--amber-border)]",
      };
    case "waiting":
      return {
        label: "대기",
        className:
          "bg-[var(--status-amber-tint)] text-[var(--status-amber-text)] border border-[var(--amber-border)]",
      };
    case "live_unrecorded":
      return {
        label: "LIVE",
        className:
          "bg-[var(--status-green-tint)] text-[var(--status-green-text)] border border-[var(--green-border)]",
      };
    default:
      return null;
  }
}

export function getAvatarRingClass(status: StreamerStatusKind): string {
  switch (status) {
    case "recording":
      return "ring-2 ring-[var(--status-red)]";
    case "waiting_connecting":
    case "waiting":
      return "ring-2 ring-[var(--status-amber)]";
    case "live_unrecorded":
      return "ring-2 ring-[var(--status-green)]";
    case "offline":
      return "border border-[var(--border)] opacity-75";
    default:
      return "border border-[var(--border)]";
  }
}

export function getAvatarDotClass(status: StreamerStatusKind): string | null {
  switch (status) {
    case "recording":
      return "bg-[var(--status-red)] rec-dot-pulse";
    case "waiting_connecting":
    case "waiting":
      return "bg-[var(--status-amber)]";
    case "live_unrecorded":
      return "bg-[var(--status-green)]";
    default:
      return null;
  }
}
