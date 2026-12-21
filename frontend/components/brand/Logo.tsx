import React from "react";

/** Round owl badge plus the "Skept" wordmark. */
export default function Logo({
  size = 32,
  showWordmark = true,
  className = "",
}: {
  size?: number;
  showWordmark?: boolean;
  className?: string;
}) {
  return (
    <span className={`inline-flex items-center gap-2.5 ${className}`}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src="/brand/owl-badge.webp"
        alt=""
        aria-hidden="true"
        width={size}
        height={size}
        draggable={false}
        className="shrink-0 select-none drop-shadow-[0_2px_10px_rgba(47,107,255,0.35)]"
        style={{ width: size, height: size, objectFit: "contain" }}
      />
      {showWordmark && (
        <span className="text-[18px] font-semibold tracking-[-0.03em] text-[var(--text)]">Skept</span>
      )}
    </span>
  );
}
