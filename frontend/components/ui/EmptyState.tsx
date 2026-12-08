import React from "react";

export default function EmptyState({ title, description }: { title: string; description?: string }) {
  return (
    <div className="text-center py-8">
      <div className="text-sm font-medium text-[var(--text)]">{title}</div>
      {description ? <div className="text-xs text-[var(--muted)] mt-1">{description}</div> : null}
    </div>
  );
}