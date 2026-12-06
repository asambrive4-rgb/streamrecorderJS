import React, { useState } from "react";
import { Button, FieldLabel, Input, Modal, useToast } from "@/shared/components/ui";
import { apiRequest } from "@/shared/api/client";
import { PROFILE_COLORS } from "@/shared/constants/palette";
import type { StreamerProfile } from "@/webapp/types";

function StreamerModalForm({
  editing,
  onClose,
  onSaved,
}: {
  editing: StreamerProfile | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const { showToast } = useToast();
  const [sid, setSid] = useState(editing?.id ?? "");
  const [name, setName] = useState(editing?.name ?? "");
  const [color, setColor] = useState(editing?.color || PROFILE_COLORS[0]);
  const [saving, setSaving] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      if (editing) {
        await apiRequest(`/api/streamers/${encodeURIComponent(editing.id)}`, {
          method: "PUT",
          body: { name: name.trim(), color },
        });
        showToast("스트리머 정보를 수정했습니다.", "ok");
      } else {
        await apiRequest("/api/streamers", {
          method: "POST",
          body: { id: sid.trim(), name: name.trim(), color },
        });
        showToast("스트리머를 추가했습니다.", "ok");
      }
      onSaved();
      onClose();
    } catch (err: any) {
      showToast(err?.message || "저장 실패", "err");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3">
      <FieldLabel label="트위치 ID 또는 채널 URL">
        <Input
          type="text"
          value={sid}
          disabled={Boolean(editing)}
          onChange={(e) => setSid(e.target.value)}
          placeholder="예: zukivors 또는 https://www.twitch.tv/zukivors"
          className="font-mono text-[13px] sm:text-[12.5px]"
        />
      </FieldLabel>

      <FieldLabel label="표시 이름">
        <Input
          type="text"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="비워두면 ID와 동일"
          className="text-[14px] sm:text-[13.5px]"
        />
      </FieldLabel>

      <div className="flex flex-col gap-1.5 text-[12px] font-semibold text-[var(--text-secondary)]">
        <span>프로필 강조 색상</span>
        <div className="flex flex-wrap gap-2.5 sm:gap-2">
          {PROFILE_COLORS.map((c) => (
            <button
              key={c}
              type="button"
              aria-label={`색상 ${c}`}
              onClick={() => setColor(c)}
              className={`w-8 h-8 sm:w-6 sm:h-6 rounded-full cursor-pointer transition-transform inline-flex items-center justify-center ${
                color === c ? "scale-120 shadow-[var(--shadow-subtle)]" : "opacity-75 hover:opacity-100"
              }`}
              style={{ backgroundColor: c }}
            >
              {color === c && <span className="w-2 h-2 rounded-full bg-white" />}
            </button>
          ))}
        </div>
      </div>

      <div className="flex justify-end gap-2 pt-2">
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
          {saving ? "저장 중..." : editing ? "수정" : "추가"}
        </Button>
      </div>
    </form>
  );
}

export function StreamerModal({
  open,
  editing,
  onClose,
  onSaved,
}: {
  open: boolean;
  editing: StreamerProfile | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  return (
    <Modal
      open={open}
      onOpenChange={(isOpen) => {
        if (!isOpen) onClose();
      }}
      title={editing ? "스트리머 정보 수정" : "스트리머 추가"}
      maxWidthClass="max-w-[400px]"
    >
      {open && (
        <StreamerModalForm
          key={editing ? editing.id : "new"}
          editing={editing}
          onClose={onClose}
          onSaved={onSaved}
        />
      )}
    </Modal>
  );
}
