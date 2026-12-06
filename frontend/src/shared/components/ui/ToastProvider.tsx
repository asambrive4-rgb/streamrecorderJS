// 역할: 앱 전역 플로팅 토스트 알림 제공자 및 상태 도트 스타일

import React, { createContext, useCallback, useContext, useRef, useState } from "react";
import { cn } from "@/shared/utils/cn";

export type ToastType = "ok" | "warn" | "err";

export interface ToastAction {
  label: string;
  onClick: () => void;
}

export interface ToastItem {
  id: string;
  message: string;
  type: ToastType;
  action?: ToastAction;
  leaving?: boolean;
}

interface ToastContextValue {
  showToast: (
    message: string,
    type?: ToastType,
    options?: { durationMs?: number; action?: ToastAction },
  ) => string;
  dismissToast: (id: string) => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const timersRef = useRef<Map<string, number>>(new Map());

  const dismissToast = useCallback((id: string) => {
    const existing = timersRef.current.get(id);
    if (existing !== undefined) {
      window.clearTimeout(existing);
      timersRef.current.delete(id);
    }
    setToasts((prev) => prev.map((t) => (t.id === id ? { ...t, leaving: true } : t)));
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 220);
  }, []);

  const showToast = useCallback(
    (
      message: string,
      type: ToastType = "ok",
      options?: { durationMs?: number; action?: ToastAction },
    ) => {
      const id = `toast-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      const durationMs = options?.durationMs ?? (options?.action ? 5500 : 3000);
      setToasts((prev) => [...prev.slice(-4), { id, message, type, action: options?.action }]);
      const timer = window.setTimeout(() => {
        timersRef.current.delete(id);
        dismissToast(id);
      }, durationMs);
      timersRef.current.set(id, timer);
      return id;
    },
    [dismissToast],
  );

  return (
    <ToastContext.Provider value={{ showToast, dismissToast }}>
      {children}
      <div
        aria-live="polite"
        className="fixed bottom-4 right-4 z-[200] flex flex-col gap-2 max-w-[360px] pointer-events-none"
      >
        {toasts.map((t) => (
          <div
            key={t.id}
            role="status"
            className={cn(
              "pointer-events-auto flex items-center justify-between gap-3 px-4 py-3 rounded-[var(--radius-md)] bg-[var(--bg-elevated)] text-[var(--text-primary)] shadow-[var(--shadow-popover)] text-[13px] transition-all duration-200",
              t.leaving ? "opacity-0 translate-y-1" : "opacity-100 translate-y-0",
            )}
          >
            <div className="flex items-center gap-2.5 min-w-0">
              <span
                className={cn(
                  "w-2 h-2 rounded-full shrink-0",
                  t.type === "ok" && "bg-[var(--status-green)]",
                  t.type === "warn" && "bg-[var(--status-amber)]",
                  t.type === "err" && "bg-[var(--status-red)]",
                )}
              />
              <span className="leading-snug break-words">{t.message}</span>
            </div>
            {t.action && (
              <button
                type="button"
                onClick={() => {
                  t.action?.onClick();
                  dismissToast(t.id);
                }}
                className="shrink-0 px-2.5 py-1 rounded-[var(--radius-xs)] bg-[var(--accent-container)] text-[var(--accent-on-container)] font-semibold text-[12px] hover:bg-[var(--accent)] hover:text-[var(--accent-on)] transition-colors cursor-pointer"
              >
                {t.action.label}
              </button>
            )}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    throw new Error("useToast must be used within ToastProvider");
  }
  return ctx;
}
