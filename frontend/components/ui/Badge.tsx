import React from "react";

type Variant = "default" | "accent" | "success" | "warning" | "danger" | "muted";

type Props = React.HTMLAttributes<HTMLSpanElement> & {
  variant?: Variant;
};

const variants: Record<Variant, string> = {
  default: "bg-[var(--panel)] text-[var(--text)] border-[var(--border)]",
  accent: "bg-[var(--accent)]/15 text-[var(--accent-text)] border-[var(--accent)]/30",
  success: "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border-emerald-500/30",
  warning: "bg-amber-500/15 text-amber-600 dark:text-amber-400 border-amber-500/30",
  danger: "bg-red-500/15 text-red-600 dark:text-red-400 border-red-500/30",
  muted: "bg-[var(--bg)] text-[var(--muted)] border-[var(--border)]",
};

export default function Badge({ variant = "default", className = "", children, ...props }: Props) {
  return (
    <span
      className={`inline-flex items-center text-[10px] px-1.5 py-0.5 rounded border font-medium tracking-wide ${variants[variant]} ${className}`}
      {...props}
    >
      {children}
    </span>
  );
}