import React from "react";

const MARK: Record<string, React.ReactNode> = {
  linkedin: <Letter>in</Letter>,
  facebook: <Letter>f</Letter>,
  x: <Letter>𝕏</Letter>,
  pinterest: <Letter>P</Letter>,
  tiktok: <Letter>♪</Letter>,
  instagram: (
    <g fill="none" stroke="#fff" strokeWidth="1.8">
      <rect x="6" y="6" width="12" height="12" rx="3.5" />
      <circle cx="12" cy="12" r="2.8" />
      <circle cx="15.4" cy="8.6" r="0.5" fill="#fff" />
    </g>
  ),
};

function Letter({ children }: { children: string }) {
  return (
    <text x="12" y="16.8" textAnchor="middle" fontSize="13.5" fontWeight="700" fill="#fff" fontFamily="Arial, sans-serif">
      {children}
    </text>
  );
}

export default function PlatformIcon({ platform, size = 24 }: { platform: string; size?: number }) {
  return (
    <span
      aria-hidden="true"
      className="inline-flex shrink-0 overflow-hidden rounded-[28%] ring-1 ring-white/10"
      style={{ background: "#2a2b2f", width: size, height: size }}
    >
      <svg viewBox="0 0 24 24" width={size} height={size}>
        {MARK[platform]}
      </svg>
    </span>
  );
}
