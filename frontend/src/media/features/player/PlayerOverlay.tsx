// 역할: 미디어 플레이어 전체 화면 오버레이 오케스트레이터(재생·제스처·HUD·진행률 저장 조율)

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiRequest } from "@/shared/api/client";
import { AppIcon, AppIcons } from "@/shared/components/ui";
import { cn } from "@/shared/utils/cn";
import { formatDuration } from "@/shared/utils/format";
import type { MediaPrefs, MediaVideoItem } from "@/media/types";
import { PlayerControlBar, PlayerTouchCenterControls } from "./components/PlayerControls";
import { PlayerSeekBar } from "./components/PlayerSeekBar";
import { PlayerTopBar } from "./components/PlayerTopBar";
import { usePlayerGestures } from "./hooks/usePlayerGestures";
import { usePreviewFrameCache } from "./hooks/usePreviewFrameCache";
import {
  __resetInputModeForTests,
  getInitialInputMode,
  HUD_HIDE_DELAY_MOUSE_MS,
  HUD_HIDE_DELAY_TOUCH_MS,
  setLastInputMode,
  SPEEDS,
} from "./playerUtils";

export { __resetInputModeForTests };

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
    setLastInputMode(mode);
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
  const [miniOsd, setMiniOsd] = useState<string | null>(null);

  const hudTimerRef = useRef<number | null>(null);
  const miniOsdTimerRef = useRef<number | null>(null);
  const unlockTimerRef = useRef<number | null>(null);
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

  const { seekPreview, setSeekPreview, requestPreviewFrame, clearPreviewCache } =
    usePreviewFrameCache(videoItem);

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

  const handleUnlockTemp = useCallback(() => {
    setShowUnlockBtn(true);
    if (unlockTimerRef.current) window.clearTimeout(unlockTimerRef.current);
    unlockTimerRef.current = window.setTimeout(() => setShowUnlockBtn(false), 2500);
  }, []);

  const {
    doubleTapRipple,
    gestureFeedback,
    handleVideoPointerDown,
    handleVideoPointerMove,
    handleVideoPointerUp,
    handleVideoPointerCancel,
  } = usePlayerGestures({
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
  });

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
    [getEffectiveDuration, requestPreviewFrame, setSeekPreview],
  );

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
    [saveProgress, seekToSafe, setSeekPreview, showHud],
  );

  const mutedRanges = videoItem.muted_ranges;
  const inMutedZone = useMemo(() => {
    if (!mutedRanges?.length) return false;
    return mutedRanges.some(([s, e]) => currentTime >= s && currentTime <= e);
  }, [mutedRanges, currentTime]);

  const displayedTime = dragTimeSec ?? currentTime;
  const progressPct = duration > 0 ? Math.min(100, Math.max(0, (displayedTime / duration) * 100)) : 0;
  const hudActive = hudVisible && !isHudLocked;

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
          onPointerCancel={handleVideoPointerCancel}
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
              <AppIcon
                icon={doubleTapRipple.side === "left" ? AppIcons.rewind : AppIcons.fastForward}
                className="w-7 h-7"
              />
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
              <AppIcon icon={AppIcons.sun} size="md" />
            ) : gestureFeedback.kind === "volume" ? (
              <AppIcon icon={gestureFeedback.muted ? AppIcons.volumeMute : AppIcons.volume} size="md" />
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
            <AppIcon icon={AppIcons.unlock} size="md" />
            잠금 해제
          </button>
        )}

        {/* HUD Layer */}
        <div
          className={cn(
            "absolute inset-0 flex flex-col justify-between transition-opacity duration-200 pointer-events-none",
            hudActive ? "opacity-100" : "opacity-0",
          )}
        >
          <PlayerTopBar
            videoItem={videoItem}
            hudActive={hudActive}
            moreMenuOpen={moreMenuOpen}
            onToggleMoreMenu={() => setMoreMenuOpen((v) => !v)}
            onClose={() => {
              saveProgress(true);
              onClose();
            }}
            onRestartFromBeginning={() => {
              setMoreMenuOpen(false);
              seekToSafe(0);
              saveProgress(true);
              void videoRef.current?.play().catch(() => {});
            }}
            onDeleteVideo={() => {
              setMoreMenuOpen(false);
              onDeleteVideo(videoItem);
            }}
          />

          {inputMode === "touch" && (
            <PlayerTouchCenterControls
              hudActive={hudActive}
              isPlaying={isPlaying}
              onSeekDelta={(deltaSec) => {
                if (videoRef.current) {
                  const t = seekToSafe(videoRef.current.currentTime + deltaSec);
                  if (t !== null) saveProgress(false);
                }
                showHud(true);
              }}
              onTogglePlay={togglePlayQuiet}
            />
          )}

          {/* Bottom HUD */}
          <div
            className={cn(
              "p-3 sm:px-4 bg-gradient-to-t from-black/80 to-transparent flex flex-col gap-2",
              hudActive ? "pointer-events-auto" : "pointer-events-none",
            )}
            style={{
              paddingBottom: "max(0.75rem, env(safe-area-inset-bottom))",
              paddingLeft: "max(0.75rem, env(safe-area-inset-left))",
              paddingRight: "max(0.75rem, env(safe-area-inset-right))",
            }}
          >
            <PlayerSeekBar
              seekWrapRef={seekWrapRef}
              duration={duration}
              progressPct={progressPct}
              isSeekingBar={isSeekingBar}
              seekPreview={seekPreview}
              mutedRanges={videoItem.muted_ranges}
              startEpochMs={videoItem.start_epoch_ms}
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
            />

            <PlayerControlBar
              inputMode={inputMode}
              isPlaying={isPlaying}
              displayedTime={displayedTime}
              duration={duration}
              volume={volume}
              isMuted={isMuted}
              playbackRate={playbackRate}
              videoFit={videoFit}
              isFullscreen={isFullscreen}
              onTogglePlay={togglePlayQuiet}
              onSeekDelta={(deltaSec) => {
                if (videoRef.current) {
                  seekToSafe(videoRef.current.currentTime + deltaSec);
                }
              }}
              onToggleMute={() => {
                if (!videoRef.current) return;
                videoRef.current.muted = !videoRef.current.muted;
                setIsMuted(videoRef.current.muted);
              }}
              onChangeVolume={(val) => {
                if (videoRef.current) {
                  videoRef.current.volume = val;
                  videoRef.current.muted = val === 0;
                }
                setVolume(val);
                setIsMuted(val === 0);
                scheduleVolumeSave(val);
              }}
              onCycleSpeed={() => {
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
              onToggleFit={() => {
                const nextFit = videoFit === "cover" ? "contain" : "cover";
                setVideoFit(nextFit);
                showMiniOsdText(nextFit === "cover" ? "화면 채우기" : "화면 맞춤");
                showHud(true);
              }}
              onLockHud={() => {
                setIsHudLocked(true);
                setHudVisible(false);
                handleUnlockTemp();
              }}
              onRotateToggle={() => void handleRotateToggle()}
              onToggleFullscreen={() => void toggleFullscreen()}
            />
          </div>
        </div>
      </div>
    </div>
  );
}
