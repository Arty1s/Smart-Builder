"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { ArrowRight, Check } from "lucide-react";

/**
 * "What do you pay for AI today?" Visitors tick the subscriptions they have
 * and can edit each amount; we compare the total with the Skept plan that
 * covers the same need. Defaults are typical list prices (about 20 a month).
 */
const SUBS = [
  { id: "chatgpt", name: "ChatGPT Plus", price: 20 },
  { id: "claude", name: "Claude Pro", price: 20 },
  { id: "gemini", name: "Google AI Pro", price: 19.99 },
  { id: "perplexity", name: "Perplexity Pro", price: 20 },
];

const PLANS = [
  { name: "Basic", price: 9.99, covers: "single-model answers" },
  { name: "Pro", price: 19.99, covers: "agent teams on one model" },
  { name: "Ultra", price: 39.99, covers: "multi-model teams and automatic mode selection" },
];

const eur = (v: number) => `€${v.toFixed(2)}`;

export default function SavingsCalc() {
  const [on, setOn] = useState<Record<string, boolean>>({ chatgpt: true, claude: true, gemini: true, perplexity: false });
  const [price, setPrice] = useState<Record<string, string>>(Object.fromEntries(SUBS.map((s) => [s.id, String(s.price)])));
  const [other, setOther] = useState("0");

  const r = useMemo(() => {
    const picked = SUBS.filter((s) => on[s.id]);
    const total =
      picked.reduce((sum, s) => sum + (parseFloat(price[s.id]) || 0), 0) + Math.max(0, parseFloat(other) || 0);
    const count = picked.length + ((parseFloat(other) || 0) > 0 ? 1 : 0);
    const plan = count >= 2 ? PLANS[2] : count === 1 ? PLANS[1] : PLANS[0];
    const monthly = total - plan.price;
    return { total, count, plan, monthly, yearly: monthly * 12 };
  }, [on, price, other]);

  return (
    <div className="lx-calc">
      <div className="lx-calc-in">
        <div className="lx-eng-label">What do you pay for AI each month?</div>
        <ul className="lx-calc-subs">
          {SUBS.map((s) => (
            <li key={s.id} className={on[s.id] ? "is-on" : ""}>
              <label className="lx-calc-check">
                <input type="checkbox" checked={!!on[s.id]} onChange={(e) => setOn({ ...on, [s.id]: e.target.checked })} />
                <span className="lx-calc-box">{on[s.id] && <Check size={13} strokeWidth={3} />}</span>
                {s.name}
              </label>
              <span className="lx-calc-price">
                €
                <input
                  aria-label={`${s.name} monthly price`}
                  inputMode="decimal"
                  value={price[s.id]}
                  onChange={(e) => setPrice({ ...price, [s.id]: e.target.value.replace(/[^\d.]/g, "") })}
                  disabled={!on[s.id]}
                />
              </span>
            </li>
          ))}
          <li className={(parseFloat(other) || 0) > 0 ? "is-on" : ""}>
            <span className="lx-calc-check">Other AI tools</span>
            <span className="lx-calc-price">
              €
              <input
                aria-label="Other AI tools monthly cost"
                inputMode="decimal"
                value={other}
                onChange={(e) => setOther(e.target.value.replace(/[^\d.]/g, ""))}
              />
            </span>
          </li>
        </ul>
        <p className="lx-eng-note">Defaults are typical list prices. Edit them to match your bill.</p>
      </div>

      <div className="lx-calc-out">
        <div className="lx-calc-row">
          <span>You pay today</span>
          <b className="font-mono">{eur(r.total)}</b>
        </div>
        <div className="lx-calc-row">
          <span>
            Skept {r.plan.name}
            <small>{r.plan.covers}</small>
          </span>
          <b className="font-mono">{eur(r.plan.price)}</b>
        </div>
        <div className={`lx-calc-total ${r.monthly > 0 ? "is-save" : ""}`}>
          {Math.abs(r.monthly) < 1 && r.count > 0 ? (
            <>
              <span>For the same price</span>
              <b className="font-mono">{r.plan.name}</b>
              <em>gives you every model instead of {r.count}</em>
            </>
          ) : r.monthly > 0 ? (
            <>
              <span>You&apos;d save</span>
              <b className="font-mono">{eur(r.yearly)}</b>
              <em>a year, and get every model in one place</em>
            </>
          ) : r.count === 0 ? (
            <>
              <span>Start from</span>
              <b className="font-mono">{eur(PLANS[0].price)}</b>
              <em>a month for the right model on every task</em>
            </>
          ) : (
            <>
              <span>For {eur(-r.monthly)} more a month</span>
              <b className="font-mono">{r.plan.name}</b>
              <em>gives you every model, not just one</em>
            </>
          )}
        </div>
        <Link href="/pricing" className="lx-btn lx-btn-ghost lx-calc-cta">
          Compare plans <ArrowRight size={16} />
        </Link>
      </div>
    </div>
  );
}
