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
      className={`card bg-[var(--panel)] border border-[var(--border)] rounded-[14px] p-5 text-[var(--text)] shadow-[var(--shadow-sm)] ${className}`}
    >
      {children}
    </div>
  );
}