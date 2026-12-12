import React from "react";

export default function Input(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      {...props}
      className={`w-full bg-[var(--panel)] border border-[var(--border)] rounded-[10px] px-3 py-2 text-sm text-[var(--text)] placeholder:text-[var(--muted)] hover:border-[var(--border-strong)] focus:outline-none focus:border-[var(--accent)] focus:ring-4 focus:ring-[var(--accent-subtle)] ${props.className ?? ""}`}
    />
  );
}