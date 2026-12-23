"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { ArrowRight, Check, Plus } from "lucide-react";

/**
 * "What do you pay for AI today?" Two bars drawn to the same scale: the
 * visitor's subscriptions, and the Skept plan that covers the same need. The
 * difference is the empty part of the shorter bar. Prices are editable;
 * defaults are typical list prices (about 20 a month).
 */
const SUBS = [
  { id: "chatgpt", name: "ChatGPT Plus", price: 20 },
  { id: "claude", name: "Claude Pro", price: 20 },
  { id: "gemini", name: "Google AI Pro", price: 19.99 },
  { id: "perplexity", name: "Perplexity Pro", price: 20 },
  { id: "other", name: "Other AI tools", price: 10 },
];

const PLANS = [
  { name: "Basic", price: 9.99, covers: "Single-model answers" },
  { name: "Pro", price: 19.99, covers: "Agent teams on one model" },
  { name: "Ultra", price: 39.99, covers: "Multi-model teams and automatic mode selection" },
];

const eur = (v: number) => `€${v.toFixed(2)}`;

export default function SavingsCalc() {
  const [on, setOn] = useState<Record<string, boolean>>({ chatgpt: true, claude: true, gemini: true });
  const [price, setPrice] = useState<Record<string, string>>(Object.fromEntries(SUBS.map((s) => [s.id, String(s.price)])));

  const r = useMemo(() => {
    const picked = SUBS.filter((s) => on[s.id]).map((s) => ({ ...s, cost: parseFloat(price[s.id]) || 0 }));
    const total = picked.reduce((sum, s) => sum + s.cost, 0);
    const count = picked.length;
    const plan = count >= 2 ? PLANS[2] : count === 1 ? PLANS[1] : PLANS[0];
    const monthly = total - plan.price;
    return { picked, total, count, plan, monthly, scale: Math.max(total, plan.price) };
  }, [on, price]);

  const even = r.count > 0 && Math.abs(r.monthly) < 1;

  return (
    <div className="lx-bill">
      <div className="lx-bill-pick" role="group" aria-label="What do you pay for today?">
        <span>I pay for</span>
        {SUBS.map((s) => (
          <button key={s.id} type="button" aria-pressed={!!on[s.id]} onClick={() => setOn({ ...on, [s.id]: !on[s.id] })}>
            {on[s.id] ? <Check size={15} strokeWidth={2.6} /> : <Plus size={15} />}
            {s.name}
          </button>
        ))}
      </div>

      <div className="lx-bars">
        <div className="lx-barcol">
          <div className="lx-bar-head">
            <span>Your bill</span>
            <b>{eur(r.total)}</b>
          </div>
          <div className="lx-bar-row">
            {r.picked.map((s) => (
              <label key={s.id} className="lx-seg" style={{ flexGrow: Math.max(s.cost, 0.01) }}>
                <span>{s.name}</span>
                <span className="lx-seg-price">
                  €
                  <input
                    aria-label={`${s.name} monthly price`}
                    inputMode="decimal"
                    value={price[s.id]}
                    onChange={(e) => setPrice({ ...price, [s.id]: e.target.value.replace(/[^\d.]/g, "") })}
                  />
                </span>
              </label>
            ))}
            {r.scale - r.total > 0.01 && <div className="lx-seg-gap" style={{ flexGrow: r.scale - r.total }} />}
          </div>
        </div>

        <div className="lx-barcol">
          <div className="lx-bar-head">
            <span>Skept {r.plan.name}</span>
            <b>{eur(r.plan.price)}</b>
          </div>
          <div className="lx-bar-row">
            <div className="lx-seg lx-seg-skept" style={{ flexGrow: r.plan.price }}>
              <span>Every model in one place</span>
              <small>{r.plan.covers}</small>
            </div>
            {r.scale - r.plan.price > 0.01 && <div className="lx-seg-gap" style={{ flexGrow: r.scale - r.plan.price }} />}
          </div>
        </div>
      </div>

      <div className="lx-bill-out">
        <p aria-live="polite">
          {r.count === 0 ? (
            <>
              Start from <b>{eur(PLANS[0].price)}</b> a month.
            </>
          ) : even ? (
            <>
              Same money, <b>every model</b>.
            </>
          ) : r.monthly > 0 ? (
            <>
              You keep <b>{eur(r.monthly * 12)}</b> a year.
            </>
          ) : (
            <>
              <b>{eur(-r.monthly)}</b> more a month, for every model.
            </>
          )}
        </p>
        <Link href="/pricing" className="lx-btn lx-btn-ghost">
          Compare plans <ArrowRight size={16} />
        </Link>
      </div>
      <p className="lx-eng-note">Defaults are typical list prices. Edit them to match your bill.</p>
    </div>
  );
}
