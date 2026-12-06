// 역할: 미디어 플레이어 상수, 전역 입력모드 감지, 공용 상태 타입 및 방송 시각 포맷 유틸

export const SPEEDS = [1.0, 1.25, 1.5, 1.75, 2.0];
export const DOUBLE_TAP_WINDOW_MS = 280;
export const GESTURE_DEADZONE_PX = 14;
export const EDGE_GUARD_PX = 24;
export const HUD_HIDE_DELAY_MOUSE_MS = 1600;
export const HUD_HIDE_DELAY_TOUCH_MS = 2800;
export const PREVIEW_CACHE_MAX = 160;

export interface SeekPreviewState {
  visible: boolean;
  xPct: number;
  timeSec: number;
  imgUrl: string | null;
}

export interface GestureFeedbackState {
  kind: "seek" | "volume" | "brightness";
  primary: string;
  secondary?: string;
  ratio?: number | null;
  muted?: boolean;
  imgUrl?: string | null;
}

export interface DoubleTapRippleState {
  side: "left" | "right";
  label: string;
}

let lastInputMode: "mouse" | "touch" | null = null;
let pointerListenerAttached = false;

export function ensureGlobalPointerListener() {
  if (pointerListenerAttached || typeof window === "undefined" || typeof document === "undefined") {
    return;
  }
  pointerListenerAttached = true;
  document.addEventListener(
    "pointerdown",
    (e) => {
      if (!e.pointerType) return;
      lastInputMode = e.pointerType === "mouse" ? "mouse" : "touch";
    },
    { capture: true, passive: true },
  );
}

ensureGlobalPointerListener();

export function setLastInputMode(mode: "mouse" | "touch") {
  lastInputMode = mode;
}

export function getInitialInputMode(): "mouse" | "touch" {
  ensureGlobalPointerListener();
  if (lastInputMode) return lastInputMode;
  if (typeof window !== "undefined" && window.matchMedia?.("(pointer: coarse)")?.matches) {
    return "touch";
  }
  return "mouse";
}

export function __resetInputModeForTests() {
  lastInputMode = null;
}

export function formatBroadcastClock(startEpochMs: number, offsetSec: number): string {
  const d = new Date(startEpochMs + offsetSec * 1000);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("ko-KR", {
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    second: "2-digit",
  });
}
