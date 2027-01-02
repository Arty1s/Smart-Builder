"use client";

import React, { useEffect, useRef } from "react";

/**
 * The night sea behind the signed-in app: a seamless 15 second loop of waves,
 * with a few drifting specks on the chat home.
 *
 * `calm` dims the water for pages people read (usage, projects, settings).
 * Visitors who prefer reduced motion or save data get the still poster only.
 */
export default function SeaBackdrop({ calm = false }: { calm?: boolean }) {
  const videoRef = useRef<HTMLVideoElement | null>(null);

  useEffect(() => {
    const video = videoRef.current;
    if (!video || typeof window.matchMedia !== "function") return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    const saveData = (navigator as { connection?: { saveData?: boolean } }).connection?.saveData;
    const sync = () => {
      if (reduced.matches || saveData || document.hidden) {
        video.pause();
        return;
      }
      if (!video.src) video.src = window.matchMedia("(max-width: 767px)").matches ? "/media/sea-loop-small.mp4" : "/media/sea-loop.mp4";
      // Autoplay can be refused (battery saver); the poster stays up.
      video.play()?.catch(() => {});
    };
    sync();
    reduced.addEventListener("change", sync);
    document.addEventListener("visibilitychange", sync);
    return () => {
      reduced.removeEventListener("change", sync);
      document.removeEventListener("visibilitychange", sync);
    };
  }, []);

  return (
    <div className={`app-sea ${calm ? "is-calm" : ""}`} aria-hidden="true">
      <video ref={videoRef} poster="/media/sea-loop.jpg" muted loop playsInline preload="none" tabIndex={-1} />
      {calm ? null : <Specks />}
    </div>
  );
}

const SPECK_COUNT = 46;

function Specks() {
  const ref = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas || typeof window.matchMedia !== "function") return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const specks = Array.from({ length: SPECK_COUNT }, () => ({
      x: Math.random(),
      y: Math.random(),
      r: 0.6 + Math.random() * 1.5,
      fall: 0.008 + Math.random() * 0.016,
      phase: Math.random() * Math.PI * 2,
    }));
    let w = 0;
    let h = 0;
    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = canvas.clientWidth;
      h = canvas.clientHeight;
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    window.addEventListener("resize", resize);

    let raf = 0;
    let last = performance.now();
    const draw = (now: number) => {
      raf = requestAnimationFrame(draw);
      const dt = (now - last) / 1000;
      if (dt < 1 / 32) return; // about 30 fps is plenty for a slow drift
      last = now;
      ctx.clearRect(0, 0, w, h);
      ctx.fillStyle = "#dbe8ff";
      for (const s of specks) {
        s.y = (s.y + s.fall * Math.min(dt, 0.1)) % 1;
        const sway = Math.sin(now / 2600 + s.phase) * 12;
        ctx.globalAlpha = 0.25 + s.r * 0.25;
        ctx.beginPath();
        ctx.arc(s.x * w + sway, s.y * (h + 10) - 5, s.r, 0, Math.PI * 2);
        ctx.fill();
      }
    };
    raf = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", resize);
    };
  }, []);

  return <canvas ref={ref} />;
}
