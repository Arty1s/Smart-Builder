"use client";

import { useState } from "react";

/**
 * An example receipt printed on till paper, with each part explained beside
 * it. The three samples are illustrative and say so on the paper itself.
 */
type Sample = {
  label: string;
  task: string;
  mode: string;
  items: { role: string; model: string; why: string; cost: number }[];
  single: number;
  checks: string[];
};

const SAMPLES: Sample[] = [
  {
    label: "A code refactor",
    task: "Refactor my checkout service and add tests",
    mode: "Multi-model agents",
    items: [
      { role: "Planner", model: "Model A", why: "best at structure", cost: 0.21 },
      { role: "Developer", model: "Model B", why: "code specialist", cost: 0.35 },
      { role: "Reviewer", model: "Model C", why: "didn't write it", cost: 0.12 },
    ],
    single: 2.4,
    checks: ["Tests run", "Second model reviewed"],
  },
  {
    label: "A market report",
    task: "Size the European EV charging market",
    mode: "Multi-model agents",
    items: [
      { role: "Researcher", model: "Model D", why: "reads long sources", cost: 0.44 },
      { role: "Analyst", model: "Model F", why: "strong on numbers", cost: 0.19 },
      { role: "Writer", model: "Model E", why: "clearest prose", cost: 0.08 },
    ],
    single: 1.65,
    checks: ["Totals recalculated", "Sources compared"],
  },
  {
    label: "A quick email",
    task: "Tell the team the launch moved to Thursday",
    mode: "Single model",
    items: [{ role: "Writer", model: "Model C", why: "small job, small model", cost: 0.01 }],
    single: 0.06,
    checks: ["Matches the request"],
  },
];

const usd = (v: number) => `$${v.toFixed(2)}`;

export default function Receipt() {
  const [n, setN] = useState(0);
  const [prints, setPrints] = useState(0);
  const s = SAMPLES[n];
  const total = s.items.reduce((a, x) => a + x.cost, 0);
  const lower = Math.round((1 - total / s.single) * 100);
  // Re-keying the paper replays the print; the first render stays still.
  const paper = (row: string) => `lx-paper lx-paper-${row} ${prints ? "is-printing" : ""}`;

  return (
    <div className="lx-till">
      <div className="lx-till-intro">
        <h2 className="lx-h2">
          Intelligence.
          <br />
          With receipts.
        </h2>
        <p className="lx-sub">Every run ends with one. Print an example:</p>
        <div className="lx-till-pick">
          {SAMPLES.map((x, i) => (
            <button
              key={x.label}
              type="button"
              aria-pressed={i === n}
              onClick={() => {
                setN(i);
                setPrints((p) => p + 1);
              }}
            >
              {x.label}
            </button>
          ))}
        </div>
      </div>

      <div key={`head-${prints}`} className={paper("head")}>
        <div className="lx-paper-brand">SKEPT</div>
        <div>Example receipt</div>
        <p>{s.task}</p>
        <div className="lx-paper-line">
          <span>Mode</span>
          <span>{s.mode}</span>
        </div>
      </div>

      <div key={`items-${prints}`} className={paper("items")}>
        {s.items.map((x) => (
          <div key={x.role} className="lx-paper-item">
            <div className="lx-paper-line">
              <b>
                {x.role}, {x.model}
              </b>
              <b>{usd(x.cost)}</b>
            </div>
            <div>{x.why}</div>
          </div>
        ))}
      </div>
      <p className="lx-note lx-note-items">
        <b>Who did what, and why them.</b> Each model is listed with its role and the reason it was picked.
      </p>

      <div key={`total-${prints}`} className={paper("total")}>
        <div className="lx-paper-line lx-paper-sum">
          <span>Total</span>
          <span>{usd(total)}</span>
        </div>
        <div className="lx-paper-line">
          <span>One premium model, est.</span>
          <span>{usd(s.single)}</span>
        </div>
        <div className="lx-paper-line">
          <span>Difference</span>
          <span>-{lower}%</span>
        </div>
      </div>
      <p className="lx-note lx-note-total">
        <b>What it cost.</b> The actual spend, next to an estimate for sending the whole job to one premium model.
      </p>

      <div key={`checks-${prints}`} className={paper("checks")}>
        {s.checks.map((c) => (
          <div key={c} className="lx-paper-line">
            <span>{c}</span>
            <span>OK</span>
          </div>
        ))}
        <div className="lx-paper-bye">Thank you for doubting.</div>
      </div>
      <p className="lx-note lx-note-checks">
        <b>How it was checked.</b> So you can decide whether to believe it.
      </p>
    </div>
  );
}
