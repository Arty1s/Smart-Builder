import React from "react";

export default function Card({
  className = "",
  children,
}: {
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div
      className={`bg-[var(--panel)] border border-[var(--border)] rounded-[10px] p-4 text-[var(--text)] ${className}`}
    >
      {children}
    </div>
  );
}