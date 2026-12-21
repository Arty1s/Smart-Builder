import { GitBranch, Layers, ListChecks, PackageCheck, ScanSearch, ShieldCheck, Users, Zap } from "lucide-react";

/**
 * The six-step pipeline with "live" wires: every wire carries a flowing
 * gradient and a few energy pulses, and the nodes light up in order while
 * the section is on screen. Desktop draws it on one 1200x380 stage; below
 * 1024px it becomes a vertical track.
 */

const STEPS = [
  { n: "01", icon: ScanSearch, title: "Analyze", body: "Reads intent, domain and complexity, and what tools the task needs.", cx: 75 },
  { n: "02", icon: ListChecks, title: "Plan", body: "Breaks the work into steps and works out what depends on what.", cx: 263 },
  { n: "03", icon: GitBranch, title: "Route", body: "Scores models on quality, cost, speed and fit, and picks the best.", cx: 451 },
  { n: "05", icon: ShieldCheck, title: "Validate", body: "Checks accuracy and consistency, runs tests where there are any.", cx: 937 },
  { n: "06", icon: PackageCheck, title: "Deliver", body: "Hands back the result with a receipt of what was used and why.", cx: 1125 },
];

export const MODES = [
  { icon: Zap, title: "Single model", body: "One model, direct execution.", tag: "Fast and cost-efficient" },
  { icon: Users, title: "Same-model agents", body: "Specialised agents, one model.", tag: "Better structure and quality" },
  { icon: Layers, title: "Multi-model agents", body: "Several models, best fit.", tag: "Highest quality and best fit" },
];

const NODE_Y = 262;
const LANES = [190, 262, 334];
const W = 1200;
const H = 390;

const WIRES = [
  `M107 ${NODE_Y} H231`,
  `M295 ${NODE_Y} H419`,
  ...LANES.map((y) => `M483 ${NODE_Y} C532 ${NODE_Y} 536 ${y} 584 ${y}`),
  ...LANES.map((y) => `M804 ${y} C852 ${y} 856 ${NODE_Y} 905 ${NODE_Y}`),
  `M969 ${NODE_Y} H1093`,
];

const pct = (v: number, of: number) => `${(v / of) * 100}%`;

export default function Pipeline() {
  return (
    <div className="lx-pipe" data-live>
      {/* Desktop stage */}
      <div className="lx-stage" aria-hidden="false">
        <svg className="lx-wires" viewBox={`0 0 ${W} ${H}`} aria-hidden="true">
          <defs>
            <linearGradient id="lxFlow" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0" stopColor="#2f6bff" stopOpacity="0" />
              <stop offset="0.5" stopColor="#7cc4ff" />
              <stop offset="1" stopColor="#2f6bff" stopOpacity="0" />
            </linearGradient>
            <radialGradient id="lxPulse">
              <stop offset="0" stopColor="#ffffff" />
              <stop offset="0.35" stopColor="#9fd2ff" />
              <stop offset="1" stopColor="#2f6bff" stopOpacity="0" />
            </radialGradient>
          </defs>
          {WIRES.map((d, i) => (
            <g key={i}>
              <path d={d} className="lx-wire-base" />
              <path d={d} className="lx-wire-glow" />
              <path d={d} className="lx-wire-flow" style={{ animationDelay: `${-i * 0.37}s` }} />
              {[0, 1].map((k) => (
                <circle key={k} r="7" className="lx-pulse">
                  <animateMotion dur={`${2.4 + (i % 3) * 0.35}s`} begin={`${-(k * 1.2 + i * 0.29)}s`} repeatCount="indefinite" path={d} />
                </circle>
              ))}
            </g>
          ))}
        </svg>

        {STEPS.map(({ n, icon: Icon, title, body, cx }, i) => (
          <div
            key={title}
            className={`lx-step ${title === "Deliver" ? "is-final" : ""}`}
            style={{ left: pct(cx - 75, W), width: pct(150, W), ["--i" as string]: i < 3 ? i : i + 1 }}
          >
            <div className="lx-step-card">
              <span className="lx-num">{n}</span>
              <div className="lx-step-title">{title}</div>
              <p>{body}</p>
            </div>
            <div className="lx-node" style={{ top: pct(NODE_Y - 32, H) }}>
              <Icon size={24} strokeWidth={1.75} />
            </div>
          </div>
        ))}

        <div className="lx-exec" style={{ left: pct(564, W), width: pct(260, W), ["--i" as string]: 3 }}>
          <div className="lx-exec-head">
            <span className="lx-num">04</span>
            <div className="lx-step-title">Execute</div>
            <p>Runs one model, an agent team, or several models in parallel.</p>
          </div>
          {MODES.map(({ icon: Icon, title, body }, k) => (
            <div key={title} className="lx-lane" style={{ top: pct(LANES[k] - 29, H), height: pct(58, H) }}>
              <Icon size={17} strokeWidth={1.8} />
              <div>
                <div className="lx-lane-title">{title}</div>
                <div className="lx-lane-body">{body}</div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Mobile / tablet track */}
      <ol className="lx-track">
        {[...STEPS.slice(0, 3), null, ...STEPS.slice(3)].map((s, i) =>
          s ? (
            <li key={s.title} className={`lx-track-item ${s.title === "Deliver" ? "is-final" : ""}`} style={{ ["--i" as string]: i }}>
              <div className="lx-node lx-node-sm">
                <s.icon size={20} strokeWidth={1.75} />
              </div>
              <div>
                <span className="lx-num">{s.n}</span>
                <div className="lx-step-title">{s.title}</div>
                <p>{s.body}</p>
              </div>
            </li>
          ) : (
            <li key="exec" className="lx-track-item" style={{ ["--i" as string]: i }}>
              <div className="lx-node lx-node-sm lx-node-brand">
                <Zap size={20} strokeWidth={1.75} />
              </div>
              <div className="min-w-0 flex-1">
                <span className="lx-num">04</span>
                <div className="lx-step-title">Execute</div>
                <p>Runs one model, an agent team, or several models in parallel.</p>
                <div className="mt-3 grid gap-2">
                  {MODES.map(({ icon: Icon, title, body }) => (
                    <div key={title} className="lx-lane lx-lane-static">
                      <Icon size={17} strokeWidth={1.8} />
                      <div>
                        <div className="lx-lane-title">{title}</div>
                        <div className="lx-lane-body">{body}</div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </li>
          ),
        )}
      </ol>
    </div>
  );
}
