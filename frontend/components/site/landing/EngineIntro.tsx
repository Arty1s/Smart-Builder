import { INTRO_SEEN_KEY } from "./fx";

/**
 * Full-screen "engine boot" shown once per browser session before the hero.
 * The inline script hides it before first paint on repeat visits; fx.ts drives
 * the counter, the status line and the exit.
 */
const ORBIT = Array.from({ length: 8 }, (_, i) => {
  const a = (i / 8) * Math.PI * 2 - Math.PI / 2;
  return { x: 160 + Math.cos(a) * 118, y: 160 + Math.sin(a) * 118, i };
});

export default function EngineIntro() {
  return (
    <>
      <script
        dangerouslySetInnerHTML={{
          __html: `try{if(sessionStorage.getItem(${JSON.stringify(INTRO_SEEN_KEY)})==="1"||matchMedia("(prefers-reduced-motion: reduce)").matches)document.documentElement.classList.add("lx-intro-skip")}catch(e){}`,
        }}
      />
      <div className="lx-intro" data-intro role="status" aria-label="Loading Skept">
        <div className="lx-intro-core">
          <svg viewBox="0 0 320 320" className="lx-intro-svg" aria-hidden="true">
            <defs>
              <radialGradient id="lxCoreGlow" cx="50%" cy="50%" r="50%">
                <stop offset="0" stopColor="#79a1ff" stopOpacity="0.9" />
                <stop offset="0.45" stopColor="#2f6bff" stopOpacity="0.35" />
                <stop offset="1" stopColor="#2f6bff" stopOpacity="0" />
              </radialGradient>
              <linearGradient id="lxRing" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0" stopColor="#22d3ee" />
                <stop offset="1" stopColor="#2f6bff" />
              </linearGradient>
            </defs>
            <circle cx="160" cy="160" r="150" className="lx-ring lx-ring-ticks" />
            <circle cx="160" cy="160" r="132" className="lx-ring lx-ring-arc" stroke="url(#lxRing)" />
            <circle cx="160" cy="160" r="96" className="lx-ring lx-ring-arc2" stroke="url(#lxRing)" />
            {ORBIT.map(({ x, y, i }) => (
              <g key={i} className="lx-spoke" style={{ ["--i" as string]: i }}>
                <line x1="160" y1="160" x2={x} y2={y} pathLength={1} />
                <circle cx={x} cy={y} r="5" />
              </g>
            ))}
            <circle cx="160" cy="160" r="90" fill="url(#lxCoreGlow)" className="lx-core-glow" />
          </svg>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/brand/owl-badge.webp" alt="" className="lx-intro-badge" draggable={false} />
        </div>
        <div className="lx-intro-meta">
          <span className="lx-intro-pct"><span data-intro-pct>00</span>%</span>
          <span className="lx-intro-status" data-intro-status>Booting routing engine</span>
          <span className="lx-intro-bar"><span /></span>
        </div>
        <span className="lx-intro-skip-hint">Click to skip</span>
      </div>
    </>
  );
}
