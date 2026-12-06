// 역할: 시크바, 음소거 구간 마커 및 프리뷰 썸네일 툴팁 컴포넌트

import React from "react";
import { cn } from "@/shared/utils/cn";
import { formatDuration } from "@/shared/utils/format";
import { formatBroadcastClock, type SeekPreviewState } from "../playerUtils";

export function PlayerSeekBar({
  seekWrapRef,
  duration,
  progressPct,
  isSeekingBar,
  seekPreview,
  mutedRanges,
  startEpochMs,
  onPointerDown,
  onPointerMove,
  onPointerUp,
  onPointerCancel,
  onPointerLeave,
}: {
  seekWrapRef: React.RefObject<HTMLDivElement | null>;
  duration: number;
  progressPct: number;
  isSeekingBar: boolean;
  seekPreview: SeekPreviewState;
  mutedRanges?: Array<[number, number]>;
  startEpochMs?: number | null;
  onPointerDown: (e: React.PointerEvent<HTMLDivElement>) => void;
  onPointerMove: (e: React.PointerEvent<HTMLDivElement>) => void;
  onPointerUp: (e: React.PointerEvent<HTMLDivElement>) => void;
  onPointerCancel: (e: React.PointerEvent<HTMLDivElement>) => void;
  onPointerLeave: () => void;
}) {
  return (
    <div
      ref={seekWrapRef}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerCancel}
      onPointerLeave={onPointerLeave}
      className="relative h-10 sm:h-7 flex items-center cursor-pointer touch-none"
    >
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
            {startEpochMs ? (
              <span className="ml-1.5 text-white/70 font-normal">
                {formatBroadcastClock(startEpochMs, seekPreview.timeSec)}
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
          {duration > 0 &&
            mutedRanges?.map(([s, end], idx) => {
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
  );
}
