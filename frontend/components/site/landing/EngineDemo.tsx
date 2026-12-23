"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Play } from "lucide-react";

/**
 * "Your favourite AI vs. the engine": an interactive, illustrative routing map.
 * Visitors pick a task, a mode and what they care about; eight archetype
 * models around the engine grow and shrink with their fit, the winners are
 * wired up, and the result is compared with the visitor's favourite. Scores
 * are illustrative and labelled as such on the page.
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

const TASKS: { id: Skill; label: string; prompt: string; roles: { role: string; skill: Skill }[] }[] = [
  {
    id: "code",
    label: "Build & code",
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
    prompt: "Find why churn rose in Q3 from this export",
    roles: [
      { role: "Analyst", skill: "analyze" },
      { role: "Researcher", skill: "research" },
      { role: "Reporter", skill: "write" },
    ],
  },
];

type Mode = "single" | "agents" | "multi";
const MODE_LIST: { id: Mode; label: string; }[] = [
  { id: "single", label: "Single model" },
  { id: "agents", label: "Same-model agents" },
  { id: "multi", label: "Multi-model agents" },
];

function fit(m: Model, skill: Skill, w: { q: number; c: number; s: number }) {
  const sum = w.q + w.c + w.s || 1;
  return (((m[skill] - 60) / 40) * w.q + (1 - (m.cost - 1) / 9) * w.c + ((m.speed - 1) / 9) * w.s) / sum;
}

const money = (v: number) => `$${v.toFixed(2)}`;

const STAGES = ["Analyzing", "Planning", "Routing", "Executing", "Validating", "Delivered"];

/** The map is drawn on a 600 x 600 stage. */
const C = 300;
const POS = MODELS.map((_, i) => {
  const a = (i / MODELS.length) * Math.PI * 2 - Math.PI / 2;
  return { x: C + Math.cos(a) * 218, y: C + Math.sin(a) * 218 };
});
const pct = (v: number) => `${(v / 600) * 100}%`;

