import React from "react";

const colors: Record<string, string> = {
  General: "bg-[var(--hover)] text-[var(--text-secondary)]",
  Website: "bg-blue-500/15 text-blue-400",
  Application: "bg-indigo-500/15 text-indigo-400",
  Coding: "bg-emerald-500/15 text-emerald-400",
  Research: "bg-amber-500/15 text-amber-400",
  Writing: "bg-pink-500/15 text-pink-400",
  "Data analysis": "bg-cyan-500/15 text-cyan-400",
  Design: "bg-purple-500/15 text-purple-400",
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