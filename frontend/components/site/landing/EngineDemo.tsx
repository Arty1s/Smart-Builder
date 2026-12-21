"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { BarChart3, Code2, Heart, Layers, PenLine, Play, Search, Users, Zap } from "lucide-react";

/**
 * "Try the engine": an interactive, illustrative routing playground.
 * Visitors pick a task, set what they care about (quality / cost / speed)
 * and an execution mode; the engine re-scores eight archetype models live,
 * wires up the winners and compares the result with "your favourite AI".
 * Scores are illustrative and labelled as such on the page.
 */

type Skill = "code" | "research" | "write" | "analyze";

type Model = {
  id: string;
  name: string;
  kind: string;
  code: number;
  research: number;
  write: number;
  analyze: number;
  /** relative cost, 1 (cheap) .. 10 (premium) */
  cost: number;
  /** relative speed, 1 (slow) .. 10 (fast) */
  speed: number;
};

const MODELS: Model[] = [
  { id: "A", name: "Model A", kind: "Reasoning heavyweight", code: 88, research: 92, write: 86, analyze: 94, cost: 9, speed: 4 },
  { id: "B", name: "Model B", kind: "Code specialist", code: 96, research: 70, write: 72, analyze: 80, cost: 5, speed: 7 },
  { id: "C", name: "Model C", kind: "Fast and cheap", code: 70, research: 66, write: 74, analyze: 68, cost: 1, speed: 10 },
  { id: "D", name: "Model D", kind: "Long-context reader", code: 78, research: 95, write: 82, analyze: 86, cost: 6, speed: 5 },
  { id: "E", name: "Model E", kind: "Creative writer", code: 64, research: 72, write: 95, analyze: 66, cost: 4, speed: 7 },
  { id: "F", name: "Model F", kind: "Data analyst", code: 82, research: 80, write: 70, analyze: 96, cost: 5, speed: 6 },
  { id: "G", name: "Model G", kind: "Popular all-rounder", code: 82, research: 82, write: 84, analyze: 82, cost: 7, speed: 7 },
  { id: "H", name: "Model H", kind: "Lightweight agent", code: 74, research: 70, write: 70, analyze: 72, cost: 2, speed: 9 },
];

const TASKS: { id: Skill; label: string; icon: typeof Code2; prompt: string; roles: { role: string; skill: Skill }[] }[] = [
  {
    id: "code",
    label: "Build & code",
    icon: Code2,
    prompt: "Refactor my checkout service and add tests",
    roles: [
      { role: "Planner", skill: "analyze" },
      { role: "Developer", skill: "code" },
      { role: "Reviewer", skill: "code" },
    ],
  },
  {
    id: "research",
    label: "Research",
    icon: Search,
    prompt: "Size the European EV charging market",
    roles: [
      { role: "Researcher", skill: "research" },
      { role: "Analyst", skill: "analyze" },
      { role: "Writer", skill: "write" },
    ],
  },
  {
    id: "write",
    label: "Write",
    icon: PenLine,
    prompt: "Draft a launch announcement for our app",
    roles: [
      { role: "Outliner", skill: "research" },
      { role: "Writer", skill: "write" },
      { role: "Editor", skill: "analyze" },
    ],
  },
  {
    id: "analyze",
    label: "Analyze",
    icon: BarChart3,
    prompt: "Find why churn rose in Q3 from this export",
    roles: [
      { role: "Analyst", skill: "analyze" },
      { role: "Researcher", skill: "research" },
      { role: "Reporter", skill: "write" },
    ],
  },
];

type Mode = "single" | "agents" | "multi";
const MODE_LIST: { id: Mode; label: string; icon: typeof Zap }[] = [
  { id: "single", label: "Single model", icon: Zap },
  { id: "agents", label: "Same-model agents", icon: Users },
  { id: "multi", label: "Multi-model agents", icon: Layers },
];

const STAGES = ["Analyzing", "Planning", "Routing", "Executing", "Validating", "Delivered"];

const CX = 230;
const CY = 230;
const R = 168;
const POS = MODELS.map((_, i) => {
  const a = (i / MODELS.length) * Math.PI * 2 - Math.PI / 2;
  return { x: CX + Math.cos(a) * R, y: CY + Math.sin(a) * R };
});

function fit(m: Model, skill: Skill, w: { q: number; c: number; s: number }) {
  const sum = w.q + w.c + w.s || 1;
  return (((m[skill] - 60) / 40) * w.q + (1 - (m.cost - 1) / 9) * w.c + ((m.speed - 1) / 9) * w.s) / sum;
}

const money = (v: number) => `$${v.toFixed(2)}`;

