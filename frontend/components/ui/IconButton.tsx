import React from "react";

/** A square button that shows only an icon. The label is its tooltip and its name for screen readers. */
export default function IconButton({
  label,
  active,
  className = "",
  children,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { label: string; active?: boolean }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      aria-pressed={active}
      className={`inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg hover:bg-[var(--hover)] hover:text-[var(--text)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-ring)] ${
        active ? "bg-[var(--hover)] text-[var(--text)]" : "text-[var(--muted)]"
      } ${className}`}
      {...props}
    >
      {children}
    </button>
  );
}
