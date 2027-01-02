import React from "react";

type Variant = "primary" | "secondary" | "ghost" | "danger";
type Size = "sm" | "md";

type Props = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  size?: Size;
};

export default function Button({
  variant = "primary",
  size = "md",
  className = "",
  ...props
}: Props) {
  const base =
    "inline-flex items-center justify-center gap-2 rounded-xl font-medium min-h-8 min-w-8 transition-colors active:translate-y-px disabled:opacity-50 disabled:pointer-events-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-ring)] focus-visible:ring-offset-0";
  const variants: Record<Variant, string> = {
    primary:
      "btn-primary bg-[var(--accent)] hover:bg-[var(--accent-hover)] text-[var(--on-accent)] font-semibold shadow-[0_1px_0_rgba(255,255,255,0.15)_inset,0_6px_16px_-6px_var(--accent-ring)]",
    secondary:
      "btn-secondary bg-[var(--panel)] hover:bg-[var(--hover)] text-[var(--text)] border border-[var(--border)] hover:border-[var(--border-strong)]",
    ghost: "text-[var(--text-secondary)] hover:text-[var(--text)] hover:bg-[var(--hover)]",
    danger: "btn-danger bg-red-600 hover:bg-red-700 text-white",
  };
  const sizes: Record<Size, string> = {
    sm: "px-3 py-1.5 text-xs",
    md: "px-4 py-2 text-sm",
  };
  return (
    <button className={`${base} ${variants[variant]} ${sizes[size]} ${className}`} {...props} />
  );
}