"use client";

import { useMemo, useState } from "react";

/**
 * "Your favourite AI vs. the engine": an interactive, illustrative ranking.
 * Visitors pick a task, a mode and what they care about; eight archetype
 * models re-rank live, and the engine's pick is scored next to the model they
 * would have used anyway. Scores are illustrative and labelled as such.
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

/** Row pitch of the ranking in px; keep in step with .lx-rank in landing.css. */
const ROW = 52;

export default function EngineDemo() {
  const [task, setTask] = useState<Skill>("code");
  const [w, setW] = useState({ q: 80, c: 35, s: 20 });
  const [mode, setMode] = useState<Mode>("multi");
  const [fav, setFav] = useState("G");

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

        <div>
          <p className="lx-vs-prompt">&ldquo;{t.prompt}&rdquo;</p>
          <ul className="lx-rank" style={{ height: MODELS.length * ROW }}>
            {MODELS.map((m) => {
              const roles = rolesOf(m.id);
              const isFav = fav === m.id;
              const score = Math.round(fit(m, task, w) * 100);
              const note = [isFav && "Your favourite", ...roles].filter(Boolean).join(", ") || m.kind;
              return (
                <li key={m.id} style={{ transform: `translateY(${result.ranked.indexOf(m) * ROW}px)` }}>
                  <button
                    type="button"
                    className={`${roles.length ? "is-on" : ""} ${isFav ? "is-fav" : ""}`}
                    aria-pressed={isFav}
                    aria-label={`${m.name}, ${note}, fit ${score}. Make it your favourite.`}
                    onClick={() => setFav(m.id)}
                  >
                    <span className="lx-rank-name">
                      {m.name}
                      <small>{note}</small>
                    </span>
                    <span className="lx-rank-bar">
                      <i style={{ width: `${Math.max(score, 1)}%` }} />
                    </span>
                    <b>{score}</b>
                  </button>
                </li>
              );
            })}
          </ul>
          <p className="lx-fine">
            Click a model to make it your favourite. A team can use a lower-ranked model for the one part it does best.
          </p>
        </div>
      </div>

      <div className="lx-score" aria-live="polite">
        <Side
          name={`${result.favM.name}, on its own`}
          quality={result.favQuality}
          cost={result.favCost}
          time={result.favTime}
        />
        <Side skept name="The engine" quality={result.quality} cost={result.cost} time={result.time} />
      </div>
      <p className="lx-fine">Illustrative scores for eight types of model. Real runs score live models on your task.</p>
    </div>
  );
}

function Side({ name, quality, cost, time, skept }: { name: string; quality: number; cost: number; time: number; skept?: boolean }) {
  return (
    <div className={skept ? "is-skept" : ""}>
      <h3>{name}</h3>
      <dl>
        <div>
          <dt>Quality</dt>
          <dd>{quality}</dd>
        </div>
        <div>
          <dt>Cost</dt>
          <dd>{money(cost)}</dd>
        </div>
        <div>
          <dt>Time</dt>
          <dd>{Math.round(time)}s</dd>
        </div>
      </dl>
    </div>
  );
}
