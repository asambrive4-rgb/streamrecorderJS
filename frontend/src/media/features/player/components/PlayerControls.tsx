// 역할: 터치 중앙 탐색·재생 컨트롤 및 하단 재생·볼륨·배속·잠금·전체화면 컨트롤 HUD

import { AppIcon, AppIcons } from "@/shared/components/ui";
import { cn } from "@/shared/utils/cn";
import { formatDuration } from "@/shared/utils/format";

export function PlayerTouchCenterControls({
  hudActive,
  isPlaying,
  onSeekDelta,
  onTogglePlay,
}: {
  hudActive: boolean;
  isPlaying: boolean;
  onSeekDelta: (deltaSec: number) => void;
  onTogglePlay: () => void;
}) {
  return (
    <div className="flex items-center justify-center pointer-events-none">
      <div
        className={cn(
          "inline-flex items-center gap-8",
          hudActive ? "pointer-events-auto" : "pointer-events-none",
        )}
      >
        <button
          type="button"
          aria-label="-5초"
          onClick={() => onSeekDelta(-5)}
          className="w-12 h-12 rounded-full bg-black/50 inline-flex items-center justify-center cursor-pointer"
        >
          <AppIcon icon={AppIcons.rewind} className="w-6 h-6" />
        </button>
        <button
          type="button"
          aria-label={isPlaying ? "일시정지" : "재생"}
          onClick={onTogglePlay}
          className="w-14 h-14 rounded-full bg-black/60 inline-flex items-center justify-center cursor-pointer"
        >
          {isPlaying ? (
            <AppIcon icon={AppIcons.pause} className="w-7 h-7" />
          ) : (
            <AppIcon icon={AppIcons.play} className="w-7 h-7 ml-0.5" />
          )}
        </button>
        <button
          type="button"
          aria-label="+5초"
          onClick={() => onSeekDelta(5)}
          className="w-12 h-12 rounded-full bg-black/50 inline-flex items-center justify-center cursor-pointer"
        >
          <AppIcon icon={AppIcons.fastForward} className="w-6 h-6" />
        </button>
      </div>
    </div>
  );
}

export function PlayerControlBar({
  inputMode,
  isPlaying,
  displayedTime,
  duration,
  volume,
  isMuted,
  playbackRate,
  videoFit,
  isFullscreen,
  onTogglePlay,
  onSeekDelta,
  onToggleMute,
  onChangeVolume,
  onCycleSpeed,
  onToggleFit,
  onLockHud,
  onRotateToggle,
  onToggleFullscreen,
}: {
  inputMode: "mouse" | "touch";
  isPlaying: boolean;
  displayedTime: number;
  duration: number;
  volume: number;
  isMuted: boolean;
  playbackRate: number;
  videoFit: "contain" | "cover";
  isFullscreen: boolean;
  onTogglePlay: () => void;
  onSeekDelta: (deltaSec: number) => void;
  onToggleMute: () => void;
  onChangeVolume: (val: number) => void;
  onCycleSpeed: () => void;
  onToggleFit: () => void;
  onLockHud: () => void;
  onRotateToggle: () => void;
  onToggleFullscreen: () => void;
}) {
  return (
    <div className="flex items-center justify-between gap-2 text-[12.5px]">
      <div className="flex items-center gap-1.5">
        {inputMode === "mouse" && (
          <>
            <button
              type="button"
              onClick={onTogglePlay}
              className="w-8 h-8 rounded-full inline-flex items-center justify-center hover:bg-white/15 cursor-pointer"
            >
              {isPlaying ? <AppIcon icon={AppIcons.pause} size="md" /> : <AppIcon icon={AppIcons.play} size="md" />}
            </button>
            <button
              type="button"
              onClick={() => onSeekDelta(-5)}
              className="h-8 px-2 rounded hover:bg-white/15 text-[12px] cursor-pointer"
            >
              -5초
            </button>
            <button
              type="button"
              onClick={() => onSeekDelta(5)}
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
              onClick={onToggleMute}
              className="w-7 h-7 rounded inline-flex items-center justify-center hover:bg-white/15 cursor-pointer"
            >
              {isMuted || volume === 0 ? (
                <AppIcon icon={AppIcons.volumeMute} size="md" />
              ) : (
                <AppIcon icon={AppIcons.volume} size="md" />
              )}
            </button>
            <input
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={isMuted ? 0 : volume}
              onChange={(e) => onChangeVolume(Number(e.target.value))}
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
          onClick={onCycleSpeed}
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
              onClick={onToggleFit}
              className="w-10 h-10 sm:w-8 sm:h-8 rounded inline-flex items-center justify-center hover:bg-white/15 cursor-pointer"
            >
              {videoFit === "cover" ? (
                <AppIcon icon={AppIcons.shrink} className="w-5 h-5 sm:w-4 sm:h-4" />
              ) : (
                <AppIcon icon={AppIcons.expand} className="w-5 h-5 sm:w-4 sm:h-4" />
              )}
            </button>
            <button
              type="button"
              title="화면 잠금"
              aria-label="화면 잠금"
              onClick={onLockHud}
              className="w-10 h-10 sm:w-8 sm:h-8 rounded inline-flex items-center justify-center hover:bg-white/15 cursor-pointer"
            >
              <AppIcon icon={AppIcons.lock} className="w-5 h-5 sm:w-4 sm:h-4" />
            </button>
            <button
              type="button"
              title="화면 회전"
              aria-label="화면 회전"
              onClick={onRotateToggle}
              className="w-10 h-10 sm:w-8 sm:h-8 rounded inline-flex items-center justify-center hover:bg-white/15 cursor-pointer"
            >
              <AppIcon icon={AppIcons.rotate} className="w-5 h-5 sm:w-4 sm:h-4" />
            </button>
          </>
        )}

        <button
          type="button"
          title="전체화면"
          aria-label="전체화면"
          onClick={onToggleFullscreen}
          className="w-10 h-10 sm:w-8 sm:h-8 rounded inline-flex items-center justify-center hover:bg-white/15 cursor-pointer"
        >
          {isFullscreen ? (
            <AppIcon icon={AppIcons.minimize} className="w-5 h-5 sm:w-4 sm:h-4" />
          ) : (
            <AppIcon icon={AppIcons.maximize} className="w-5 h-5 sm:w-4 sm:h-4" />
          )}
        </button>
      </div>
    </div>
  );
}
