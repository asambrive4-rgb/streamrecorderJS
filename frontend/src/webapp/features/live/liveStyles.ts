// 역할: 스트리머 상태별 1.5px 상태 링·배경·배지·아바타 스타일 매핑 유틸

import type { StreamerStatusKind } from "./liveState";

export function pad2(n: number): string {
  return String(Math.max(0, n)).padStart(2, "0");
}

export function getHeroBorderClass(status: StreamerStatusKind): string {
  switch (status) {
    case "recording":
      return "ring-[1.5px] ring-inset ring-[var(--danger-border-strong)]";
    case "waiting_connecting":
    case "waiting":
      return "ring-[1.5px] ring-inset ring-[var(--amber-border)]";
    case "live_unrecorded":
      return "ring-[1.5px] ring-inset ring-[var(--green-border)]";
    default:
      return "";
  }
}

function getStatusRingClass(status: StreamerStatusKind): string {
  switch (status) {
    case "recording":
      return "ring-[1.5px] ring-inset ring-[var(--danger-border-strong)]";
    case "waiting_connecting":
    case "waiting":
      return "ring-[1.5px] ring-inset ring-[var(--amber-border)]";
    case "live_unrecorded":
      return "ring-[1.5px] ring-inset ring-[var(--green-border)]";
    default:
      return "";
  }
}

export function getRowSurfaceClass(status: StreamerStatusKind, isSelected: boolean): string {
  const statusRing = getStatusRingClass(status);
  if (isSelected) {
    return statusRing
      ? `bg-[var(--accent)] ${statusRing}`
      : "bg-[var(--accent)]";
  }
  return statusRing
    ? `bg-[var(--bg-inset)] hover:bg-[var(--bg-inset-hover)] ${statusRing}`
    : "bg-[var(--bg-inset)] hover:bg-[var(--bg-inset-hover)]";
}

export function getRowRailClass(_status: StreamerStatusKind, _isSelected: boolean): string | null {
  void _status;
  void _isSelected;
  return null;
}

export function getSidebarBadge(
  status: StreamerStatusKind,
  isSelected = false,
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
        className: isSelected
          ? "bg-[var(--bg-surface)] text-[var(--status-amber-text)]"
          : "bg-[var(--status-amber-tint)] text-[var(--status-amber-text)]",
      };
    case "waiting":
      return {
        label: "대기",
        className: isSelected
          ? "bg-[var(--bg-surface)] text-[var(--status-amber-text)]"
          : "bg-[var(--status-amber-tint)] text-[var(--status-amber-text)]",
      };
    case "live_unrecorded":
      return {
        label: "LIVE",
        className: isSelected
          ? "bg-[var(--bg-surface)] text-[var(--status-green-text)]"
          : "bg-[var(--status-green-tint)] text-[var(--status-green-text)]",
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
      return "opacity-75";
    default:
      return "";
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
