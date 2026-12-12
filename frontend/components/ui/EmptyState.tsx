import React from "react";
import Mascot from "@/components/chat/Mascot";

export default function EmptyState({
  title,
  description,
  mascot = false,
  action,
}: {
  title: string;
  description?: string;
  mascot?: boolean;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center py-10 text-center">
      {mascot ? (
        <div className="relative mb-4 flex justify-center">
          <div className="absolute inset-x-0 bottom-0 mx-auto h-4 w-20 rounded-[50%] bg-[var(--accent-subtle)] blur-[2px]" aria-hidden="true" />
          <Mascot size={96} alt="" />
        </div>
      ) : null}
      <div className="text-sm font-semibold text-[var(--text)]">{title}</div>
      {description ? <div className="mt-1 max-w-sm text-[13px] text-[var(--muted)]">{description}</div> : null}
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}
