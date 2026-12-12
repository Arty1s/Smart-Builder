import React from "react";

/** Owl-head badge plus the "Skept" wordmark. */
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
      <span
        className="relative inline-flex shrink-0 items-center justify-center overflow-hidden rounded-[10px] bg-[#0d1428] ring-1 ring-inset ring-white/10"
        style={{ width: size, height: size }}
        aria-hidden="true"
      >
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src="/brand/owl-head.webp"
          alt=""
          width={size}
          height={size}
          draggable={false}
          className="select-none"
          style={{ width: size * 0.96, height: size * 0.96, marginTop: size * 0.08, objectFit: "contain" }}
        />
      </span>
      {showWordmark && (
        <span className="text-[17px] font-semibold tracking-tight text-[var(--text)]">Skept</span>
      )}
    </span>
  );
}
