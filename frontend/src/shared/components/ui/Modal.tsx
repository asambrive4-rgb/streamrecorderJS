// 역할: Radix Dialog 기반 모달·확인 다이얼로그·입력 프롬프트 UI 프리미티브

import React, { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Button } from "./Button";
import { AppIcon, AppIcons } from "./Icons";
import { cn } from "@/shared/utils/cn";

export interface ModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
  maxWidthClass?: string;
}

export function Modal({
  open,
  onOpenChange,
  title,
  children,
  footer,
  maxWidthClass = "max-w-[440px]",
}: ModalProps) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[150] bg-[var(--backdrop-scrim)] backdrop-blur-[3px]" />
        <Dialog.Content
          aria-describedby={undefined}
          className={cn(
            "fixed left-1/2 top-1/2 z-[151] w-[calc(100vw-28px)] -translate-x-1/2 -translate-y-1/2 rounded-[var(--radius-xl)] bg-[var(--bg-elevated)] text-[var(--text-primary)] shadow-[var(--shadow-modal)] outline-none",
            maxWidthClass,
          )}
        >
          <div className="flex items-center justify-between px-5 pt-5 pb-2">
            <Dialog.Title className="text-[16px] font-bold tracking-tight m-0">
              {title}
            </Dialog.Title>
            <Dialog.Close asChild>
              <button
                type="button"
                aria-label="닫기"
                className="w-9 h-9 sm:w-8 sm:h-8 inline-flex items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--bg-inset)] hover:text-[var(--text-primary)] transition-colors cursor-pointer"
              >
                <AppIcon icon={AppIcons.close} size="md" />
              </button>
            </Dialog.Close>
          </div>
          <div className="px-5 py-3 max-h-[75vh] overflow-y-auto">{children}</div>
          {footer && (
            <div className="flex items-center justify-end gap-2 px-5 pb-5 pt-2">
              {footer}
            </div>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export interface ConfirmDialogState {
  open: boolean;
  title: string;
  message: string;
  confirmLabel?: string;
  danger?: boolean;
  onConfirm: () => void;
}

export function ConfirmDialog({
  state,
  onClose,
}: {
  state: ConfirmDialogState | null;
  onClose: () => void;
}) {
  return (
    <Modal
      open={Boolean(state?.open)}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={state?.title || "확인"}
      maxWidthClass="max-w-[400px]"
      footer={
        <>
          <Button
            variant="secondary"
            size="md"
            className="flex-1 sm:flex-none h-11 sm:h-9 min-w-[88px] px-4 text-[14px] sm:text-[13px]"
            onClick={onClose}
          >
            취소
          </Button>
          <Button
            variant={state?.danger ? "danger" : "primary"}
            size="md"
            className="flex-1 sm:flex-none h-11 sm:h-9 min-w-[88px] px-4 text-[14px] sm:text-[13px]"
            onClick={() => {
              const fn = state?.onConfirm;
              onClose();
              fn?.();
            }}
          >
            {state?.confirmLabel || "확인"}
          </Button>
        </>
      }
    >
      <div className="flex items-start gap-3">
        <span
          className={cn(
            "w-9 h-9 rounded-[12px] inline-flex items-center justify-center shrink-0 mt-0.5",
            state?.danger
              ? "bg-[var(--status-red-tint)] text-[var(--status-red-text)]"
              : "bg-[var(--accent-tint)] text-[var(--accent-text)]",
          )}
        >
          <AppIcon icon={state?.danger ? AppIcons.delete : AppIcons.alert} size="md" />
        </span>
        <p className="text-[13.5px] text-[var(--text-secondary)] whitespace-pre-line m-0 leading-relaxed pt-0.5">
          {state?.message}
        </p>
      </div>
    </Modal>
  );
}

export interface PromptDialogState {
  open: boolean;
  title: string;
  label: string;
  initialValue?: string;
  placeholder?: string;
  confirmLabel?: string;
  onSubmit: (value: string) => void;
}

function PromptDialogBody({
  state,
  onClose,
}: {
  state: PromptDialogState;
  onClose: () => void;
}) {
  const [value, setValue] = useState(state.initialValue ?? "");

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const fn = state.onSubmit;
    const val = value;
    onClose();
    fn?.(val);
  };

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3.5">
      <label className="flex flex-col gap-1.5 text-[12.5px] font-semibold text-[var(--text-secondary)]">
        <span>{state.label}</span>
        <input
          autoFocus
          type="text"
          value={value}
          placeholder={state.placeholder}
          onChange={(e) => setValue(e.target.value)}
          className="w-full h-11 sm:h-9 px-3.5 rounded-[var(--radius-sm)] border-0 bg-[var(--bg-inset)] text-[var(--text-primary)] placeholder:text-[var(--text-tertiary)] text-[15px] sm:text-[13.5px] outline-none focus:bg-[var(--bg-inset-hover)] transition-colors duration-150"
        />
      </label>
      <div className="flex justify-end gap-2 pt-1 pb-1">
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
        >
          {state.confirmLabel || "확인"}
        </Button>
      </div>
    </form>
  );
}

export function PromptDialog({
  state,
  onClose,
}: {
  state: PromptDialogState | null;
  onClose: () => void;
}) {
  return (
    <Modal
      open={Boolean(state?.open)}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={state?.title || "입력"}
      maxWidthClass="max-w-[380px]"
    >
      {state?.open && (
        <PromptDialogBody
          key={`${state.title}:${state.initialValue ?? ""}`}
          state={state}
          onClose={onClose}
        />
      )}
    </Modal>
  );
}
