import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, ChevronUp, ClipboardPaste, ListPlus, Plus } from "lucide-react";
import { apiRequest } from "@/shared/api/client";
import { Button } from "@/shared/components/ui/Button";
import { useToast } from "@/shared/components/ui/ToastProvider";
import {
  isLikelyWatchlistInput,
  PLATFORM_META,
  previewParseInput,
  type WatchlistFolder,
} from "./watchlistHelpers";

export function WatchlistQuickAdd({
  folders,
  channelOptions,
  activeStreamer,
  activeFolder,
  autoAddOnPaste,
  isActive,
  isBlocked,
  onMutated,
}: {
  folders: WatchlistFolder[];
  channelOptions: string[];
  activeStreamer: string;
  activeFolder: string;
  autoAddOnPaste: boolean;
  isActive: () => boolean;
  isBlocked: () => boolean;
  onMutated: () => void;
}) {
  const { showToast } = useToast();
  const [batchMode, setBatchMode] = useState(false);
  const [showExtra, setShowExtra] = useState(false);
  const [urlInput, setUrlInput] = useState("");
  const [batchInput, setBatchInput] = useState("");
  const [channel, setChannel] = useState("");
  const [folderId, setFolderId] = useState("");
  const [platform, setPlatform] = useState("auto");
  const [title, setTitle] = useState("");
  const [memo, setMemo] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const singleRef = useRef<HTMLInputElement>(null);
  const batchRef = useRef<HTMLTextAreaElement>(null);

  const detected = useMemo(() => previewParseInput(urlInput), [urlInput]);

  const submitSingle = useCallback(
    async (overrideUrl?: string) => {
      const targetUrl = (overrideUrl ?? urlInput).trim();
      if (!targetUrl) {
        showToast("URL 또는 로컬 파일 경로를 입력하세요.", "warn");
        return;
      }
      setSubmitting(true);
      try {
        const effChannel =
          channel.trim() || (activeStreamer && activeStreamer !== "__none__" ? activeStreamer : "");
        const effFolder =
          folderId || (activeFolder && activeFolder !== "__none__" ? activeFolder : "");
        await apiRequest("/api/watchlist/items", {
          method: "POST",
          body: {
            url: targetUrl,
            title: title.trim(),
            channel: effChannel,
            platform,
            folderId: effFolder,
            memo: memo.trim(),
          },
        });
        setUrlInput("");
        setTitle("");
        setMemo("");
        showToast("볼 영상에 추가했습니다.", "ok");
        onMutated();
      } catch (err: any) {
        showToast(err?.message || "추가 실패", "err");
      } finally {
        setSubmitting(false);
      }
    },
    [urlInput, channel, folderId, platform, title, memo, activeStreamer, activeFolder, showToast, onMutated],
  );

  const submitBatch = useCallback(
    async (overrideText?: string) => {
      const raw = (overrideText ?? batchInput).trim();
      const lines = raw
        .split(/\r?\n/)
        .map((l) => l.trim())
        .filter(Boolean);
      if (lines.length === 0) {
        showToast("추가할 링크를 1개 이상 입력하세요.", "warn");
        return;
      }
      setSubmitting(true);
      try {
        const effChannel =
          channel.trim() || (activeStreamer && activeStreamer !== "__none__" ? activeStreamer : "");
        const effFolder =
          folderId || (activeFolder && activeFolder !== "__none__" ? activeFolder : "");
        const res = await apiRequest<{ count?: number }>("/api/watchlist/items", {
          method: "POST",
          body: {
            items: lines.map((u) => ({
              url: u,
              channel: effChannel,
              platform,
              folderId: effFolder,
              memo: memo.trim(),
            })),
          },
        });
        setBatchInput("");
        showToast(`${res.count ?? lines.length}개 영상을 일괄 추가했습니다.`, "ok");
        onMutated();
      } catch (err: any) {
        showToast(err?.message || "일괄 추가 실패", "err");
      } finally {
        setSubmitting(false);
      }
    },
    [batchInput, channel, folderId, platform, memo, activeStreamer, activeFolder, showToast, onMutated],
  );

  useEffect(() => {
    const onGlobalPaste = (e: ClipboardEvent) => {
      if (!isActive() || isBlocked()) return;
      const activeEl = document.activeElement as HTMLElement | null;
      if (
        activeEl &&
        (activeEl.tagName === "INPUT" ||
          activeEl.tagName === "TEXTAREA" ||
          activeEl.tagName === "SELECT" ||
          activeEl.isContentEditable)
      ) {
        return;
      }
      if (document.querySelector('[role="dialog"]')) return;
      const text = (e.clipboardData?.getData("text") || "").trim();
      if (!text) return;
      const lines = text
        .split(/\r?\n/)
        .map((l) => l.trim())
        .filter(Boolean);
      if (lines.length === 0 || !lines.every(isLikelyWatchlistInput)) return;

      e.preventDefault();
      if (autoAddOnPaste) {
        if (lines.length > 1) {
          void submitBatch(lines.join("\n"));
        } else {
          void submitSingle(lines[0]);
        }
      } else if (lines.length > 1) {
        setBatchMode(true);
        setBatchInput(lines.join("\n"));
        showToast(`${lines.length}개 링크를 일괄 입력창에 붙여넣었습니다.`, "ok");
      } else {
        setBatchMode(false);
        setUrlInput(lines[0]);
        showToast("링크를 입력창에 붙여넣었습니다.", "ok");
      }
    };
    window.addEventListener("paste", onGlobalPaste);
    return () => window.removeEventListener("paste", onGlobalPaste);
  }, [isActive, isBlocked, autoAddOnPaste, submitBatch, submitSingle, showToast]);

  const handleSinglePaste = (e: React.ClipboardEvent<HTMLInputElement>) => {
    const text = (e.clipboardData?.getData("text") || "").trim();
    if (!text) return;
    const lines = text
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean);
    const el = e.currentTarget;
    const replacesAll =
      !el.value.trim() ||
      (el.selectionStart === 0 && el.selectionEnd === el.value.length);
    if (!replacesAll || lines.length === 0 || !lines.every(isLikelyWatchlistInput)) return;

    if (lines.length > 1) {
      e.preventDefault();
      setBatchMode(true);
      if (autoAddOnPaste) {
        void submitBatch(lines.join("\n"));
      } else {
        setBatchInput(lines.join("\n"));
      }
      return;
    }

    if (autoAddOnPaste) {
      e.preventDefault();
      void submitSingle(lines[0]);
    }
  };

  const handleBatchPaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    if (!autoAddOnPaste) return;
    const text = (e.clipboardData?.getData("text") || "").trim();
    if (!text) return;
    const lines = text
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean);
    const el = e.currentTarget;
    const replacesAll =
      !el.value.trim() ||
      (el.selectionStart === 0 && el.selectionEnd === el.value.length);
    if (replacesAll && lines.length > 0 && lines.every(isLikelyWatchlistInput)) {
      e.preventDefault();
      void submitBatch(lines.join("\n"));
    }
  };

  const handlePasteFromClipboardBtn = async () => {
    if (!navigator.clipboard?.readText) {
      showToast("이 브라우저 환경(HTTP 등)에서는 직접 Ctrl+V로 붙여넣어 주세요.", "warn");
      return;
    }
    try {
      const text = (await navigator.clipboard.readText()).trim();
      if (!text) {
        showToast("클립보드가 비어 있습니다.", "warn");
        return;
      }
      setBatchInput((prev) => (prev.trim() ? `${prev.trim()}\n${text}` : text));
    } catch {
      showToast("클립보드 권한이 거부되었습니다. Ctrl+V를 사용해 주세요.", "warn");
    }
  };

  return (
    <div className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-3 flex flex-col gap-2.5">
      {!batchMode ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void submitSingle();
          }}
          className="flex flex-wrap items-center gap-2"
        >
          <input
            ref={singleRef}
            type="text"
            value={urlInput}
            onChange={(e) => setUrlInput(e.target.value)}
            onPaste={handleSinglePaste}
            placeholder="YouTube · Patreon · Twitch 링크 또는 로컬 영상 경로 입력 (붙여넣기 자동 추가)"
            className="flex-1 min-w-[220px] h-11 sm:h-9 px-3 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] text-[14px] sm:text-[13px] outline-none focus:border-[var(--accent)]"
          />
          <Button type="submit" variant="primary" size="sm" className="h-11 sm:h-9 px-4 sm:px-3.5" disabled={submitting}>
            <Plus className="w-3.5 h-3.5" />
            추가
          </Button>
          <Button
            variant="secondary"
            size="sm"
            className="h-11 sm:h-9"
            onClick={() => setShowExtra((s) => !s)}
          >
            옵션
            {showExtra ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
          </Button>
        </form>
      ) : (
        <div className="flex flex-col gap-2">
          <textarea
            ref={batchRef}
            rows={4}
            value={batchInput}
            onChange={(e) => setBatchInput(e.target.value)}
            onPaste={handleBatchPaste}
            placeholder="여러 줄의 YouTube / Patreon / 로컬 파일 경로를 붙여넣으세요 (줄바꿈 구분)"
            className="w-full p-2.5 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] font-mono text-[12.5px] outline-none focus:border-[var(--accent)] resize-y"
          />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Button variant="ghost" size="sm" onClick={() => setBatchMode(false)}>
              단일 입력으로 전환
            </Button>
            <div className="flex items-center gap-2">
              <Button variant="secondary" size="sm" onClick={handlePasteFromClipboardBtn}>
                <ClipboardPaste className="w-3.5 h-3.5" />
                클립보드 붙여넣기
              </Button>
              <Button
                variant="primary"
                size="sm"
                disabled={submitting}
                onClick={() => void submitBatch()}
              >
                <ListPlus className="w-3.5 h-3.5" />
                일괄 추가
              </Button>
            </div>
          </div>
        </div>
      )}

      {!batchMode && urlInput.trim() && (
        <div className="flex flex-wrap items-center gap-2 text-[12px] text-[var(--text-secondary)]">
          <span
            className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${
              PLATFORM_META[detected.platform]?.badgeClass ?? PLATFORM_META.other.badgeClass
            }`}
          >
            {PLATFORM_META[detected.platform]?.label ?? "기타"}
          </span>
          {detected.isPlaylist && (
            <span className="px-1.5 py-0.5 rounded bg-[var(--bg-inset)] border border-[var(--border)] text-[11px]">
              재생목록/컬렉션
            </span>
          )}
          {detected.channel && <span>채널: {detected.channel}</span>}
        </div>
      )}

      {showExtra && (
        <div className="pt-2 border-t border-[var(--border)] grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2 items-end">
          <label className="flex flex-col gap-1 text-[11.5px] font-semibold text-[var(--text-secondary)]">
            <span>스트리머 / 채널</span>
            <input
              type="text"
              list="wlQuickChannelList"
              value={channel}
              onChange={(e) => setChannel(e.target.value)}
              placeholder={activeStreamer && activeStreamer !== "__none__" ? activeStreamer : "자동 감지"}
              className="h-10 sm:h-8 px-2.5 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] text-[13.5px] sm:text-[12.5px] outline-none focus:border-[var(--accent)]"
            />
            <datalist id="wlQuickChannelList">
              {channelOptions.map((c) => (
                <option key={c} value={c} />
              ))}
            </datalist>
          </label>

          <label className="flex flex-col gap-1 text-[11.5px] font-semibold text-[var(--text-secondary)]">
            <span>폴더</span>
            <select
              value={folderId}
              onChange={(e) => setFolderId(e.target.value)}
              className="h-10 sm:h-8 px-2 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] text-[13.5px] sm:text-[12.5px] outline-none focus:border-[var(--accent)]"
            >
              <option value="">현재 필터 / 미분류</option>
              {folders.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1 text-[11.5px] font-semibold text-[var(--text-secondary)]">
            <span>플랫폼</span>
            <select
              value={platform}
              onChange={(e) => setPlatform(e.target.value)}
              className="h-10 sm:h-8 px-2 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] text-[13.5px] sm:text-[12.5px] outline-none focus:border-[var(--accent)]"
            >
              <option value="auto">자동 감지</option>
              <option value="youtube">YouTube</option>
              <option value="patreon">Patreon</option>
              <option value="streamrecorderJS">녹화 · 스트리밍</option>
              <option value="other">기타</option>
            </select>
          </label>

          <label className="flex flex-col gap-1 text-[11.5px] font-semibold text-[var(--text-secondary)]">
            <span>제목 (선택)</span>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="비우면 자동 수집"
              className="h-10 sm:h-8 px-2.5 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] text-[13.5px] sm:text-[12.5px] outline-none focus:border-[var(--accent)]"
            />
          </label>

          <div className="flex items-center gap-1.5">
            <input
              type="text"
              value={memo}
              onChange={(e) => setMemo(e.target.value)}
              placeholder="메모 (선택)"
              className="flex-1 min-w-0 h-10 sm:h-8 px-2.5 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] text-[13.5px] sm:text-[12.5px] outline-none focus:border-[var(--accent)]"
            />
            {!batchMode && (
              <Button
                variant="ghost"
                size="xs"
                className="h-10 sm:h-8 px-3 sm:px-2 shrink-0"
                onClick={() => setBatchMode(true)}
                title="여러 개 한 번에 추가"
              >
                일괄
              </Button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
