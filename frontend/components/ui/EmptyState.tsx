import React from "react";
import Mascot from "@/components/chat/Mascot";

export default function EmptyState({
  title,
  description,
  mascot = false,
}: {
  title: string;
  description?: string;
  mascot?: boolean;
}) {
  return (
    <div className="text-center py-8">
      {mascot ? (
        <div className="mb-3 flex justify-center">
          <Mascot size={72} alt="" />
        </div>
      ) : null}
      <div className="text-sm font-medium text-[var(--text)]">{title}</div>
      {description ? <div className="text-xs text-[var(--muted)] mt-1">{description}</div> : null}
    </div>
  );
}
