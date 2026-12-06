// 역할: 앱 전역 입력창·텍스트영역·셀렉트·필드 라벨 공통 폼 규격 컴포넌트

import React from "react";
import { cn } from "@/shared/utils/cn";

export interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  uiSize?: "sm" | "md";
}

export const Input = React.forwardRef<HTMLInputElement, InputProps>(
  ({ className, uiSize = "md", ...props }, ref) => {
    return (
      <input
        ref={ref}
        className={cn(
          "w-full rounded-[var(--radius-sm)] border-0 bg-[var(--bg-inset)] text-[var(--text-primary)] placeholder:text-[var(--text-tertiary)] outline-none focus:bg-[var(--bg-inset-hover)] transition-colors duration-150 disabled:opacity-55 disabled:cursor-not-allowed",
          uiSize === "sm" && "h-10 sm:h-8 px-3 text-[14px] sm:text-[12.5px]",
          uiSize === "md" && "h-10 sm:h-9 px-3.5 text-[14px] sm:text-[13px]",
          className,
        )}
        {...props}
      />
    );
  },
);
Input.displayName = "Input";

export const Textarea = React.forwardRef<
  HTMLTextAreaElement,
  React.TextareaHTMLAttributes<HTMLTextAreaElement>
>(({ className, ...props }, ref) => {
  return (
    <textarea
      ref={ref}
      className={cn(
        "w-full p-3 rounded-[var(--radius-sm)] border-0 bg-[var(--bg-inset)] text-[var(--text-primary)] placeholder:text-[var(--text-tertiary)] text-[14px] sm:text-[12.5px] outline-none focus:bg-[var(--bg-inset-hover)] transition-colors duration-150 resize-y",
        className,
      )}
      {...props}
    />
  );
});
Textarea.displayName = "Textarea";

export interface SelectProps extends React.SelectHTMLAttributes<HTMLSelectElement> {
  uiSize?: "sm" | "md";
}

export const Select = React.forwardRef<HTMLSelectElement, SelectProps>(
  ({ className, uiSize = "md", ...props }, ref) => {
    return (
      <select
        ref={ref}
        className={cn(
          "rounded-[var(--radius-sm)] border-0 bg-[var(--bg-inset)] text-[var(--text-primary)] outline-none focus:bg-[var(--bg-inset-hover)] transition-colors duration-150 cursor-pointer",
          uiSize === "sm" && "h-10 sm:h-8 px-2.5 text-[14px] sm:text-[12.5px]",
          uiSize === "md" && "h-10 sm:h-9 px-3 text-[14px] sm:text-[13px]",
          className,
        )}
        {...props}
      />
    );
  },
);
Select.displayName = "Select";

export function FieldLabel({
  label,
  hint,
  children,
  className,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <label className={cn("flex flex-col gap-1.5 text-[12px] font-semibold text-[var(--text-secondary)]", className)}>
      <span>{label}</span>
      {children}
      {hint && <span className="text-[11.5px] font-normal text-[var(--text-tertiary)]">{hint}</span>}
    </label>
  );
}
