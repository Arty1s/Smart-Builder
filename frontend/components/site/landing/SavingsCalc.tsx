"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { ArrowRight, Check } from "lucide-react";

/**
 * "What do you pay for AI today?" A plain bill: tick what you pay for, edit
 * any price, and read the difference against the Skept plan that covers the
 * same need. Defaults are typical list prices (about 20 a month).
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
    return { total, count, plan, monthly };
  }, [on, price]);

  const even = r.count > 0 && Math.abs(r.monthly) < 1;

  return (
    <div className="lx-bill">
      <div className="lx-bill-say">
        <h2 className="lx-h2">Stop paying for AIs you only half use.</h2>
        <p className="lx-bill-out" aria-live="polite">
          {r.count === 0 ? (
            <>
              <b>{eur(PLANS[0].price)}</b> a month to start.
            </>
          ) : even ? (
            <>
              <b>Same money.</b> Every model.
            </>
          ) : r.monthly > 0 ? (
            <>
              <b>{eur(r.monthly * 12)}</b> back every year.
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

      <div>
        <ul className="lx-bill-list">
          {SUBS.map((s) => (
            <li key={s.id} className={on[s.id] ? "is-on" : ""}>
              <label>
                <input type="checkbox" checked={!!on[s.id]} onChange={(e) => setOn({ ...on, [s.id]: e.target.checked })} />
                <span className="lx-box">{on[s.id] && <Check size={14} strokeWidth={3} />}</span>
                {s.name}
              </label>
              <span className="lx-bill-price">
                €
                <input
                  aria-label={`${s.name} monthly price`}
                  inputMode="decimal"
                  value={price[s.id]}
                  disabled={!on[s.id]}
                  style={{ width: `${Math.max(price[s.id].replace(".", "").length + (price[s.id].includes(".") ? 0.4 : 0), 1) + 0.1}ch` }}
                  onChange={(e) => setPrice({ ...price, [s.id]: e.target.value.replace(/[^\d.]/g, "") })}
                />
              </span>
            </li>
          ))}
        </ul>
        <dl className="lx-bill-sum">
          <div>
            <dt>You pay today</dt>
            <dd>{eur(r.total)}</dd>
          </div>
          <div className="is-skept">
            <dt>
              Skept {r.plan.name}
              <small>{r.plan.covers}</small>
            </dt>
            <dd>{eur(r.plan.price)}</dd>
          </div>
        </dl>
        <p className="lx-fine">Per month. Defaults are typical list prices, so edit them to match your bill.</p>
      </div>
    </div>
  );
}
