"use client";

import { useState } from "react";

/**
 * "You have a favourite AI": a stamp card for asking the same assistant
 * everything. Every slot is a button; stamping one names the job and the kind
 * of model that would have suited it better (same archetypes as EngineDemo).
 */
const JOBS = [
  { job: "a 200-page contract", fit: "a long-context reader" },
  { job: "a two-line email", fit: "something fast and cheap" },
  { job: "a flaky test", fit: "a code specialist" },
  { job: "a churn export", fit: "a data analyst" },
  { job: "a product name", fit: "a creative writer" },
  { job: "a pricing decision", fit: "a reasoning heavyweight" },
  { job: "a market report", fit: "a long-context reader" },
  { job: "a database migration", fit: "a code specialist" },
  { job: "fifty meeting notes", fit: "something fast and cheap" },
  { job: "a launch speech", fit: "a creative writer" },
];

/** Uneven on purpose: nobody stamps straight. */
const TILT = [-14, 8, -5, 17, -9, 12, -18, 6, -11, 15];

function Stamp({ i }: { i: number }) {
  return (
    <svg viewBox="0 0 64 64" className="lx-stamp" style={{ rotate: `${TILT[i]}deg` }} aria-hidden="true">
      <circle cx="32" cy="32" r="28" fill="none" stroke="currentColor" strokeWidth="3.5" />
      <path d="M13 19 28 27M51 19 36 27" stroke="currentColor" strokeWidth="4.5" strokeLinecap="round" />
      <circle cx="21" cy="35" r="5" fill="currentColor" />
      <circle cx="43" cy="35" r="5" fill="currentColor" />
      <path d="M28 40h8L32 49z" fill="currentColor" />
    </svg>
  );
}

export default function LoyaltyCard() {
  const [stamped, setStamped] = useState<number[]>([0, 1, 2]);
  const [last, setLast] = useState(2);
  const full = stamped.length === JOBS.length;

  const toggle = (i: number) => {
    setStamped((s) => (s.includes(i) ? s.filter((x) => x !== i) : [...s, i]));
    setLast(i);
  };

  return (
    <div className="lx-loyal">
      <div className="lx-lcard">
        <div className="lx-lcard-top">
          <strong>Blind loyalty card</strong>
          <span>One stamp for every job you give the same AI</span>
        </div>
        <div className="lx-lcard-slots">
          {JOBS.map(({ job }, i) => {
            const on = stamped.includes(i);
            return (
              <button key={job} type="button" aria-pressed={on} aria-label={`Stamp for ${job}`} onClick={() => toggle(i)}>
                {on ? <Stamp i={i} /> : <span>{i + 1}</span>}
              </button>
            );
          })}
        </div>
        <div className="lx-lcard-foot">Collect ten and get a second subscription at full price.</div>
      </div>

      <div className="lx-loyal-say" aria-live="polite">
        {full ? (
          <>
            <p className="lx-loyal-line">Card full. Ten different jobs, one AI, picked out of habit.</p>
            <button type="button" className="lx-textbtn" onClick={() => setStamped([])}>
              Tear it up and start again
            </button>
          </>
        ) : (
          <>
            <p className="lx-loyal-line">
              You gave it {JOBS[last].job}. <b>The job wanted {JOBS[last].fit}.</b>
            </p>
            <p className="lx-loyal-hint">Stamp the card to see what each job needed. Skept makes that call for you, every time.</p>
          </>
        )}
      </div>
    </div>
  );
}
