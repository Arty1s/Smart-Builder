import React from "react";

/** Progress ring. Reads its colour from the nearest .tone-*. */
export default function Ring({ share, size, stroke, label, children }: { share: number; size: number; stroke: number; label: string; children?: React.ReactNode }) {
  const id = React.useId();
  const r = (size - stroke) / 2;
  const length = 2 * Math.PI * r;
  const pct = Math.min(1, Math.max(0, share));
  return (
    <div
      className="relative inline-flex shrink-0 items-center justify-center"
      style={{ width: size, height: size }}
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(pct * 100)}
    >
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="absolute inset-0 -rotate-90" aria-hidden="true">
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="rgb(var(--t2))" />
            <stop offset="1" stopColor="rgb(var(--t1))" />
          </linearGradient>
        </defs>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="rgba(148,170,230,0.16)" strokeWidth={stroke} />
        {pct > 0 ? (
          <circle
            className="ring-fill"
            cx={size / 2}
            cy={size / 2}
            r={r}
            fill="none"
            stroke={`url(#${id})`}
            strokeWidth={stroke}
            strokeLinecap="round"
            strokeDasharray={length}
            strokeDashoffset={length * (1 - pct)}
          />
        ) : null}
      </svg>
      <div className="relative text-center">{children}</div>
    </div>
  );
}
