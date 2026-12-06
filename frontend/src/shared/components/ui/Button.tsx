// 역할: 앱 전역 기본 버튼 및 아이콘 전용 버튼 규격 컴포넌트

import React from "react";
import { cn } from "@/shared/utils/cn";

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "secondary" | "danger" | "ghost" | "success";
  size?: "md" | "sm" | "xs";
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = "secondary", size = "md", type = "button", ...props }, ref) => {
    return (
      <button
        ref={ref}
        type={type}
        className={cn(
          "inline-flex items-center justify-center gap-1.5 font-semibold rounded-[var(--radius-sm)] transition-colors duration-150 cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed whitespace-nowrap select-none",
          variant === "primary" &&
            "bg-[var(--accent)] text-[var(--accent-on)] hover:bg-[var(--accent-hover)] border border-transparent",
          variant === "secondary" &&
            "bg-[var(--bg-inset)] text-[var(--text-primary)] border border-[var(--border-strong)] hover:bg-[var(--bg-surface-hover)]",
          variant === "danger" &&
            "bg-[var(--status-red)] text-white hover:bg-[var(--status-red-hover)] border border-transparent",
          variant === "success" &&
            "bg-[var(--status-green)] text-white hover:bg-[var(--status-green-hover)] border border-transparent",
          variant === "ghost" &&
            "bg-transparent text-[var(--text-secondary)] border border-transparent hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]",
          size === "md" && "h-11 sm:h-[36px] px-4 sm:px-3.5 text-[14px] sm:text-[13px]",
          size === "sm" && "h-10 sm:h-[32px] px-3.5 sm:px-3 text-[13.5px] sm:text-[12.5px]",
          size === "xs" && "h-9 sm:h-[26px] px-3 sm:px-2 text-[12.5px] sm:text-[11.5px]",
          className,
        )}
        {...props}
      />
    );
  },
);
Button.displayName = "Button";

export interface IconButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  "aria-label": string;
  variant?: "secondary" | "ghost" | "danger";
  size?: "sm" | "md";
}

export const IconButton = React.forwardRef<HTMLButtonElement, IconButtonProps>(
  ({ className, variant = "ghost", size = "md", type = "button", ...props }, ref) => {
    return (
      <button
        ref={ref}
        type={type}
        className={cn(
          "inline-flex items-center justify-center rounded-[var(--radius-sm)] transition-colors duration-150 cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed shrink-0 select-none",
          variant === "secondary" &&
            "border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]",
          variant === "ghost" &&
            "border border-transparent bg-transparent text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]",
          variant === "danger" &&
            "border border-transparent bg-transparent text-[var(--text-secondary)] hover:bg-[var(--status-red-tint)] hover:text-[var(--status-red-text)]",
          size === "md" && "h-10 w-10 sm:h-8 sm:w-8",
          size === "sm" && "h-8 w-8 sm:h-7 sm:w-7",
          className,
        )}
        {...props}
      />
    );
  },
);
IconButton.displayName = "IconButton";
