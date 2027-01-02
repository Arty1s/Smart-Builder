import React from "react";

/**
 * Chat header. Routing lives in the composer (one control, next to Send),
 * so the header is only the conversation title, sharing and the canvas.
 */
export default function TopBar({ title, actions }: { title?: string | null; actions?: React.ReactNode }) {
  if (!title) return null;
  return (
    <div className="relative flex shrink-0 items-center px-5 py-3.5 sm:px-8">
      <h1 className="min-w-0 truncate text-[15px] font-medium tracking-normal text-[var(--text)]">{title}</h1>
      {actions ? <div className="ml-auto flex shrink-0 items-center gap-2 pl-3">{actions}</div> : null}
    </div>
  );
}
