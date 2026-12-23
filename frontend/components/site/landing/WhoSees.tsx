"use client";

import { useState } from "react";

/**
 * Trust section: one sample prompt, redacted for whoever is looking at it.
 * Keep the claims in step with /privacy.
 */
type Viewer = "you" | "model" | "customer" | "training" | "ads";

const VIEWERS: { id: Viewer; name: string; says: string }[] = [
  { id: "you", name: "You", says: "Everything you wrote. Provider keys are encrypted at rest and never shown back, not even to you." },
  { id: "model", name: "The model on step two", says: "Only the step it was picked to run. Your receipt names every model that handled your data." },
  { id: "customer", name: "Another customer", says: "Nothing. Every query is scoped to your organisation, so nobody else can reach your projects or history." },
  { id: "training", name: "Our training data", says: "Nothing. Skept doesn't train AI models on your prompts or files. Your ratings only tune which model gets picked." },
  { id: "ads", name: "An advertiser", says: "Nothing. No ads and no data sales. We make money from plans." },
];

const LINES: { text: string; seen: Viewer[] }[] = [
  { text: "We're raising prices for 1,240 customers in March.", seen: ["you"] },
  { text: "Find who is likely to leave, using the attached export.", seen: ["you", "model"] },
  { text: "Then draft the email. Don't sound sorry.", seen: ["you"] },
  { text: "Provider key: nice try, not even in the source", seen: [] },
];

export default function WhoSees() {
  const [who, setWho] = useState<Viewer>("model");
  const v = VIEWERS.find((x) => x.id === who)!;

  return (
    <div className="lx-sees">
      <div className="lx-sees-pick" role="group" aria-label="Who is looking?">
        <span>Seen by</span>
        {VIEWERS.map((x) => (
          <button key={x.id} type="button" aria-pressed={x.id === who} onClick={() => setWho(x.id)}>
            {x.name}
          </button>
        ))}
      </div>
      <div>
        <div className="lx-sees-doc">
          {LINES.map((l, i) => {
            const seen = l.seen.includes(who);
            return (
              <p key={l.text}>
                <span className={`lx-redact ${seen ? "" : "is-on"}`} style={{ transitionDelay: `${i * 60}ms` }} aria-hidden={!seen}>
                  {l.text}
                </span>
                {!seen && <span className="sr-only">Redacted</span>}
              </p>
            );
          })}
        </div>
        <p className="lx-sees-says" aria-live="polite">
          {v.says}
        </p>
      </div>
    </div>
  );
}
