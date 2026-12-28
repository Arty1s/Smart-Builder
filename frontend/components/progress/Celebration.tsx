"use client";

import React, { useEffect, useRef } from "react";
import { Trophy, X, Zap } from "lucide-react";
import type { Win } from "@/lib/progress";

const COLORS = ["#7cc4ff", "#3d6cff", "#a78bfa", "#f0a0ff", "#fbbf24", "#34d399"];

/** Shown only for a level or milestone that was really reached, then gone by itself. */
export default function Celebration({ wins, onClose }: { wins: Win[]; onClose: () => void }) {
  useEffect(() => {
    if (!wins.length) return;
    try {
      navigator.vibrate?.([14, 50, 22]);
    } catch {}
    const t = setTimeout(onClose, 7000);
    return () => clearTimeout(t);
  }, [wins, onClose]);

  if (!wins.length) return null;
  const [main, ...rest] = [...wins].reverse(); // a new level outranks a milestone
  const Icon = main.kind === "level" ? Zap : Trophy;
  return (
    <div className="pointer-events-none absolute inset-x-0 top-4 z-30 flex justify-center px-4" role="status">
      <Confetti />
      <div className={`win tile tone-${main.tone} pointer-events-auto flex w-full max-w-[420px] items-center gap-4 p-4 pr-3`}>
        <span className="win-icon chip-icon h-12 w-12 rounded-2xl" aria-hidden="true">
          <Icon size={22} />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-[18px] font-semibold tracking-[-0.02em]">{main.title}</p>
          <p className="text-[13px] text-[var(--text-secondary)]">{main.detail}</p>
          {rest.map((w) => (
            <p key={w.title} className="mt-0.5 text-[13px] text-[var(--text-secondary)]">
              Also: <span className="font-medium text-[var(--text)]">{w.title}</span>
            </p>
          ))}
        </div>
        <button type="button" onClick={onClose} aria-label="Dismiss" className="self-start rounded-lg p-1.5 text-[var(--muted)] hover:text-[var(--text)]">
          <X size={16} />
        </button>
      </div>
    </div>
  );
}

/** One short burst. Skipped entirely for people who prefer less motion. */
function Confetti() {
  const ref = useRef<HTMLCanvasElement | null>(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = canvas.clientWidth, h = canvas.clientHeight;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    ctx.scale(dpr, dpr);
    const bits = Array.from({ length: 70 }, (_, i) => {
      const angle = Math.PI * (0.1 + 0.8 * Math.random());
      const speed = 160 + Math.random() * 320;
      return { vx: Math.cos(angle) * speed, vy: -Math.sin(angle) * speed * 0.55, size: 4 + Math.random() * 5, spin: Math.random() * 6, color: COLORS[i % COLORS.length] };
    });
    const start = performance.now();
    let raf = 0;
    const draw = (now: number) => {
      const t = (now - start) / 1000;
      ctx.clearRect(0, 0, w, h);
      if (t > 1.8) return;
      ctx.globalAlpha = Math.max(0, 1 - t / 1.8);
      for (const b of bits) {
        ctx.save();
        ctx.translate(w / 2 + b.vx * t, 60 + b.vy * t + 420 * t * t);
        ctx.rotate(b.spin * (1 + t * 3));
        ctx.fillStyle = b.color;
        ctx.fillRect(-b.size / 2, -b.size / 4, b.size, b.size / 2);
        ctx.restore();
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, []);
  return <canvas ref={ref} className="absolute left-0 top-0 h-[70vh] w-full" aria-hidden="true" />;
}
