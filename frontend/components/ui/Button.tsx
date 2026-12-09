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
    "inline-flex items-center justify-center gap-2 rounded-md font-medium min-h-8 min-w-8 transition-colors disabled:opacity-50 disabled:pointer-events-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)] focus-visible:ring-offset-0";
  const variants: Record<Variant, string> = {
    primary: "bg-[var(--accent)] hover:bg-[var(--accent-hover)] text-white font-semibold text-sm",
    secondary:
      "bg-[var(--panel)] hover:bg-[var(--bg)] text-[var(--text)] border border-[var(--border)]",
    ghost: "text-[var(--text)] hover:bg-[var(--panel)]",
    danger: "bg-red-600 hover:bg-red-700 text-white",
  };
  const sizes: Record<Size, string> = {
    sm: "px-2.5 py-1.5 text-xs",
    md: "px-3 py-2 text-sm",
  };
  return (
    <button className={`${base} ${variants[variant]} ${sizes[size]} ${className}`} {...props} />
  );
}