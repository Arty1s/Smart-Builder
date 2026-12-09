import React from "react";

const colors: Record<string, string> = {
  General: "bg-[var(--hover)] text-[var(--text-secondary)]",
  Website: "bg-[var(--accent-subtle)] text-[var(--accent-text)]",
  Application: "bg-[var(--accent-subtle)] text-[var(--accent-text)]",
  Coding: "bg-[var(--accent-subtle)] text-[var(--accent-text)]",
  Research: "bg-[var(--accent-subtle)] text-[var(--accent-text)]",
  Writing: "bg-[var(--accent-subtle)] text-[var(--accent-text)]",
  "Data analysis": "bg-[var(--accent-subtle)] text-[var(--accent-text)]",
  Design: "bg-[var(--accent-subtle)] text-[var(--accent-text)]",
  Automatic: "bg-[var(--hover)] text-[var(--text-secondary)]",
};

export default function ProjectTypeChip({ type }: { type?: string | null }) {
  const t = (type || "General").toString();
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-medium ${colors[t] || colors.General}`}
    >
      {t}
    </span>
  );
}