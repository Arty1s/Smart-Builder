"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Check, Minus } from "lucide-react";
import { listBillingPlans } from "@/lib/api";
import { PLANS } from "@/lib/plans";
import SitePage, { SiteHero } from "@/components/site/SitePage";

const EVERY_PLAN = [
  { t: "Smart routing", b: "Skept compares the connected models for quality, cost and speed on each task. You can also pick one yourself." },
  { t: "A receipt for every run", b: "See which model ran, why it was picked, how long it took and what it cost." },
  { t: "Projects", b: "Keep conversations, files and outputs together, with version history on files." },
  { t: "API keys", b: "Start runs from your own code and follow them live." },
  { t: "Integrations", b: "Run tasks from a Telegram bot, and connect your own API or MCP server." },
];

const COMPARE: { row: string; plans: [boolean, boolean, boolean] }[] = [
  { row: "Single model", plans: [true, true, true] },
  { row: "Same-model agents", plans: [false, true, true] },
  { row: "Multi-model agents", plans: [false, false, true] },
  { row: "Automatic mode", plans: [false, false, true] },
  { row: "Routing by quality, cost or speed", plans: [true, true, true] },
  { row: "Pick a model yourself", plans: [true, true, true] },
  { row: "Receipts and usage reports", plans: [true, true, true] },
  { row: "Projects and file history", plans: [true, true, true] },
  { row: "API, Telegram, custom API and MCP", plans: [true, true, true] },
];

const PICK = [
  { t: "Mostly quick tasks", b: "Emails, summaries, small fixes and questions need one good model. Basic covers them." },
  { t: "Work with several steps", b: "Same-model agents plan, do and review a job in turn. That suits code changes and longer documents. Choose Pro." },
  { t: "Work where a second opinion matters", b: "Multi-model agents have one model check another's work, and each part goes to the model that suits it. Choose Ultra." },
];

const BILLING = [
  { t: "What happens when I choose a plan now?", b: "Your account gets that plan's features straight away. You don't enter a card and nothing is charged." },
  { t: "What happens when billing starts?", b: "We'll tell you first. A test plan won't turn into a paid one unless you agree to pay for it." },
  { t: "Can I change or cancel?", b: "Yes, in Settings under Billing. If you cancel, you keep the plan until the end of the period shown there." },
  { t: "Is usage unlimited?", b: "No. Running models costs money, so limits apply on every plan. The exact allowances aren't decided yet." },
];

const LOOK: Record<string, string> = { basic: "is-plain", pro: "sx-paper", ultra: "sx-blue" };

export default function PricingPage() {
  const [signedIn, setSignedIn] = useState(false);
  const [live, setLive] = useState<Record<string, number>>({});

  // The plans endpoint needs a session, so an answer also means "signed in".
  // It carries the server's prices, which can differ from the defaults here.
  useEffect(() => {
    let on = true;
    listBillingPlans()
      .then((res) => {
        if (!on) return;
        setSignedIn(true);
        const prices: Record<string, number> = {};
        for (const p of res?.plans ?? []) {
          const price = Number(p.price_eur);
          if (p.plan && Number.isFinite(price)) prices[p.plan.toLowerCase()] = price;
        }
        setLive(prices);
      })
      .catch(() => {});
    return () => {
      on = false;
    };
  }, []);

  return (
    <SitePage>
      <SiteHero title="Three plans. No charges yet.">
        Skept is in early access and billing is in test mode, so you can use any plan without paying. These are the
        prices we expect to charge. They may change before billing starts.
      </SiteHero>

      <div className="sx-plans">
        {PLANS.map((p) => (
          <section key={p.plan} className={`sx-plan ${LOOK[p.plan]}`} aria-label={p.name}>
            <h2>{p.name}</h2>
            <div className="sx-plan-price">
              €{(live[p.plan] ?? p.price).toFixed(2)}
              <small>a month</small>
            </div>
            <p>{p.who}</p>
            <ul>
              {p.modes.map((m) => (
                <li key={m}>
                  <Check size={16} aria-hidden="true" /> {m}
                </li>
              ))}
            </ul>
            <Link href={signedIn ? "/settings?section=Billing" : "/login?mode=register"} className="sx-cta">
              {signedIn ? "Choose in Settings" : "Start for free"}
            </Link>
          </section>
        ))}
      </div>
      <p className="sx-note">
        Agent and automatic modes run through the <Link href="/guide#use-the-api" className="sx-link">API</Link> today. The
        chat uses one model per request on every plan.
      </p>

      <div className="sx-split">
        <h2 className="sx-h3">On every plan</h2>
        <dl className="sx-rows">
          {EVERY_PLAN.map((x) => (
            <div key={x.t}>
              <dt>{x.t}</dt>
              <dd>{x.b}</dd>
            </div>
          ))}
        </dl>
      </div>

      <section className="sx-sec">
        <h2 className="sx-h3">Compare plans</h2>
        <div className="sx-scroll mt-6">
          <table className="sx-compare">
            <thead>
              <tr>
                <th scope="col"><span className="sr-only">Feature</span></th>
                {PLANS.map((p) => (
                  <th key={p.plan} scope="col">{p.name}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {COMPARE.map((c) => (
                <tr key={c.row}>
                  <th scope="row">{c.row}</th>
                  {c.plans.map((v, i) => (
                    <td key={PLANS[i].plan}>
                      {v ? <Check size={18} aria-label="Included" /> : <Minus size={18} aria-label="Not included" className="is-off" />}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <div className="sx-split">
        <h2 className="sx-h3">Which one do I need?</h2>
        <dl className="sx-rows">
          {PICK.map((x) => (
            <div key={x.t}>
              <dt>{x.t}</dt>
              <dd>{x.b}</dd>
            </div>
          ))}
        </dl>
      </div>

      <div className="sx-split">
        <h2 className="sx-h3">Billing questions</h2>
        <dl className="sx-rows">
          {BILLING.map((x) => (
            <div key={x.t}>
              <dt>{x.t}</dt>
              <dd>{x.b}</dd>
            </div>
          ))}
        </dl>
      </div>
    </SitePage>
  );
}