export default function EngineDemo() {
  const [task, setTask] = useState<Skill>("code");
  const [w, setW] = useState({ q: 80, c: 35, s: 20 });
  const [mode, setMode] = useState<Mode>("multi");
  const [fav, setFav] = useState("G");
  const [hover, setHover] = useState<string | null>(null);
  const [stage, setStage] = useState(-1);
  const timers = useRef<number[]>([]);

  const stop = () => {
    timers.current.forEach((x) => window.clearTimeout(x));
    timers.current = [];
  };
  useEffect(() => stop, []);
  // A changed setting makes the last run out of date.
  useEffect(() => {
    stop();
    setStage(-1);
  }, [task, w, mode, fav]);

  const run = () => {
    stop();
    setStage(0);
    timers.current = STAGES.slice(1).map((_, i) => window.setTimeout(() => setStage(i + 1), (i + 1) * 520));
  };
  const running = stage >= 0 && stage < STAGES.length - 1;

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
    const favTime = (11 - favM.speed) * 2.2;
    return { ranked, picks, quality: Math.min(99, Math.round(quality)), cost, time, favM, favQuality, favCost, favTime };
  }, [task, w, mode, fav, t]);

  const rolesOf = (id: string) => result.picks.filter((p) => p.model.id === id).map((p) => p.role);

  const hovered = MODELS.find((m) => m.id === hover);

  return (
    <div className="lx-vs">
      <div className="lx-picks" role="group" aria-label="Task">
        <span>I need to</span>
        {TASKS.map(({ id, label }) => (
          <button key={id} type="button" aria-pressed={task === id} onClick={() => setTask(id)}>
            {label}
          </button>
        ))}
      </div>

      <div className="lx-vs-main">
        <div className="lx-vs-set">
          {(
            [
              ["q", "Quality"],
              ["c", "Low cost"],
              ["s", "Speed"],
            ] as const
          ).map(([k, label]) => (
            <label key={k} className="lx-range">
              <span>
                {label} <b>{w[k]}</b>
              </span>
              <input
                type="range"
                min={0}
                max={100}
                value={w[k]}
                onChange={(e) => setW({ ...w, [k]: Number(e.target.value) })}
                style={{ ["--v" as string]: `${w[k]}%` }}
              />
            </label>
          ))}
          <div className="lx-vs-modes" role="group" aria-label="Execution mode">
            {MODE_LIST.map(({ id, label }) => (
              <button key={id} type="button" aria-pressed={mode === id} onClick={() => setMode(id)}>
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="lx-map-col">
          <div className={`lx-map ${running ? "is-running" : ""}`} data-live>
            <svg viewBox="0 0 600 600" aria-hidden="true">
              <circle cx={C} cy={C} r="218" className="lx-map-orbit" />
              {MODELS.map((m, i) => {
                const on = rolesOf(m.id).length > 0;
                const line = `M${C} ${C} L${POS[i].x} ${POS[i].y}`;
                return (
                  <g key={m.id} className={on ? "is-on" : ""}>
                    <path d={line} />
                    {on && (
                      <circle r="5">
                        <animateMotion dur="1.6s" repeatCount="indefinite" path={line} />
                      </circle>
                    )}
                  </g>
                );
              })}
            </svg>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/brand/owl-badge.webp" alt="" />
            {MODELS.map((m, i) => {
              const roles = rolesOf(m.id);
              const isFav = fav === m.id;
              const score = Math.round(fit(m, task, w) * 100);
              const note = [...(roles.length > 2 ? ["The whole team"] : roles), isFav && (roles.length ? "your favourite" : "Your favourite")].filter(Boolean).join(", ");
              return (
                <button
                  key={m.id}
                  type="button"
                  className={`${roles.length ? "is-on" : ""} ${isFav ? "is-fav" : ""} ${POS[i].y < C - 1 ? "is-top" : ""}`}
                  style={{ left: pct(POS[i].x), top: pct(POS[i].y), ["--f" as string]: Math.max(0, Math.min(1, (score - 25) / 60)) }}
                  aria-pressed={isFav}
                  aria-label={`${m.name}, ${note || m.kind}, fit ${score}. Make it your favourite.`}
                  onClick={() => setFav(m.id)}
                  onMouseEnter={() => setHover(m.id)}
                  onMouseLeave={() => setHover(null)}
                  onFocus={() => setHover(m.id)}
                  onBlur={() => setHover(null)}
                >
                  <b>{m.id}</b>
                  <span>{score}</span>
                  {note && <em>{note}</em>}
                </button>
              );
            })}
          </div>
          <p className="lx-map-cap">
            {hovered ? (
              <>
                <b>{hovered.name}</b>, {hovered.kind.toLowerCase()}
              </>
            ) : (
              "Bigger means a better fit. Click a model to make it your favourite."
            )}
          </p>
        </div>

        <div className="lx-vs-out">
          <p className="lx-vs-prompt">&ldquo;{t.prompt}&rdquo;</p>
          <ul>
            {result.picks.map((p) => (
              <li key={p.role}>
                <span>{p.role}</span>
                <span>
                  {p.model.name}
                  <small>{p.model.kind}</small>
                </span>
              </li>
            ))}
          </ul>
          <table>
            <thead>
              <tr>
                <td />
                <th scope="col">{result.favM.name}</th>
                <th scope="col">Engine</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">Quality</th>
                <td>{result.favQuality}</td>
                <td>{result.quality}</td>
              </tr>
              <tr>
                <th scope="row">Cost</th>
                <td>{money(result.favCost)}</td>
                <td>{money(result.cost)}</td>
              </tr>
              <tr>
                <th scope="row">Time</th>
                <td>{Math.round(result.favTime)}s</td>
                <td>{Math.round(result.time)}s</td>
              </tr>
            </tbody>
          </table>
          <button type="button" onClick={run} className="lx-btn lx-btn-primary">
            <Play size={16} /> Run the engine
          </button>
          <div className="lx-vs-stage" aria-live="polite">
            <div aria-hidden="true">
              {STAGES.map((x, i) => (
                <i key={x} className={stage >= i ? "is-on" : ""} />
              ))}
            </div>
            {stage < 0 ? "Ready" : STAGES[stage]}
          </div>
        </div>
      </div>
      <p className="lx-fine">Illustrative scores for eight types of model. Real runs score live models on your task.</p>
    </div>
  );
}
