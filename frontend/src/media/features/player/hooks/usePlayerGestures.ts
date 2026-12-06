// 역할: 터치 더블탭·가로 시크·세로 볼륨/밝기 제스처 및 키보드 단축키 제어 훅

import React, { useEffect, useRef, useState } from "react";
import { apiRequest } from "@/shared/api/client";
import { formatDuration } from "@/shared/utils/format";
import type { MediaPrefs, MediaVideoItem } from "@/media/types";
import {
  DOUBLE_TAP_WINDOW_MS,
  EDGE_GUARD_PX,
  GESTURE_DEADZONE_PX,
  SPEEDS,
  type DoubleTapRippleState,
  type GestureFeedbackState,
} from "../playerUtils";

interface VideoGestureSession {
  pointerId: number;
  pointerType: string;
  startX: number;
  startY: number;
  rect: DOMRect;
  nearEdge: boolean;
  axis: null | "ignore" | "seek" | "volume" | "brightness";
  startTime: number;
  targetTime: number;
  startVolume: number;
  startBrightness: number;
  side: "left" | "right";
}

export function usePlayerGestures({
  videoItem,
  stageRef,
  videoRef,
  volume,
  brightness,
  playbackRate,
  hudVisible,
  isHudLocked,
  moreMenuOpen,
  setMoreMenuOpen,
  setVolume,
  setIsMuted,
  setPlaybackRate,
  setBrightness,
  updateInputMode,
  getEffectiveDuration,
  seekToSafe,
  saveProgress,
  scheduleVolumeSave,
  showHud,
  hideHud,
  showMiniOsdText,
  togglePlayQuiet,
  toggleFullscreen,
  handleUnlockTemp,
  requestPreviewFrame,
  onClose,
  onPrefsUpdated,
}: {
  videoItem: MediaVideoItem;
  stageRef: React.RefObject<HTMLDivElement | null>;
  videoRef: React.RefObject<HTMLVideoElement | null>;
  volume: number;
  brightness: number;
  playbackRate: number;
  hudVisible: boolean;
  isHudLocked: boolean;
  moreMenuOpen: boolean;
  setMoreMenuOpen: React.Dispatch<React.SetStateAction<boolean>>;
  setVolume: React.Dispatch<React.SetStateAction<number>>;
  setIsMuted: React.Dispatch<React.SetStateAction<boolean>>;
  setPlaybackRate: React.Dispatch<React.SetStateAction<number>>;
  setBrightness: React.Dispatch<React.SetStateAction<number>>;
  updateInputMode: (mode: "mouse" | "touch") => void;
  getEffectiveDuration: () => number;
  seekToSafe: (targetSec: number) => number | null;
  saveProgress: (force?: boolean, useBeacon?: boolean) => void;
  scheduleVolumeSave: (nextVol: number) => void;
  showHud: (autoHide?: boolean) => void;
  hideHud: () => void;
  showMiniOsdText: (msg: string) => void;
  togglePlayQuiet: () => void;
  toggleFullscreen: () => Promise<void>;
  handleUnlockTemp: () => void;
  requestPreviewFrame: (sec: number, onFrameUrl?: (url: string) => void) => void;
  onClose: () => void;
  onPrefsUpdated: (next: MediaPrefs) => void;
}) {
  const [doubleTapRipple, setDoubleTapRipple] = useState<DoubleTapRippleState | null>(null);
  const [gestureFeedback, setGestureFeedback] = useState<GestureFeedbackState | null>(null);

  const touchPointersRef = useRef<Set<number>>(new Set());
  const lastTapRef = useRef<{ time: number; side: "left" | "right" | null; accumSec: number }>({
    time: 0,
    side: null,
    accumSec: 0,
  });
  const singleTapTimerRef = useRef<number | null>(null);
  const rippleTimerRef = useRef<number | null>(null);
  const gestureHideTimerRef = useRef<number | null>(null);
  const videoGestureRef = useRef<VideoGestureSession | null>(null);

  // PC Keyboard controls
  useEffect(() => {
    if (!videoItem) return;
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;

      const v = videoRef.current;
      if (!v) return;
      const key = e.key;

      if (key === "Escape") {
        e.preventDefault();
        if (moreMenuOpen) {
          setMoreMenuOpen(false);
          return;
        }
        if (!document.fullscreenElement) {
          saveProgress(true);
          onClose();
        }
        return;
      }

      if (key === "ArrowLeft" || key === "ArrowRight") {
        e.preventDefault();
        const base = e.ctrlKey ? 60 : e.shiftKey ? 30 : 5;
        const delta = key === "ArrowLeft" ? -base : base;
        const next = seekToSafe(v.currentTime + delta);
        if (next !== null) {
          saveProgress(false);
          showMiniOsdText(`${delta > 0 ? `+${delta}` : delta}초 · ${formatDuration(next)}`);
        }
        return;
      }

      if (key === " " || key === "k" || key === "K") {
        e.preventDefault();
        togglePlayQuiet();
        showMiniOsdText(v.paused ? "재생" : "일시정지");
        return;
      }

      if (key === "ArrowUp" || key === "ArrowDown") {
        e.preventDefault();
        const nextVol = Math.min(1, Math.max(0, v.volume + (key === "ArrowUp" ? 0.05 : -0.05)));
        v.volume = nextVol;
        v.muted = nextVol === 0;
        setVolume(nextVol);
        setIsMuted(v.muted);
        scheduleVolumeSave(nextVol);
        showMiniOsdText(`볼륨 ${Math.round(nextVol * 100)}%`);
        return;
      }

      if (key === "m" || key === "M") {
        e.preventDefault();
        v.muted = !v.muted;
        setIsMuted(v.muted);
        showMiniOsdText(v.muted ? "음소거" : `음소거 해제 (${Math.round(v.volume * 100)}%)`);
        return;
      }

      if (key === "f" || key === "F") {
        if (e.repeat) return;
        e.preventDefault();
        void toggleFullscreen();
        return;
      }

      if (key === "[" || key === "]") {
        e.preventDefault();
        const curIdx = SPEEDS.indexOf(playbackRate);
        const idx = curIdx >= 0 ? curIdx : 0;
        const nextIdx = key === "[" ? Math.max(0, idx - 1) : Math.min(SPEEDS.length - 1, idx + 1);
        const nextRate = SPEEDS[nextIdx];
        v.playbackRate = nextRate;
        setPlaybackRate(nextRate);
        void apiRequest<{ prefs?: MediaPrefs }>("/api/prefs", {
          method: "POST",
          body: { playbackRate: nextRate },
        }).then((r) => r?.prefs && onPrefsUpdated(r.prefs));
        showMiniOsdText(`${nextRate}x 속도`);
        return;
      }

      if (key === "Home" || key === "0") {
        e.preventDefault();
        seekToSafe(0);
        saveProgress(true);
        showMiniOsdText("처음부터 (00:00)");
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    videoItem,
    videoRef,
    moreMenuOpen,
    setMoreMenuOpen,
    playbackRate,
    setPlaybackRate,
    setVolume,
    setIsMuted,
    onClose,
    onPrefsUpdated,
    saveProgress,
    scheduleVolumeSave,
    seekToSafe,
    showMiniOsdText,
    toggleFullscreen,
    togglePlayQuiet,
  ]);

  const triggerRipple = (side: "left" | "right", accumSec: number) => {
    const label = accumSec > 0 ? `+${accumSec}초` : `${accumSec}초`;
    setDoubleTapRipple({ side, label });
    if (rippleTimerRef.current) window.clearTimeout(rippleTimerRef.current);
    rippleTimerRef.current = window.setTimeout(() => setDoubleTapRipple(null), 480);
  };

  const handleVideoPointerDown = (e: React.PointerEvent<HTMLVideoElement>) => {
    const pType = e.pointerType || "mouse";
    updateInputMode(pType === "mouse" ? "mouse" : "touch");
    if (pType === "mouse") {
      if (e.button !== 0) return;
      videoGestureRef.current = {
        pointerId: e.pointerId,
        pointerType: "mouse",
        startX: e.clientX,
        startY: e.clientY,
        rect: stageRef.current?.getBoundingClientRect() || new DOMRect(),
        nearEdge: false,
        axis: null,
        startTime: 0,
        targetTime: 0,
        startVolume: volume,
        startBrightness: brightness,
        side: "left",
      };
      return;
    }

    touchPointersRef.current.add(e.pointerId);
    if (touchPointersRef.current.size > 1) {
      videoGestureRef.current = null;
      setGestureFeedback(null);
      return;
    }

    const rect = stageRef.current?.getBoundingClientRect() || new DOMRect();
    const nearEdge = e.clientY - rect.top < EDGE_GUARD_PX || rect.bottom - e.clientY < EDGE_GUARD_PX;
    const v = videoRef.current;

    videoGestureRef.current = {
      pointerId: e.pointerId,
      pointerType: pType,
      startX: e.clientX,
      startY: e.clientY,
      rect,
      nearEdge,
      axis: null,
      startTime: Number(v?.currentTime || 0),
      targetTime: Number(v?.currentTime || 0),
      startVolume: Number(v?.volume ?? volume),
      startBrightness: brightness,
      side: e.clientX - rect.left < rect.width * 0.5 ? "left" : "right",
    };
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // ignore
    }
  };

  const handleVideoPointerMove = (e: React.PointerEvent<HTMLVideoElement>) => {
    const g = videoGestureRef.current;
    if (!g || g.pointerId !== e.pointerId || g.pointerType === "mouse") return;
    if (isHudLocked) return;
    if (touchPointersRef.current.size > 1) {
      videoGestureRef.current = null;
      setGestureFeedback(null);
      return;
    }

    const dx = e.clientX - g.startX;
    const dy = e.clientY - g.startY;
    const dur = getEffectiveDuration();

    if (!g.axis) {
      if (Math.hypot(dx, dy) < GESTURE_DEADZONE_PX) return;
      if (Math.abs(dx) >= Math.abs(dy)) {
        if (dur <= 0) {
          g.axis = "ignore";
          return;
        }
        g.axis = "seek";
      } else {
        if (g.nearEdge) {
          g.axis = "ignore";
          return;
        }
        g.axis = g.side === "right" ? "volume" : "brightness";
      }
      if (singleTapTimerRef.current) {
        window.clearTimeout(singleTapTimerRef.current);
        singleTapTimerRef.current = null;
      }
    }

    if (g.axis === "ignore") return;

    if (g.axis === "seek") {
      const width = Math.max(200, g.rect.width || window.innerWidth);
      const spanSec = Math.min(Math.max(dur * 0.25, 30), 90);
      const target = Math.max(0, Math.min(dur, g.startTime + (dx / width) * spanSec));
      const delta = Math.round(target - g.startTime);
      g.targetTime = target;
      setGestureFeedback((prev) => ({
        kind: "seek",
        primary: formatDuration(target),
        secondary: delta >= 0 ? `+${delta}초` : `${delta}초`,
        ratio: null,
        imgUrl: prev?.kind === "seek" ? prev.imgUrl : null,
      }));
      requestPreviewFrame(target, (url) => {
        setGestureFeedback((prev) => (prev && prev.kind === "seek" ? { ...prev, imgUrl: url } : prev));
      });
    } else if (g.axis === "volume") {
      const spanPx = Math.max(180, (g.rect.height || window.innerHeight) * 0.55);
      const nextVol = Math.min(1, Math.max(0, g.startVolume + -dy / spanPx));
      if (videoRef.current) {
        videoRef.current.volume = nextVol;
        videoRef.current.muted = nextVol === 0;
      }
      setVolume(nextVol);
      setIsMuted(nextVol === 0);
      scheduleVolumeSave(nextVol);
      setGestureFeedback({
        kind: "volume",
        primary: `${Math.round(nextVol * 100)}%`,
        ratio: nextVol,
        muted: nextVol === 0,
      });
    } else if (g.axis === "brightness") {
      const spanPx = Math.max(180, (g.rect.height || window.innerHeight) * 0.55);
      const nextBri = Math.min(1.0, Math.max(0.25, g.startBrightness + -dy / spanPx));
      setBrightness(nextBri);
      setGestureFeedback({
        kind: "brightness",
        primary: `${Math.round(((nextBri - 0.25) / 0.75) * 100)}%`,
        ratio: (nextBri - 0.25) / 0.75,
      });
    }
  };

  const handleVideoPointerUp = (e: React.PointerEvent<HTMLVideoElement>) => {
    const g = videoGestureRef.current;
    if (e.pointerType !== "mouse") touchPointersRef.current.delete(e.pointerId);
    if (!g || g.pointerId !== e.pointerId) return;
    videoGestureRef.current = null;

    if (g.pointerType === "mouse") {
      if (Math.hypot(e.clientX - g.startX, e.clientY - g.startY) <= 12) {
        if (moreMenuOpen) setMoreMenuOpen(false);
        else togglePlayQuiet();
      }
      return;
    }

    if (isHudLocked) {
      lastTapRef.current = { time: 0, side: null, accumSec: 0 };
      if (singleTapTimerRef.current) {
        window.clearTimeout(singleTapTimerRef.current);
        singleTapTimerRef.current = null;
      }
      handleUnlockTemp();
      return;
    }

    if (g.axis === "seek") {
      seekToSafe(g.targetTime);
      saveProgress(true);
    }
    if (g.axis === "seek" || g.axis === "volume" || g.axis === "brightness") {
      if (gestureHideTimerRef.current) window.clearTimeout(gestureHideTimerRef.current);
      gestureHideTimerRef.current = window.setTimeout(() => setGestureFeedback(null), 550);
      return;
    }

    const relX = g.rect.width > 0 ? (e.clientX - g.rect.left) / g.rect.width : 0.5;
    const zone: "left" | "center" | "right" = relX < 0.35 ? "left" : relX > 0.65 ? "right" : "center";
    const now = Date.now();

    if (zone === "center") {
      lastTapRef.current = { time: 0, side: null, accumSec: 0 };
      if (hudVisible) hideHud();
      else showHud(true);
      return;
    }

    if (lastTapRef.current.side === zone && now - lastTapRef.current.time <= DOUBLE_TAP_WINDOW_MS) {
      if (singleTapTimerRef.current) {
        window.clearTimeout(singleTapTimerRef.current);
        singleTapTimerRef.current = null;
      }
      const step = zone === "left" ? -5 : 5;
      const nextAccum = lastTapRef.current.accumSec + step;
      lastTapRef.current = { time: now, side: zone, accumSec: nextAccum };
      if (videoRef.current && getEffectiveDuration() > 0) {
        const t = seekToSafe(videoRef.current.currentTime + step);
        if (t !== null) saveProgress(false);
      }
      triggerRipple(zone, nextAccum);
      return;
    }

    lastTapRef.current = { time: now, side: zone, accumSec: 0 };
    if (singleTapTimerRef.current) window.clearTimeout(singleTapTimerRef.current);
    singleTapTimerRef.current = window.setTimeout(() => {
      singleTapTimerRef.current = null;
      if (hudVisible) hideHud();
      else showHud(true);
    }, DOUBLE_TAP_WINDOW_MS);
  };

  const handleVideoPointerCancel = (e: React.PointerEvent<HTMLVideoElement>) => {
    touchPointersRef.current.delete(e.pointerId);
    videoGestureRef.current = null;
  };

  return {
    doubleTapRipple,
    gestureFeedback,
    handleVideoPointerDown,
    handleVideoPointerMove,
    handleVideoPointerUp,
    handleVideoPointerCancel,
  };
}
