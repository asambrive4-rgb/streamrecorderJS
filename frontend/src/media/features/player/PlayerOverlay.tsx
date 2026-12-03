import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  Expand,
  FastForward,
  Lock,
  Maximize,
  Minimize,
  MoreVertical,
  Pause,
  Play,
  Rewind,
  RotateCw,
  Shrink,
  Sun,
  Unlock,
  Volume2,
  VolumeX,
} from "lucide-react";
import { apiRequest } from "@/shared/api/client";
import { cn } from "@/shared/utils/cn";
import { formatBytes, formatDuration } from "@/shared/utils/format";
import type { MediaPrefs, MediaVideoItem } from "@/media/types";

const SPEEDS = [1.0, 1.25, 1.5, 1.75, 2.0];
const DOUBLE_TAP_WINDOW_MS = 280;
const GESTURE_DEADZONE_PX = 14;
const EDGE_GUARD_PX = 24;
const HUD_HIDE_DELAY_MOUSE_MS = 1600;
const HUD_HIDE_DELAY_TOUCH_MS = 2800;
const PREVIEW_CACHE_MAX = 160;

let lastInputMode: "mouse" | "touch" | null = null;
let pointerListenerAttached = false;

function ensureGlobalPointerListener() {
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

function getInitialInputMode(): "mouse" | "touch" {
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

function formatBroadcastClock(startEpochMs: number, offsetSec: number): string {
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

export function PlayerOverlay({
  videoItem,
  prefs,
  onClose,
  onDeleteVideo,
  onPrefsUpdated,
  onProgressUpdated,
}: {
  videoItem: MediaVideoItem | null;
  prefs: MediaPrefs;
  onClose: () => void;
  onDeleteVideo: (video: MediaVideoItem) => void;
  onPrefsUpdated: (next: MediaPrefs) => void;
  onProgressUpdated: (videoId: string, position: number, duration?: number) => void;
}) {
  if (!videoItem) return null;
  return (
    <PlayerSurface
      key={videoItem.id}
      videoItem={videoItem}
      prefs={prefs}
      onClose={onClose}
      onDeleteVideo={onDeleteVideo}
      onPrefsUpdated={onPrefsUpdated}
      onProgressUpdated={onProgressUpdated}
    />
  );
}

function PlayerSurface({
  videoItem,
  prefs,
  onClose,
  onDeleteVideo,
  onPrefsUpdated,
  onProgressUpdated,
}: {
  videoItem: MediaVideoItem;
  prefs: MediaPrefs;
  onClose: () => void;
  onDeleteVideo: (video: MediaVideoItem) => void;
  onPrefsUpdated: (next: MediaPrefs) => void;
  onProgressUpdated: (videoId: string, position: number, duration?: number) => void;
}) {
  const stageRef = useRef<HTMLDivElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const seekWrapRef = useRef<HTMLDivElement>(null);

  const [inputMode, setInputMode] = useState<"mouse" | "touch">(getInitialInputMode);
  const inputModeRef = useRef<"mouse" | "touch">(inputMode);
  const updateInputMode = useCallback((mode: "mouse" | "touch") => {
    lastInputMode = mode;
    inputModeRef.current = mode;
    setInputMode(mode);
  }, []);

  const [hudVisible, setHudVisible] = useState(true);
  const [isHudLocked, setIsHudLocked] = useState(false);
  const [showUnlockBtn, setShowUnlockBtn] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [mediaError, setMediaError] = useState<string | null>(null);
  const [currentTime, setCurrentTime] = useState(() => Number(videoItem.position || 0));
  const [duration, setDuration] = useState(() => Number(videoItem.duration || 0));
  const [volume, setVolume] = useState<number>(() => Number(prefs.volume ?? 1));
  const [isMuted, setIsMuted] = useState(false);
  const [playbackRate, setPlaybackRate] = useState<number>(() => Number(prefs.playbackRate ?? 1));
  const [brightness, setBrightness] = useState(1.0);
  const [videoFit, setVideoFit] = useState<"contain" | "cover">("contain");
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [moreMenuOpen, setMoreMenuOpen] = useState(false);
  const [isSeekingBar, setIsSeekingBar] = useState(false);
  const [dragTimeSec, setDragTimeSec] = useState<number | null>(null);

  // Overlays
  const [miniOsd, setMiniOsd] = useState<string | null>(null);
  const [doubleTapRipple, setDoubleTapRipple] = useState<{
    side: "left" | "right";
    label: string;
  } | null>(null);
  const [gestureFeedback, setGestureFeedback] = useState<{
    kind: "seek" | "volume" | "brightness";
    primary: string;
    secondary?: string;
    ratio?: number | null;
    muted?: boolean;
    imgUrl?: string | null;
  } | null>(null);

  // Seekbar preview state
  const [seekPreview, setSeekPreview] = useState<{
    visible: boolean;
    xPct: number;
    timeSec: number;
    imgUrl: string | null;
  }>({ visible: false, xPct: 0, timeSec: 0, imgUrl: null });

  const previewCacheRef = useRef<Map<number, string>>(new Map());
  const previewAbortRef = useRef<AbortController | null>(null);
  const previewDebounceRef = useRef<number | null>(null);

  const hudTimerRef = useRef<number | null>(null);
  const miniOsdTimerRef = useRef<number | null>(null);
  const unlockTimerRef = useRef<number | null>(null);
  const rippleTimerRef = useRef<number | null>(null);
  const gestureHideTimerRef = useRef<number | null>(null);
  const volSaveTimerRef = useRef<number | null>(null);
  const suppressMouseHudUntilRef = useRef(0);

  const pendingResumePosRef = useRef<number | null>(null);
  const lastSavedPosRef = useRef(0);
  const lastSavedAtRef = useRef(0);
  const isSeekingBarRef = useRef(false);
  const dragTargetSecRef = useRef<number | null>(null);
  const isMountedItemRef = useRef<MediaVideoItem>(videoItem);

  useEffect(() => {
    isMountedItemRef.current = videoItem;
  }, [videoItem]);

  const getEffectiveDuration = useCallback(() => {
    const v = videoRef.current;
    const vd = v && Number.isFinite(v.duration) && v.duration > 0 ? v.duration : 0;
    return vd || Number(videoItem.duration || 0);
  }, [videoItem.duration]);

  const showMiniOsdText = useCallback((msg: string) => {
    setMiniOsd(msg);
    if (miniOsdTimerRef.current) window.clearTimeout(miniOsdTimerRef.current);
    miniOsdTimerRef.current = window.setTimeout(() => setMiniOsd(null), 1300);
  }, []);

  const clearPreviewCache = useCallback(() => {
    if (previewDebounceRef.current) {
      window.clearTimeout(previewDebounceRef.current);
      previewDebounceRef.current = null;
    }
    if (previewAbortRef.current) {
      previewAbortRef.current.abort();
      previewAbortRef.current = null;
    }
    for (const url of previewCacheRef.current.values()) {
      URL.revokeObjectURL(url);
    }
    previewCacheRef.current.clear();
  }, []);

  const hideHud = useCallback(() => {
    if (hudTimerRef.current) {
      window.clearTimeout(hudTimerRef.current);
      hudTimerRef.current = null;
    }
    setHudVisible(false);
    setMoreMenuOpen(false);
  }, []);

  const showHud = useCallback(
    (autoHide = true) => {
      if (isHudLocked) return;
      setHudVisible(true);
      if (hudTimerRef.current) window.clearTimeout(hudTimerRef.current);
      if (autoHide && videoRef.current && !videoRef.current.paused) {
        const delay = inputModeRef.current === "touch" ? HUD_HIDE_DELAY_TOUCH_MS : HUD_HIDE_DELAY_MOUSE_MS;
        hudTimerRef.current = window.setTimeout(() => {
          if (!isSeekingBarRef.current && !moreMenuOpen) setHudVisible(false);
        }, delay);
      }
    },
    [isHudLocked, moreMenuOpen],
  );

  const scheduleVolumeSave = useCallback(
    (nextVol: number) => {
      if (volSaveTimerRef.current) window.clearTimeout(volSaveTimerRef.current);
      volSaveTimerRef.current = window.setTimeout(() => {
        void apiRequest<{ prefs?: MediaPrefs }>("/api/prefs", {
          method: "POST",
          body: { volume: Number(nextVol.toFixed(2)) },
        })
          .then((res) => {
            if (res?.prefs) onPrefsUpdated(res.prefs);
          })
          .catch(() => {});
      }, 300);
    },
    [onPrefsUpdated],
  );

  const saveProgress = useCallback(
    (force = false, useBeacon = false) => {
      const item = isMountedItemRef.current;
      const v = videoRef.current;
      if (!item || !v) return;
      // Guard against overwriting saved resume with 0 before pendingResumePos is applied
      if (pendingResumePosRef.current !== null && v.currentTime < 1) return;

      const now = Date.now();
      const pos = Math.max(0, Number(v.currentTime || 0));
      const dur = getEffectiveDuration();
      if (!force && now - lastSavedAtRef.current < 4500 && Math.abs(pos - lastSavedPosRef.current) < 2) {
        return;
      }
      lastSavedAtRef.current = now;
      lastSavedPosRef.current = pos;

      const payload = {
        id: item.id,
        position: Number(pos.toFixed(2)),
        duration: dur > 0 ? Number(dur.toFixed(2)) : undefined,
      };
      onProgressUpdated(item.id, payload.position, payload.duration);

      if (useBeacon && navigator.sendBeacon) {
        try {
          const blob = new Blob([JSON.stringify(payload)], { type: "application/json" });
          navigator.sendBeacon("/api/progress", blob);
          return;
        } catch {
          // fallback
        }
      }
      void apiRequest("/api/progress", { method: "POST", body: payload }).catch(() => {});
    },
    [getEffectiveDuration, onProgressUpdated],
  );

  const seekToSafe = useCallback(
    (targetSec: number): number | null => {
      const v = videoRef.current;
      if (!v) return null;
      const dur = getEffectiveDuration();
      let clamped = Math.max(0, dur > 0 ? Math.min(dur, targetSec) : targetSec);
      try {
        if (v.seekable && v.seekable.length > 0) {
          const maxSeekable = v.seekable.end(v.seekable.length - 1);
          if (Number.isFinite(maxSeekable) && maxSeekable > 0) {
            clamped = Math.min(clamped, maxSeekable);
          }
        }
      } catch {
        // ignore
      }
      v.currentTime = clamped;
      setCurrentTime(clamped);
      return clamped;
    },
    [getEffectiveDuration],
  );

  const applyPendingResume = useCallback(() => {
    const target = pendingResumePosRef.current;
    const v = videoRef.current;
    if (target === null || !v) return;
    if (v.readyState < 1) return;
    const dur = getEffectiveDuration();
    if (dur > 0 && target >= dur - 5) {
      pendingResumePosRef.current = null;
      return;
    }
    const applied = seekToSafe(target);
    if (applied !== null) {
      pendingResumePosRef.current = null;
      showMiniOsdText(`${formatDuration(applied)}에서 이어서 재생`);
    }
  }, [getEffectiveDuration, seekToSafe, showMiniOsdText]);

  const togglePlayQuiet = useCallback(() => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) {
      void v.play().catch(() => {});
    } else {
      v.pause();
    }
  }, []);

  const toggleFullscreen = useCallback(async () => {
    const stage = stageRef.current as (HTMLDivElement & { webkitRequestFullscreen?: () => Promise<void> }) | null;
    const v = videoRef.current as (HTMLVideoElement & { webkitEnterFullscreen?: () => void }) | null;
    suppressMouseHudUntilRef.current = Date.now() + 450;
    try {
      const doc = document as Document & {
        webkitFullscreenElement?: Element;
        webkitExitFullscreen?: () => Promise<void>;
      };
      const fsEl = document.fullscreenElement || doc.webkitFullscreenElement;
      if (!fsEl) {
        if (stage?.requestFullscreen) await stage.requestFullscreen();
        else if (stage?.webkitRequestFullscreen) await stage.webkitRequestFullscreen();
        else if (v?.webkitEnterFullscreen) v.webkitEnterFullscreen();
        if (inputModeRef.current === "touch" && screen.orientation && "lock" in screen.orientation) {
          try {
            await (screen.orientation as ScreenOrientation & { lock: (o: string) => Promise<void> }).lock("landscape");
          } catch {
            // ignore unsupported orientation lock
          }
        }
      } else {
        if (document.exitFullscreen) await document.exitFullscreen();
        else if (doc.webkitExitFullscreen) await doc.webkitExitFullscreen();
      }
    } catch {
      // ignore
    }
  }, []);

  const handleRotateToggle = async () => {
    showHud(true);
    try {
      const stage = stageRef.current as (HTMLDivElement & { webkitRequestFullscreen?: () => Promise<void> }) | null;
      const doc = document as Document & { webkitFullscreenElement?: Element };
      if (!document.fullscreenElement && !doc.webkitFullscreenElement) {
        if (stage?.requestFullscreen) await stage.requestFullscreen();
        else if (stage?.webkitRequestFullscreen) await stage.webkitRequestFullscreen();
      }
      const orient = screen.orientation as ScreenOrientation & { lock?: (o: string) => Promise<void> };
      if (!orient?.lock) {
        showMiniOsdText("회전 잠금이 지원되지 않는 기기입니다");
        return;
      }
      const next = orient.type?.startsWith("landscape") ? "portrait" : "landscape";
      await orient.lock(next);
    } catch {
      showMiniOsdText("회전 잠금이 지원되지 않는 기기입니다");
    }
  };

  // Lifecycle when PlayerSurface mounts for videoItem
  useEffect(() => {
    const v = videoRef.current;
    const pos = Number(videoItem.position || 0);
    const dur = Number(videoItem.duration || 0);
    pendingResumePosRef.current = pos >= 3 && (!dur || pos < dur - 5) ? pos : null;

    if (v) {
      v.volume = Math.min(1, Math.max(0, Number(prefs.volume ?? volume)));
      v.playbackRate = Number(prefs.playbackRate ?? playbackRate);
      v.src = videoItem.stream_url;
      v.load();
      void v.play().catch(() => {
        setIsLoading(false);
        showHud(false);
      });
    }

    return () => {
      saveProgress(true, true);
      clearPreviewCache();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [videoItem.id]);

  // Fullscreen listener + pagehide / visibilitychange save
  useEffect(() => {
    if (!videoItem) return;
    const onFsChange = () => {
      const doc = document as Document & { webkitFullscreenElement?: Element };
      const active = Boolean(document.fullscreenElement || doc.webkitFullscreenElement);
      setIsFullscreen(active);
      suppressMouseHudUntilRef.current = Date.now() + 450;
      if (!active && screen.orientation && "unlock" in screen.orientation) {
        try {
          screen.orientation.unlock();
        } catch {
          // ignore
        }
      }
    };
    const onVis = () => {
      if (document.hidden) saveProgress(true, true);
    };
    const onPageHide = () => saveProgress(true, true);

    document.addEventListener("fullscreenchange", onFsChange);
    document.addEventListener("webkitfullscreenchange", onFsChange);
    document.addEventListener("visibilitychange", onVis);
    window.addEventListener("pagehide", onPageHide);
    return () => {
      document.removeEventListener("fullscreenchange", onFsChange);
      document.removeEventListener("webkitfullscreenchange", onFsChange);
      document.removeEventListener("visibilitychange", onVis);
      window.removeEventListener("pagehide", onPageHide);
    };
  }, [videoItem, saveProgress]);

  // PC Keyboard controls (distraction-free: minimal miniOsd only)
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
    moreMenuOpen,
    playbackRate,
    onClose,
    onPrefsUpdated,
    saveProgress,
    scheduleVolumeSave,
    seekToSafe,
    showMiniOsdText,
    toggleFullscreen,
    togglePlayQuiet,
  ]);

  // Seekbar frame preview loader (2s quantized, 65ms debounce, 160-LRU cache)
  const requestPreviewFrame = useCallback(
    (sec: number, onFrameUrl?: (url: string) => void) => {
      const item = isMountedItemRef.current;
      if (!item) return;
      const bucket = Math.round(Math.max(0, sec) / 2) * 2;
      const cached = previewCacheRef.current.get(bucket);
      if (cached) {
        previewCacheRef.current.delete(bucket);
        previewCacheRef.current.set(bucket, cached);
        if (onFrameUrl) onFrameUrl(cached);
        else setSeekPreview((p) => ({ ...p, imgUrl: cached }));
        return;
      }
      if (previewDebounceRef.current) window.clearTimeout(previewDebounceRef.current);
      previewDebounceRef.current = window.setTimeout(async () => {
        if (previewAbortRef.current) previewAbortRef.current.abort();
        const ctrl = new AbortController();
        previewAbortRef.current = ctrl;
        try {
          const res = await fetch(`${item.preview_url}?t=${bucket}`, { signal: ctrl.signal });
          if (!res.ok) return;
          const blob = await res.blob();
          if (isMountedItemRef.current?.id !== item.id) return;
          const objUrl = URL.createObjectURL(blob);
          const map = previewCacheRef.current;
          if (map.size >= PREVIEW_CACHE_MAX) {
            const oldestKey = map.keys().next().value;
            if (oldestKey !== undefined) {
              const oldUrl = map.get(oldestKey);
              if (oldUrl) URL.revokeObjectURL(oldUrl);
              map.delete(oldestKey);
            }
          }
          map.set(bucket, objUrl);
          if (onFrameUrl) onFrameUrl(objUrl);
          else setSeekPreview((p) => ({ ...p, imgUrl: objUrl }));
        } catch {
          // aborted or failed
        }
      }, 65);
    },
    [],
  );

  // Seekbar pointer handlers
  const updateSeekPreviewAtClientX = useCallback(
    (clientX: number) => {
      const el = seekWrapRef.current;
      const dur = getEffectiveDuration();
      if (!el || dur <= 0) return 0;
      const rect = el.getBoundingClientRect();
      const ratio = rect.width > 0 ? Math.min(1, Math.max(0, (clientX - rect.left) / rect.width)) : 0;
      const sec = ratio * dur;
      setSeekPreview((p) => ({ ...p, visible: true, xPct: ratio * 100, timeSec: sec }));
      requestPreviewFrame(sec);
      return sec;
    },
    [getEffectiveDuration, requestPreviewFrame],
  );

  // Touch Gestures & Video Surface Pointer Handling
  const touchPointersRef = useRef<Set<number>>(new Set());
  const lastTapRef = useRef<{ time: number; side: "left" | "right" | null; accumSec: number }>({
    time: 0,
    side: null,
    accumSec: 0,
  });
  const singleTapTimerRef = useRef<number | null>(null);
  const videoGestureRef = useRef<{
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
  } | null>(null);

  const triggerRipple = (side: "left" | "right", accumSec: number) => {
    const label = accumSec > 0 ? `+${accumSec}초` : `${accumSec}초`;
    setDoubleTapRipple({ side, label });
    if (rippleTimerRef.current) window.clearTimeout(rippleTimerRef.current);
    rippleTimerRef.current = window.setTimeout(() => setDoubleTapRipple(null), 480);
  };

  const handleUnlockTemp = () => {
    setShowUnlockBtn(true);
    if (unlockTimerRef.current) window.clearTimeout(unlockTimerRef.current);
    unlockTimerRef.current = window.setTimeout(() => setShowUnlockBtn(false), 2500);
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

    // Tap gesture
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

  const finishSeekDrag = useCallback(
    (e: React.PointerEvent<HTMLDivElement>, cancelled: boolean) => {
      if (!isSeekingBarRef.current) return;
      isSeekingBarRef.current = false;
      setIsSeekingBar(false);
      try {
        e.currentTarget.releasePointerCapture(e.pointerId);
      } catch {
        // ignore
      }
      if (!cancelled && dragTargetSecRef.current !== null) {
        seekToSafe(dragTargetSecRef.current);
        saveProgress(true);
      }
      dragTargetSecRef.current = null;
      setDragTimeSec(null);
      if (cancelled || inputModeRef.current === "touch" || e.pointerType !== "mouse") {
        setSeekPreview((p) => ({ ...p, visible: false }));
      }
      showHud(true);
    },
    [saveProgress, seekToSafe, showHud],
  );

  const mutedRanges = videoItem.muted_ranges;
  const inMutedZone = useMemo(() => {
    if (!mutedRanges?.length) return false;
    return mutedRanges.some(([s, e]) => currentTime >= s && currentTime <= e);
  }, [mutedRanges, currentTime]);

  const displayedTime = dragTimeSec ?? currentTime;
  const progressPct = duration > 0 ? Math.min(100, Math.max(0, (displayedTime / duration) * 100)) : 0;

  return (
    <div
      className="fixed inset-0 z-[100] bg-black text-white select-none overflow-hidden touch-none overscroll-none"
      style={{ height: "100dvh" }}
    >
      <div
        ref={stageRef}
        data-input-mode={inputMode}
        onPointerDownCapture={(e) => {
          if (e.pointerType) updateInputMode(e.pointerType === "mouse" ? "mouse" : "touch");
        }}
        onPointerMove={(e) => {
          if (e.pointerType !== "mouse") return;
          updateInputMode("mouse");
          if (Date.now() < suppressMouseHudUntilRef.current) return;
          if (e.movementX === 0 && e.movementY === 0) return;
          showHud(!isSeekingBarRef.current);
        }}
        onPointerLeave={(e) => {
          if (e.pointerType !== "mouse") return;
          if (Date.now() < suppressMouseHudUntilRef.current) return;
          if (isPlaying && !isSeekingBarRef.current) {
            setSeekPreview((p) => ({ ...p, visible: false }));
            hideHud();
          }
        }}
        className="relative w-full h-full flex items-center justify-center bg-black touch-none overscroll-none"
      >
        <video
          ref={videoRef}
          playsInline
          preload="metadata"
          onPointerDown={handleVideoPointerDown}
          onPointerMove={handleVideoPointerMove}
          onPointerUp={handleVideoPointerUp}
          onPointerCancel={(e) => {
            touchPointersRef.current.delete(e.pointerId);
            videoGestureRef.current = null;
          }}
          onDoubleClick={(e) => {
            if (inputMode === "mouse") {
              e.preventDefault();
              void toggleFullscreen();
            }
          }}
          onLoadStart={() => setIsLoading(true)}
          onWaiting={() => setIsLoading(true)}
          onStalled={() => setIsLoading(true)}
          onSeeking={() => setIsLoading(true)}
          onSeeked={() => setIsLoading(false)}
          onCanPlay={() => {
            setIsLoading(false);
            applyPendingResume();
          }}
          onLoadedMetadata={() => {
            setDuration(getEffectiveDuration());
            applyPendingResume();
          }}
          onLoadedData={() => {
            setIsLoading(false);
            applyPendingResume();
          }}
          onPlay={() => {
            setIsPlaying(true);
            setIsLoading(false);
            showHud(true);
            saveProgress(true);
          }}
          onPause={() => {
            setIsPlaying(false);
            saveProgress(true);
            if (hudTimerRef.current) {
              window.clearTimeout(hudTimerRef.current);
              hudTimerRef.current = null;
            }
            if (!isHudLocked) {
              setHudVisible(true);
            }
          }}
          onEnded={() => {
            setIsPlaying(false);
            saveProgress(true);
            showHud(false);
          }}
          onTimeUpdate={() => {
            const v = videoRef.current;
            if (!v || isSeekingBarRef.current) return;
            setCurrentTime(v.currentTime);
            saveProgress(false);
          }}
          onError={() => {
            setIsLoading(false);
            const code = videoRef.current?.error?.code;
            const msgs: Record<number, string> = {
              1: "영상 재생이 중단되었습니다.",
              2: "네트워크 오류로 영상을 불러올 수 없습니다.",
              3: "영상 디코딩 중 오류가 발생했습니다.",
              4: "지원하지 않는 영상 형식이거나 파일에 접근할 수 없습니다.",
            };
            setMediaError((code && msgs[code]) || "영상을 재생할 수 없습니다.");
          }}
          className={cn(
            "w-full h-full touch-none overscroll-none",
            videoFit === "cover" ? "object-cover" : "object-contain",
            !hudVisible && isPlaying && inputMode === "mouse" ? "cursor-none" : "cursor-pointer",
          )}
        />

        {/* Virtual brightness overlay */}
        <div
          aria-hidden="true"
          className="absolute inset-0 bg-black pointer-events-none"
          style={{ opacity: Math.max(0, 1 - brightness) }}
        />

        {/* Double-tap semicircular ripples */}
        {doubleTapRipple && (
          <div
            className={cn(
              "absolute top-0 bottom-0 w-[42%] flex items-center justify-center bg-white/12 pointer-events-none",
              doubleTapRipple.side === "left"
                ? "left-0 rounded-r-[999px]"
                : "right-0 rounded-l-[999px]",
            )}
          >
            <div className="flex flex-col items-center gap-1 text-white font-bold">
              {doubleTapRipple.side === "left" ? (
                <Rewind className="w-7 h-7" />
              ) : (
                <FastForward className="w-7 h-7" />
              )}
              <span className="text-[14px] tabular">{doubleTapRipple.label}</span>
            </div>
          </div>
        )}

        {/* Gesture feedback pill */}
        {gestureFeedback && (
          <div className="absolute top-14 left-1/2 -translate-x-1/2 z-30 px-4 py-2 rounded-full bg-black/75 border border-white/15 backdrop-blur-md flex items-center gap-2.5 text-white shadow-lg pointer-events-none">
            {gestureFeedback.kind === "seek" && gestureFeedback.imgUrl && (
              <div className="w-20 aspect-video rounded overflow-hidden border border-white/20 bg-black shrink-0">
                <img src={gestureFeedback.imgUrl} alt="" className="w-full h-full object-cover" />
              </div>
            )}
            {gestureFeedback.kind === "brightness" ? (
              <Sun className="w-4 h-4" />
            ) : gestureFeedback.kind === "volume" ? (
              gestureFeedback.muted ? (
                <VolumeX className="w-4 h-4" />
              ) : (
                <Volume2 className="w-4 h-4" />
              )
            ) : null}
            <span className="font-bold text-[14px] tabular">{gestureFeedback.primary}</span>
            {gestureFeedback.secondary && (
              <span className="text-[12.5px] text-white/75 tabular">
                {gestureFeedback.secondary}
              </span>
            )}
            {gestureFeedback.ratio !== null && gestureFeedback.ratio !== undefined && (
              <div className="w-16 h-1.5 rounded-full bg-white/25 overflow-hidden">
                <div
                  className="h-full bg-[var(--accent)]"
                  style={{ width: `${Math.round(gestureFeedback.ratio * 100)}%` }}
                />
              </div>
            )}
          </div>
        )}

        {/* Muted Zone persistent badge */}
        {inMutedZone && (
          <div
            className="absolute z-20 px-2.5 py-1 rounded-full bg-[rgba(229,152,56,0.9)] text-black font-bold text-[11.5px] pointer-events-none shadow"
            style={{
              top: "max(0.875rem, env(safe-area-inset-top))",
              right: "max(0.875rem, env(safe-area-inset-right))",
            }}
          >
            음소거 구간
          </div>
        )}

        {/* PC Mini OSD */}
        {miniOsd && (
          <div
            className="absolute z-20 px-3 py-1.5 rounded-[var(--radius-md)] bg-black/75 border border-white/15 text-white text-[12.5px] font-semibold tabular pointer-events-none"
            style={{
              top: inMutedZone
                ? "calc(3rem + env(safe-area-inset-top))"
                : "max(0.875rem, env(safe-area-inset-top))",
              right: "max(0.875rem, env(safe-area-inset-right))",
            }}
          >
            {miniOsd}
          </div>
        )}

        {/* Loading Spinner */}
        {isLoading && !mediaError && (
          <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
            <div className="w-10 h-10 rounded-full border-3 border-white/25 border-t-white animate-spin" />
          </div>
        )}

        {/* Error banner */}
        {mediaError && (
          <div className="absolute inset-0 flex items-center justify-center bg-black/70 p-6">
            <div className="max-w-sm text-center flex flex-col gap-3">
              <p className="text-[14px] font-semibold text-red-300 m-0">{mediaError}</p>
              <button
                type="button"
                onClick={() => {
                  saveProgress(true);
                  onClose();
                }}
                className="px-4 py-2 rounded-[var(--radius-sm)] bg-white/15 hover:bg-white/25 text-sm font-semibold cursor-pointer"
              >
                목록으로 돌아가기
              </button>
            </div>
          </div>
        )}

        {/* Unlock floating button when locked */}
        {isHudLocked && showUnlockBtn && (
          <button
            type="button"
            onClick={() => {
              setIsHudLocked(false);
              setShowUnlockBtn(false);
              showHud(true);
            }}
            className="absolute left-1/2 -translate-x-1/2 z-30 px-3.5 py-2 rounded-full bg-black/80 border border-white/20 text-white text-[13px] font-semibold inline-flex items-center gap-1.5 cursor-pointer"
            style={{ bottom: "max(2rem, calc(1rem + env(safe-area-inset-bottom)))" }}
          >
            <Unlock className="w-4 h-4" />
            잠금 해제
          </button>
        )}

        {/* HUD Layer */}
        <div
          className={cn(
            "absolute inset-0 flex flex-col justify-between transition-opacity duration-200 pointer-events-none",
            hudVisible && !isHudLocked ? "opacity-100" : "opacity-0",
          )}
        >
          {/* Top HUD */}
          <div
            className={cn(
              "p-3 sm:px-4 bg-gradient-to-b from-black/75 to-transparent flex items-center justify-between gap-3",
              hudVisible && !isHudLocked ? "pointer-events-auto" : "pointer-events-none",
            )}
            style={{
              paddingTop: "max(0.75rem, env(safe-area-inset-top))",
              paddingLeft: "max(0.75rem, env(safe-area-inset-left))",
              paddingRight: "max(0.75rem, env(safe-area-inset-right))",
            }}
          >
            <div className="flex items-center gap-2.5 min-w-0">
              <button
                type="button"
                aria-label="뒤로가기"
                onClick={() => {
                  saveProgress(true);
                  onClose();
                }}
                className="w-10 h-10 sm:w-9 sm:h-9 rounded-full inline-flex items-center justify-center hover:bg-white/15 cursor-pointer shrink-0"
              >
                <ArrowLeft className="w-5 h-5" />
              </button>
              <div className="min-w-0">
                <div className="font-bold text-[14px] truncate">{videoItem.title || videoItem.filename}</div>
                <div className="text-[11.5px] text-white/70 truncate tabular">
                  {videoItem.streamer_name || videoItem.streamer_id}
                  {videoItem.date ? ` · ${videoItem.date}` : ""} · {formatBytes(videoItem.size_bytes)}
                </div>
              </div>
            </div>

            <div className="relative shrink-0">
              <button
                type="button"
                aria-label="플레이어 메뉴"
                onClick={() => setMoreMenuOpen((v) => !v)}
                className="w-10 h-10 sm:w-9 sm:h-9 rounded-full inline-flex items-center justify-center hover:bg-white/15 cursor-pointer"
              >
                <MoreVertical className="w-5 h-5" />
              </button>
              {moreMenuOpen && (
                <div className="absolute right-0 mt-1 w-44 p-1 rounded-[var(--radius-md)] border border-white/15 bg-zinc-900/95 shadow-xl flex flex-col">
                  <button
                    type="button"
                    onClick={() => {
                      setMoreMenuOpen(false);
                      seekToSafe(0);
                      saveProgress(true);
                      void videoRef.current?.play().catch(() => {});
                    }}
                    className="flex items-center min-h-[44px] sm:min-h-[36px] text-left px-3.5 py-2.5 sm:py-2 text-[14px] sm:text-[13px] rounded hover:bg-white/10 cursor-pointer"
                  >
                    처음부터 재생
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setMoreMenuOpen(false);
                      onDeleteVideo(videoItem);
                    }}
                    className="flex items-center min-h-[44px] sm:min-h-[36px] text-left px-3.5 py-2.5 sm:py-2 text-[14px] sm:text-[13px] text-red-400 rounded hover:bg-red-500/15 cursor-pointer"
                  >
                    영상 삭제
                  </button>
                </div>
              )}
            </div>
          </div>

          {/* Touch Center Overlay Controls */}
          {inputMode === "touch" && (
            <div className="flex items-center justify-center pointer-events-none">
              <div
                className={cn(
                  "inline-flex items-center gap-8",
                  hudVisible && !isHudLocked ? "pointer-events-auto" : "pointer-events-none",
                )}
              >
                <button
                  type="button"
                  aria-label="-5초"
                  onClick={() => {
                    if (videoRef.current) {
                      const t = seekToSafe(videoRef.current.currentTime - 5);
                      if (t !== null) saveProgress(false);
                    }
                    showHud(true);
                  }}
                  className="w-12 h-12 rounded-full bg-black/50 inline-flex items-center justify-center cursor-pointer"
                >
                  <Rewind className="w-6 h-6" />
                </button>
                <button
                  type="button"
                  aria-label={isPlaying ? "일시정지" : "재생"}
                  onClick={togglePlayQuiet}
                  className="w-14 h-14 rounded-full bg-black/60 inline-flex items-center justify-center cursor-pointer"
                >
                  {isPlaying ? <Pause className="w-7 h-7" /> : <Play className="w-7 h-7 ml-0.5" />}
                </button>
                <button
                  type="button"
                  aria-label="+5초"
                  onClick={() => {
                    if (videoRef.current) {
                      const t = seekToSafe(videoRef.current.currentTime + 5);
                      if (t !== null) saveProgress(false);
                    }
                    showHud(true);
                  }}
                  className="w-12 h-12 rounded-full bg-black/50 inline-flex items-center justify-center cursor-pointer"
                >
                  <FastForward className="w-6 h-6" />
                </button>
              </div>
            </div>
          )}

          {/* Bottom HUD */}
          <div
            className={cn(
              "p-3 sm:px-4 bg-gradient-to-t from-black/80 to-transparent flex flex-col gap-2",
              hudVisible && !isHudLocked ? "pointer-events-auto" : "pointer-events-none",
            )}
            style={{
              paddingBottom: "max(0.75rem, env(safe-area-inset-bottom))",
              paddingLeft: "max(0.75rem, env(safe-area-inset-left))",
              paddingRight: "max(0.75rem, env(safe-area-inset-right))",
            }}
          >
            {/* Seekbar with Hover Preview + Muted Ranges */}
            <div
              ref={seekWrapRef}
              onPointerDown={(e) => {
                if (e.pointerType === "mouse" && e.button !== 0) return;
                isSeekingBarRef.current = true;
                setIsSeekingBar(true);
                if (hudTimerRef.current) {
                  window.clearTimeout(hudTimerRef.current);
                  hudTimerRef.current = null;
                }
                try {
                  e.currentTarget.setPointerCapture(e.pointerId);
                } catch {
                  // ignore
                }
                const sec = updateSeekPreviewAtClientX(e.clientX);
                dragTargetSecRef.current = sec;
                setDragTimeSec(sec);
              }}
              onPointerMove={(e) => {
                if (duration <= 0) return;
                const sec = updateSeekPreviewAtClientX(e.clientX);
                if (isSeekingBarRef.current) {
                  dragTargetSecRef.current = sec;
                  setDragTimeSec(sec);
                }
              }}
              onPointerUp={(e) => finishSeekDrag(e, false)}
              onPointerCancel={(e) => finishSeekDrag(e, true)}
              onPointerLeave={() => {
                if (!isSeekingBarRef.current) {
                  setSeekPreview((p) => ({ ...p, visible: false }));
                }
              }}
              className="relative h-10 sm:h-7 flex items-center cursor-pointer touch-none"
            >
              {/* Frame Preview Popup */}
              {seekPreview.visible && duration > 0 && (
                <div
                  className={cn(
                    "absolute -translate-x-1/2 z-30 flex flex-col items-center gap-1 pointer-events-none",
                    isSeekingBar ? "bottom-12" : "bottom-8",
                  )}
                  style={{ left: `${Math.min(92, Math.max(8, seekPreview.xPct))}%` }}
                >
                  <div className="w-[176px] sm:w-[224px] aspect-video rounded-[var(--radius-sm)] overflow-hidden border border-white/25 bg-black shadow-xl">
                    {seekPreview.imgUrl && (
                      <img src={seekPreview.imgUrl} alt="" className="w-full h-full object-cover" />
                    )}
                  </div>
                  <div className="px-2 py-0.5 rounded bg-black/85 text-[11.5px] font-bold mono tabular">
                    {formatDuration(seekPreview.timeSec)}
                    {videoItem.start_epoch_ms ? (
                      <span className="ml-1.5 text-white/70 font-normal">
                        {formatBroadcastClock(videoItem.start_epoch_ms, seekPreview.timeSec)}
                      </span>
                    ) : null}
                  </div>
                </div>
              )}

              <div
                className={cn(
                  "relative w-full rounded-full bg-white/25 transition-[height] duration-150",
                  isSeekingBar ? "h-2" : "h-1.5",
                )}
              >
                <div className="relative w-full h-full rounded-full overflow-hidden">
                  {/* Muted range segments */}
                  {duration > 0 &&
                    videoItem.muted_ranges?.map(([s, end], idx) => {
                      const left = Math.max(0, (s / duration) * 100);
                      const width = Math.max(0.4, ((Math.min(duration, end) - s) / duration) * 100);
                      return (
                        <div
                          key={idx}
                          className="absolute top-0 bottom-0 bg-[var(--amber-track)]"
                          style={{ left: `${left}%`, width: `${width}%` }}
                        />
                      );
                    })}
                  <div
                    className="relative h-full bg-[var(--accent)]"
                    style={{ width: `${progressPct}%` }}
                  />
                </div>
                <div
                  className={cn(
                    "absolute top-1/2 -translate-x-1/2 -translate-y-1/2 w-3.5 h-3.5 rounded-full bg-white border-2 border-[var(--accent)] shadow-md pointer-events-none transition-transform duration-150",
                    isSeekingBar ? "scale-125" : "scale-100",
                  )}
                  style={{ left: `${progressPct}%` }}
                />
              </div>
            </div>

            {/* Bottom Control Bar */}
            <div className="flex items-center justify-between gap-2 text-[12.5px]">
              <div className="flex items-center gap-1.5">
                {inputMode === "mouse" && (
                  <>
                    <button
                      type="button"
                      onClick={togglePlayQuiet}
                      className="w-8 h-8 rounded-full inline-flex items-center justify-center hover:bg-white/15 cursor-pointer"
                    >
                      {isPlaying ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4" />}
                    </button>
                    <button
                      type="button"
                      onClick={() => videoRef.current && seekToSafe(videoRef.current.currentTime - 5)}
                      className="h-8 px-2 rounded hover:bg-white/15 text-[12px] cursor-pointer"
                    >
                      -5초
                    </button>
                    <button
                      type="button"
                      onClick={() => videoRef.current && seekToSafe(videoRef.current.currentTime + 5)}
                      className="h-8 px-2 rounded hover:bg-white/15 text-[12px] cursor-pointer"
                    >
                      +5초
                    </button>
                  </>
                )}

                <span className="mono tabular text-[12px] px-1">
                  {formatDuration(displayedTime)} / {formatDuration(duration)}
                </span>

                {inputMode === "mouse" && (
                  <div className="hidden md:flex items-center gap-1.5 ml-2">
                    <button
                      type="button"
                      onClick={() => {
                        if (!videoRef.current) return;
                        videoRef.current.muted = !videoRef.current.muted;
                        setIsMuted(videoRef.current.muted);
                      }}
                      className="w-7 h-7 rounded inline-flex items-center justify-center hover:bg-white/15 cursor-pointer"
                    >
                      {isMuted || volume === 0 ? (
                        <VolumeX className="w-4 h-4" />
                      ) : (
                        <Volume2 className="w-4 h-4" />
                      )}
                    </button>
                    <input
                      type="range"
                      min={0}
                      max={1}
                      step={0.05}
                      value={isMuted ? 0 : volume}
                      onChange={(e) => {
                        const val = Number(e.target.value);
                        if (videoRef.current) {
                          videoRef.current.volume = val;
                          videoRef.current.muted = val === 0;
                        }
                        setVolume(val);
                        setIsMuted(val === 0);
                        scheduleVolumeSave(val);
                      }}
                      className="w-20 accent-[var(--accent)] cursor-pointer"
                    />
                  </div>
                )}
              </div>

              <div className="flex items-center gap-1.5">
                {inputMode === "mouse" && (
                  <span className="hidden lg:inline text-[11px] text-white/50 mr-2">
                    ←/→ 5초 · Space 재생 · [ / ] 배속 · F 전체화면
                  </span>
                )}

                <button
                  type="button"
                  onClick={() => {
                    const idx = SPEEDS.indexOf(playbackRate);
                    const next = SPEEDS[(idx + 1) % SPEEDS.length];
                    if (videoRef.current) videoRef.current.playbackRate = next;
                    setPlaybackRate(next);
                    showHud(true);
                    void apiRequest<{ prefs?: MediaPrefs }>("/api/prefs", {
                      method: "POST",
                      body: { playbackRate: next },
                    }).then((r) => r?.prefs && onPrefsUpdated(r.prefs));
                  }}
                  className="h-10 sm:h-8 px-3 sm:px-2.5 rounded bg-white/10 hover:bg-white/20 text-[13.5px] sm:text-[12.5px] font-semibold tabular cursor-pointer"
                >
                  {playbackRate}x
                </button>

                {inputMode === "touch" && (
                  <>
                    <button
                      type="button"
                      title={videoFit === "cover" ? "화면 맞춤" : "화면 채우기"}
                      aria-label={videoFit === "cover" ? "화면 맞춤" : "화면 채우기"}
                      onClick={() => {
                        const nextFit = videoFit === "cover" ? "contain" : "cover";
                        setVideoFit(nextFit);
                        showMiniOsdText(nextFit === "cover" ? "화면 채우기" : "화면 맞춤");
                        showHud(true);
                      }}
                      className="w-10 h-10 sm:w-8 sm:h-8 rounded inline-flex items-center justify-center hover:bg-white/15 cursor-pointer"
                    >
                      {videoFit === "cover" ? (
                        <Shrink className="w-5 h-5 sm:w-4 sm:h-4" />
                      ) : (
                        <Expand className="w-5 h-5 sm:w-4 sm:h-4" />
                      )}
                    </button>
                    <button
                      type="button"
                      title="화면 잠금"
                      aria-label="화면 잠금"
                      onClick={() => {
                        setIsHudLocked(true);
                        setHudVisible(false);
                        handleUnlockTemp();
                      }}
                      className="w-10 h-10 sm:w-8 sm:h-8 rounded inline-flex items-center justify-center hover:bg-white/15 cursor-pointer"
                    >
                      <Lock className="w-5 h-5 sm:w-4 sm:h-4" />
                    </button>
                    <button
                      type="button"
                      title="화면 회전"
                      aria-label="화면 회전"
                      onClick={() => void handleRotateToggle()}
                      className="w-10 h-10 sm:w-8 sm:h-8 rounded inline-flex items-center justify-center hover:bg-white/15 cursor-pointer"
                    >
                      <RotateCw className="w-5 h-5 sm:w-4 sm:h-4" />
                    </button>
                  </>
                )}

                <button
                  type="button"
                  title="전체화면"
                  aria-label="전체화면"
                  onClick={() => void toggleFullscreen()}
                  className="w-10 h-10 sm:w-8 sm:h-8 rounded inline-flex items-center justify-center hover:bg-white/15 cursor-pointer"
                >
                  {isFullscreen ? (
                    <Minimize className="w-5 h-5 sm:w-4 sm:h-4" />
                  ) : (
                    <Maximize className="w-5 h-5 sm:w-4 sm:h-4" />
                  )}
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
