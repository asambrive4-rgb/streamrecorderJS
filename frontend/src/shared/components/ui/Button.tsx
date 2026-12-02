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