export default function EngineDemo() {
  const [task, setTask] = useState<Skill>("code");
  const [w, setW] = useState({ q: 80, c: 35, s: 20 });
  const [mode, setMode] = useState<Mode>("multi");
  const [fav, setFav] = useState("G");
  const [hover, setHover] = useState<string | null>(null);
  const [stage, setStage] = useState(-1);
  const [pulse, setPulse] = useState(0);
  const timers = useRef<number[]>([]);

  const t = TASKS.find((x) => x.id === task)!;

  const result = useMemo(() => {
    const ranked = [...MODELS].sort((a, b) => fit(b, task, w) - fit(a, task, w));
    let picks: { role: string; model: Model }[];
    if (mode === "single") {
      picks = [{ role: "Does it all", model: ranked[0] }];
    } else if (mode === "agents") {
      const best = [...MODELS].sort(
        (a, b) =>
          t.roles.reduce((s, r) => s + fit(b, r.skill, w), 0) - t.roles.reduce((s, r) => s + fit(a, r.skill, w), 0),
      )[0];
      picks = t.roles.map((r) => ({ role: r.role, model: best }));
    } else {
      const used = new Set<string>();
      picks = t.roles.map((r, i) => {
        const order = [...MODELS].sort((a, b) => fit(b, r.skill, w) - fit(a, r.skill, w));
        // A reviewer should be a different model from the one it reviews.
        const m = i === t.roles.length - 1 ? order.find((x) => !used.has(x.id)) || order[0] : order[0];
        used.add(m.id);
        return { role: r.role, model: m };
      });
    }
    const calls = mode === "single" ? 1 : t.roles.length;
    const quality =
      mode === "single"
        ? picks[0].model[task]
        : t.roles.reduce((s, r, i) => s + picks[i].model[r.skill], 0) / t.roles.length + (mode === "multi" ? 3 : 2);
    const cost = picks.reduce((s, p) => s + p.model.cost * (calls === 1 ? 0.09 : 0.045), 0);
    const time = Math.max(...picks.map((p) => 11 - p.model.speed)) * (mode === "single" ? 2.2 : 3);
    const favM = MODELS.find((m) => m.id === fav)!;
    const favQuality = favM[task];
    const favCost = favM.cost * 0.09;
    return { ranked, picks, quality: Math.min(99, Math.round(quality)), cost, time, favM, favQuality, favCost };
  }, [task, w, mode, fav, t]);

  const chosen = new Set(result.picks.map((p) => p.model.id));
  const roleOf = (id: string) =>
    result.picks
      .filter((p) => p.model.id === id)
      .map((p) => p.role)
      .join(" + ");

  // Any change re-fires the wires.
  useEffect(() => setPulse((p) => p + 1), [task, w, mode, fav]);

  useEffect(() => () => timers.current.forEach((x) => window.clearTimeout(x)), []);

  const run = () => {
    timers.current.forEach((x) => window.clearTimeout(x));
    timers.current = STAGES.map((_, i) => window.setTimeout(() => setStage(i), i * 420));
    setStage(0);
  };

  const qDelta = result.quality - result.favQuality;
  const cDelta = Math.round(((result.cost - result.favCost) / result.favCost) * 100);
  const hovered = MODELS.find((m) => m.id === hover);

  return (
    <div className="lx-engine">
      {/* Controls */}
      <div className="lx-eng-controls">
        <div className="lx-eng-label">1. Pick a task</div>
        <div className="lx-eng-tasks" role="radiogroup" aria-label="Task">
          {TASKS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              role="radio"
              aria-checked={task === id}
              onClick={() => {
                setTask(id);
                setStage(-1);
              }}
              className={`lx-eng-task ${task === id ? "is-on" : ""}`}
            >
              <Icon size={16} /> {label}
            </button>
          ))}
        </div>
        <div className="lx-eng-prompt">
          <span className="lx-eng-caret">›</span> {t.prompt}
        </div>

        <div className="lx-eng-label">2. What matters to you?</div>
        {(
          [
            ["q", "Quality"],
            ["c", "Low cost"],
            ["s", "Speed"],
          ] as const
        ).map(([k, label]) => (
          <label key={k} className="lx-eng-slider">
            <span className="lx-eng-slider-top">
              <span>{label}</span>
              <span className="font-mono">{w[k]}</span>
            </span>
            <input
              type="range"
              min={0}
              max={100}
              value={w[k]}
              onChange={(e) => {
                setW({ ...w, [k]: Number(e.target.value) });
                setStage(-1);
              }}
              style={{ ["--v" as string]: `${w[k]}%` }}
            />
          </label>
        ))}

        <div className="lx-eng-label">3. Execution mode</div>
        <div className="lx-eng-modes" role="radiogroup" aria-label="Execution mode">
          {MODE_LIST.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              role="radio"
              aria-checked={mode === id}
              onClick={() => {
                setMode(id);
                setStage(-1);
              }}
              className={`lx-eng-mode ${mode === id ? "is-on" : ""}`}
            >
              <Icon size={15} />
              <span>{label}</span>
            </button>
          ))}
        </div>

        <label className="lx-eng-fav">
          <span>
            <Heart size={14} /> Your favourite AI
          </span>
          <select value={fav} onChange={(e) => setFav(e.target.value)}>
            {MODELS.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name} · {m.kind}
              </option>
            ))}
          </select>
        </label>
      </div>

      {/* Constellation */}
      <div className="lx-eng-stage">
        <svg viewBox="0 0 460 460" className="lx-eng-svg" key={pulse} role="img" aria-label="Routing map: the engine connects to the models it picked">
          <defs>
            <radialGradient id="lxEngCore">
              <stop offset="0" stopColor="#4b80ff" stopOpacity="0.55" />
              <stop offset="1" stopColor="#2f6bff" stopOpacity="0" />
            </radialGradient>
          </defs>
          <circle cx={CX} cy={CY} r={R} className="lx-eng-orbit" />
          <circle cx={CX} cy={CY} r={R - 58} className="lx-eng-orbit lx-eng-orbit-2" />
          {MODELS.map((m, i) => {
            const on = chosen.has(m.id);
            const d = `M${CX} ${CY} L${POS[i].x} ${POS[i].y}`;
            return (
              <g key={m.id}>
                <path d={d} className={`lx-eng-wire ${on ? "is-on" : ""}`} />
                {on && (
                  <circle r="6" className="lx-eng-dot">
                    <animateMotion dur="1.4s" repeatCount="indefinite" path={d} begin={`${-i * 0.2}s`} />
                  </circle>
                )}
              </g>
            );
          })}
          <circle cx={CX} cy={CY} r="78" fill="url(#lxEngCore)" className="lx-eng-core-glow" />
        </svg>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/brand/owl-badge.webp" alt="" className="lx-eng-core" />
        {MODELS.map((m, i) => {
          const on = chosen.has(m.id);
          const score = Math.round(fit(m, task, w) * 100);
          return (
            <button
              key={m.id}
              type="button"
              className={`lx-eng-node ${on ? "is-on" : ""} ${fav === m.id ? "is-fav" : ""}`}
              style={{ left: `${(POS[i].x / 460) * 100}%`, top: `${(POS[i].y / 460) * 100}%` }}
              onMouseEnter={() => setHover(m.id)}
              onMouseLeave={() => setHover(null)}
              onFocus={() => setHover(m.id)}
              onBlur={() => setHover(null)}
              onClick={() => setFav(m.id)}
              aria-label={`${m.name}, ${m.kind}, fit ${score}. Click to make it your favourite.`}
            >
              <span className="lx-eng-node-id">{m.id}</span>
              <span className="lx-eng-node-score font-mono">{score}</span>
              {on && <span className="lx-eng-node-role">{roleOf(m.id)}</span>}
              {fav === m.id && <Heart size={11} className="lx-eng-node-heart" />}
            </button>
          );
        })}
        <div className="lx-eng-hover" aria-live="polite">
          {hovered ? (
            <>
              <b>{hovered.name}</b> · {hovered.kind}
              <span className="lx-eng-mini">
                {(["code", "research", "write", "analyze"] as Skill[]).map((s) => (
                  <span key={s} title={s}>
                    <i style={{ height: `${(hovered[s] - 50) * 2}%` }} />
                  </span>
                ))}
              </span>
            </>
          ) : (
            <span className="text-[var(--muted)]">Hover a model to inspect it. Click to make it your favourite.</span>
          )}
        </div>
      </div>

      {/* Result */}
      <div className="lx-eng-result">
        <div className="lx-eng-label">Engine decision</div>
        <ul className="lx-eng-picks">
          {result.picks.map((p, i) => (
            <li key={i}>
              <span className="lx-eng-pick-role">{p.role}</span>
              <span className="lx-eng-pick-model">
                {p.model.name}
                <small>{p.model.kind}</small>
              </span>
            </li>
          ))}
        </ul>

        <div className="lx-eng-stats">
          <div>
            <span>Quality</span>
            <b className="font-mono">{result.quality}</b>
            <em className={qDelta >= 0 ? "up" : "down"}>
              {qDelta >= 0 ? "+" : ""}
              {qDelta} vs favourite
            </em>
          </div>
          <div>
            <span>Cost / run</span>
            <b className="font-mono">{money(result.cost)}</b>
            <em className={cDelta <= 0 ? "up" : "down"}>
              {cDelta > 0 ? "+" : ""}
              {cDelta}% vs favourite
            </em>
          </div>
          <div>
            <span>Time</span>
            <b className="font-mono">{Math.round(result.time)}s</b>
            <em>estimated</em>
          </div>
        </div>

        <div className="lx-eng-vs">
          <div className="lx-eng-vs-row">
            <span>Skept engine</span>
            <span className="lx-eng-vs-bar">
              <i style={{ width: `${result.quality}%` }} />
            </span>
          </div>
          <div className="lx-eng-vs-row is-fav">
            <span>{result.favM.name} alone</span>
            <span className="lx-eng-vs-bar">
              <i style={{ width: `${result.favQuality}%` }} />
            </span>
          </div>
        </div>

        <button type="button" onClick={run} className="lx-btn lx-btn-primary lx-eng-run">
          <Play size={16} /> Run the engine
        </button>
        <ol className="lx-eng-stages" aria-live="polite">
          {STAGES.map((s, i) => (
            <li key={s} className={stage >= i ? (i === STAGES.length - 1 ? "is-done" : "is-on") : ""}>
              {s}
            </li>
          ))}
        </ol>
        <p className="lx-eng-note">Illustrative scores for eight model archetypes. Real runs score live models on your task.</p>
      </div>
    </div>
  );
}
