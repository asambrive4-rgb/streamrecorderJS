import React, { useEffect, useRef, useState } from "react";
import { Image as ImageIcon, RefreshCw } from "lucide-react";
import { apiRequest } from "@/shared/api/client";
import { Button } from "@/shared/components/ui/Button";
import { Modal } from "@/shared/components/ui/Modal";
import { useToast } from "@/shared/components/ui/ToastProvider";
import {
  FOLDER_COLORS,
  resizeImageFileToDataUrl,
  type WatchlistFolder,
  type WatchlistItem,
} from "./watchlistHelpers";

function WatchlistEditForm({
  item,
  folders,
  channelOptions,
  onClose,
  onSaved,
}: {
  item: WatchlistItem;
  folders: WatchlistFolder[];
  channelOptions: string[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const { showToast } = useToast();
  const [title, setTitle] = useState(item.title || "");
  const [url, setUrl] = useState(item.url || "");
  const [platform, setPlatform] = useState(item.platform || "other");
  const [folderId, setFolderId] = useState(item.folderId || "");
  const [channel, setChannel] = useState(item.channel || "");
  const [thumbnail, setThumbnail] = useState(item.thumbnail || "");
  const [memo, setMemo] = useState(item.memo || "");
  const [saving, setSaving] = useState(false);
  const [fetchingMeta, setFetchingMeta] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onPaste = async (e: ClipboardEvent) => {
      const items = e.clipboardData?.items;
      if (!items) return;
      for (const ci of Array.from(items)) {
        if (ci.type.startsWith("image/")) {
          const file = ci.getAsFile();
          if (!file) continue;
          e.preventDefault();
          try {
            const dataUrl = await resizeImageFileToDataUrl(file, 480);
            setThumbnail(dataUrl);
            showToast("클립보드 이미지를 썸네일로 적용했습니다.", "ok");
          } catch {
            showToast("이미지 변환에 실패했습니다.", "err");
          }
          break;
        }
      }
    };
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [showToast]);

  const handleFetchMeta = async () => {
    if (!url.trim()) return;
    setFetchingMeta(true);
    try {
      const res = await apiRequest<{ meta?: { title?: string; channel?: string; thumbnail?: string } }>(
        "/api/watchlist/metadata",
        { method: "POST", body: { url: url.trim(), platform } },
      );
      const m = res.meta;
      if (m) {
        if (m.title) setTitle(m.title);
        if (m.channel && !channel) setChannel(m.channel);
        if (m.thumbnail) setThumbnail(m.thumbnail);
        showToast("메타데이터를 불러왔습니다.", "ok");
      }
    } catch (err: any) {
      showToast(err?.message || "정보 수집 실패", "err");
    } finally {
      setFetchingMeta(false);
    }
  };

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    try {
      const dataUrl = await resizeImageFileToDataUrl(file, 480);
      setThumbnail(dataUrl);
      showToast("이미지 파일을 썸네일로 적용했습니다.", "ok");
    } catch {
      showToast("이미지 읽기 실패", "err");
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      await apiRequest(`/api/watchlist/items/${encodeURIComponent(item.id)}`, {
        method: "PUT",
        body: {
          title: title.trim() || url.trim(),
          url: url.trim(),
          platform,
          folderId,
          channel: channel.trim(),
          thumbnail: thumbnail.trim(),
          memo: memo.trim(),
        },
      });
      showToast("항목을 수정했습니다.", "ok");
      onSaved();
      onClose();
    } catch (err: any) {
      showToast(err?.message || "수정 실패", "err");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3">
      <label className="flex flex-col gap-1 text-[12px] font-semibold text-[var(--text-secondary)]">
        <span>제목</span>
        <input
          type="text"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          className="h-10 sm:h-9 px-3 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] text-[14px] sm:text-[13.5px] outline-none focus:border-[var(--accent)]"
        />
      </label>

      <div className="flex flex-col gap-1 text-[12px] font-semibold text-[var(--text-secondary)]">
        <span>URL 또는 로컬 경로</span>
        <div className="flex gap-1.5">
          <input
            type="text"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            className="flex-1 min-w-0 h-10 sm:h-9 px-3 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] font-mono text-[13px] sm:text-[12.5px] outline-none focus:border-[var(--accent)]"
          />
          <Button
            size="sm"
            variant="secondary"
            disabled={fetchingMeta || !url.trim()}
            onClick={handleFetchMeta}
            className="h-10 sm:h-9"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${fetchingMeta ? "animate-spin" : ""}`} />
            정보 수집
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-2.5">
        <label className="flex flex-col gap-1 text-[12px] font-semibold text-[var(--text-secondary)]">
          <span>플랫폼</span>
          <select
            value={platform}
            onChange={(e) => setPlatform(e.target.value)}
            className="h-10 sm:h-9 px-2.5 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] text-[14px] sm:text-[13px] outline-none focus:border-[var(--accent)]"
          >
            <option value="youtube">YouTube</option>
            <option value="patreon">Patreon</option>
            <option value="streamrecorderJS">녹화 · 스트리밍</option>
            <option value="other">기타</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-[12px] font-semibold text-[var(--text-secondary)]">
          <span>폴더</span>
          <select
            value={folderId}
            onChange={(e) => setFolderId(e.target.value)}
            className="h-10 sm:h-9 px-2.5 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] text-[14px] sm:text-[13px] outline-none focus:border-[var(--accent)]"
          >
            <option value="">미분류</option>
            {folders.map((f) => (
              <option key={f.id} value={f.id}>
                {f.name}
              </option>
            ))}
          </select>
        </label>
      </div>

      <label className="flex flex-col gap-1 text-[12px] font-semibold text-[var(--text-secondary)]">
        <span>스트리머 / 채널</span>
        <input
          type="text"
          list="wlModalChannelList"
          value={channel}
          onChange={(e) => setChannel(e.target.value)}
          placeholder="비워두면 미지정"
          className="h-10 sm:h-9 px-3 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] text-[14px] sm:text-[13.5px] outline-none focus:border-[var(--accent)]"
        />
        <datalist id="wlModalChannelList">
          {channelOptions.map((c) => (
            <option key={c} value={c} />
          ))}
        </datalist>
      </label>

      <div className="flex flex-col gap-1.5 text-[12px] font-semibold text-[var(--text-secondary)]">
        <span>썸네일 URL (또는 파일 선택 · Ctrl+V 이미지 붙여넣기)</span>
        <div className="flex gap-1.5">
          <input
            type="text"
            value={thumbnail}
            onChange={(e) => setThumbnail(e.target.value)}
            placeholder="https://... 또는 data:image/..."
            className="flex-1 min-w-0 h-10 sm:h-9 px-3 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] font-mono text-[13px] sm:text-[12px] outline-none focus:border-[var(--accent)]"
          />
          <Button
            size="sm"
            variant="secondary"
            className="h-10 sm:h-9"
            onClick={() => fileInputRef.current?.click()}
          >
            <ImageIcon className="w-3.5 h-3.5" />
            파일
          </Button>
          <input
            ref={fileInputRef}
            type="file"
            accept="image/*"
            className="hidden"
            onChange={handleFileChange}
          />
        </div>
        {thumbnail && (
          <div className="mt-1 rounded-[var(--radius-sm)] overflow-hidden border border-[var(--border)] bg-[var(--bg-inset)] w-[180px] aspect-video">
            <img src={thumbnail} alt="미리보기" className="w-full h-full object-cover" />
          </div>
        )}
      </div>

      <label className="flex flex-col gap-1 text-[12px] font-semibold text-[var(--text-secondary)]">
        <span>메모</span>
        <input
          type="text"
          value={memo}
          onChange={(e) => setMemo(e.target.value)}
          placeholder="간단한 메모"
          className="h-10 sm:h-9 px-3 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] text-[14px] sm:text-[13.5px] outline-none focus:border-[var(--accent)]"
        />
      </label>

      <div className="flex justify-end gap-2 pt-2 border-t border-[var(--border)]">
        <Button
          variant="secondary"
          size="md"
          className="flex-1 sm:flex-none h-11 sm:h-9 min-w-[88px] px-4 text-[14px] sm:text-[13px]"
          onClick={onClose}
        >
          취소
        </Button>
        <Button
          type="submit"
          variant="primary"
          size="md"
          className="flex-1 sm:flex-none h-11 sm:h-9 min-w-[88px] px-4 text-[14px] sm:text-[13px]"
          disabled={saving}
        >
          {saving ? "저장 중..." : "저장"}
        </Button>
      </div>
    </form>
  );
}

export function WatchlistEditModal({
  item,
  folders,
  channelOptions,
  onClose,
  onSaved,
}: {
  item: WatchlistItem | null;
  folders: WatchlistFolder[];
  channelOptions: string[];
  onClose: () => void;
  onSaved: () => void;
}) {
  return (
    <Modal
      open={Boolean(item)}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title="볼 영상 편집"
      maxWidthClass="max-w-[500px]"
    >
      {item && (
        <WatchlistEditForm
          key={item.id}
          item={item}
          folders={folders}
          channelOptions={channelOptions}
          onClose={onClose}
          onSaved={onSaved}
        />
      )}
    </Modal>
  );
}

function WatchlistFolderForm({
  editingFolder,
  onClose,
  onSaved,
}: {
  editingFolder: WatchlistFolder | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const { showToast } = useToast();
  const [name, setName] = useState(editingFolder?.name ?? "");
  const [color, setColor] = useState(editingFolder?.color || FOLDER_COLORS[0]);
  const [saving, setSaving] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const clean = name.trim();
    if (!clean) {
      showToast("폴더 이름을 입력하세요.", "warn");
      return;
    }
    setSaving(true);
    try {
      if (editingFolder) {
        await apiRequest(`/api/watchlist/folders/${encodeURIComponent(editingFolder.id)}`, {
          method: "PUT",
          body: { name: clean, color },
        });
        showToast("폴더를 수정했습니다.", "ok");
      } else {
        await apiRequest("/api/watchlist/folders", {
          method: "POST",
          body: { name: clean, color },
        });
        showToast("새 폴더를 만들었습니다.", "ok");
      }
      onSaved();
      onClose();
    } catch (err: any) {
      showToast(err?.message || "폴더 저장 실패", "err");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3">
      <label className="flex flex-col gap-1 text-[12px] font-semibold text-[var(--text-secondary)]">
        <span>폴더 이름</span>
        <input
          autoFocus
          type="text"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="예: 나중에 볼 게임 방송"
          className="h-10 sm:h-9 px-3 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-primary)] text-[14px] sm:text-[13.5px] outline-none focus:border-[var(--accent)]"
        />
      </label>

      <div className="flex flex-col gap-1.5 text-[12px] font-semibold text-[var(--text-secondary)]">
        <span>폴더 색상</span>
        <div className="flex flex-wrap gap-2.5 sm:gap-2">
          {FOLDER_COLORS.map((c) => (
            <button
              key={c}
              type="button"
              aria-label={`색상 ${c}`}
              onClick={() => setColor(c)}
              className={`w-8 h-8 sm:w-6 sm:h-6 rounded-full cursor-pointer transition-transform ${
                color === c
                  ? "scale-115 ring-2 ring-white ring-offset-2 ring-offset-[var(--bg-surface)]"
                  : "opacity-80 hover:opacity-100"
              }`}
              style={{ backgroundColor: c }}
            />
          ))}
        </div>
      </div>

      <div className="flex justify-end gap-2 pt-2 border-t border-[var(--border)]">
        <Button
          variant="secondary"
          size="md"
          className="flex-1 sm:flex-none h-11 sm:h-9 min-w-[88px] px-4 text-[14px] sm:text-[13px]"
          onClick={onClose}
        >
          취소
        </Button>
        <Button
          type="submit"
          variant="primary"
          size="md"
          className="flex-1 sm:flex-none h-11 sm:h-9 min-w-[88px] px-4 text-[14px] sm:text-[13px]"
          disabled={saving}
        >
          {saving ? "저장 중..." : editingFolder ? "수정" : "만들기"}
        </Button>
      </div>
    </form>
  );
}

export function WatchlistFolderModal({
  open,
  editingFolder,
  onClose,
  onSaved,
}: {
  open: boolean;
  editingFolder: WatchlistFolder | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  return (
    <Modal
      open={open}
      onOpenChange={(isOpen) => {
        if (!isOpen) onClose();
      }}
      title={editingFolder ? "폴더 수정" : "새 폴더 만들기"}
      maxWidthClass="max-w-[380px]"
    >
      {open && (
        <WatchlistFolderForm
          key={editingFolder ? editingFolder.id : "new"}
          editingFolder={editingFolder}
          onClose={onClose}
          onSaved={onSaved}
        />
      )}
    </Modal>
  );
}
