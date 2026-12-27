import React from "react";

/**
 * Chat header. Routing lives in the composer (one control, next to Send),
 * so the header is only the conversation title.
 */
export default function TopBar({ title }: { title?: string | null }) {
  if (!title) return null;
  return (
    <div className="relative flex shrink-0 items-center px-5 py-3.5 sm:px-8">
      <h1 className="min-w-0 truncate text-[15px] font-medium tracking-normal text-[var(--text)]">{title}</h1>
    </div>
  );
}
