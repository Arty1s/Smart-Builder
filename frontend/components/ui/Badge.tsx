import React from "react";

type Variant = "default" | "accent" | "success" | "warning" | "danger" | "muted";

type Props = React.HTMLAttributes<HTMLSpanElement> & {
  variant?: Variant;
};

const variants: Record<Variant, string> = {
  default: "bg-[var(--panel-2)] text-[var(--text-secondary)] border-[var(--border)]",
  accent: "bg-[var(--accent-subtle)] text-[var(--accent-text)] border-[var(--accent-ring)]",
  success: "bg-[var(--success-bg)] text-[var(--success)] border-[var(--success-line)]",
  warning: "bg-[var(--warning-bg)] text-[var(--warning)] border-[var(--warning-line)]",
  danger: "bg-red-500/15 text-red-600 dark:text-red-400 border-red-500/30",
  muted: "bg-[var(--panel-2)] text-[var(--muted)] border-[var(--border)]",
};

export default function Badge({ variant = "default", className = "", children, ...props }: Props) {
  return (
    <span
      className={`inline-flex items-center gap-1 text-[10.5px] px-2 py-0.5 rounded-full border font-medium tracking-wide ${variants[variant]} ${className}`}
      {...props}
    >
      {children}
    </span>
  );
}