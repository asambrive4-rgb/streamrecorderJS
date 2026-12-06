// 역할: 시크바 썸네일 프리뷰 프레임 비동기 로드·ObjectURL LRU 캐시 및 해제 훅

import { useCallback, useEffect, useRef, useState } from "react";
import type { MediaVideoItem } from "@/media/types";
import { PREVIEW_CACHE_MAX, type SeekPreviewState } from "../playerUtils";

export function usePreviewFrameCache(videoItem: MediaVideoItem) {
  const [seekPreview, setSeekPreview] = useState<SeekPreviewState>({
    visible: false,
    xPct: 0,
    timeSec: 0,
    imgUrl: null,
  });

  const previewCacheRef = useRef<Map<number, string>>(new Map());
  const previewAbortRef = useRef<AbortController | null>(null);
  const previewDebounceRef = useRef<number | null>(null);
  const isMountedItemRef = useRef<MediaVideoItem>(videoItem);

  useEffect(() => {
    isMountedItemRef.current = videoItem;
  }, [videoItem]);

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

  return {
    seekPreview,
    setSeekPreview,
    requestPreviewFrame,
    clearPreviewCache,
  };
}
