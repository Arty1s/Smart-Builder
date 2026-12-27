import React from "react";

export default function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description?: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center py-10 text-center">
      <div className="text-sm font-semibold text-[var(--text)]">{title}</div>
      {description ? <div className="mt-1 max-w-sm text-[13px] text-[var(--muted)]">{description}</div> : null}
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}
