"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import type { BillingPlan } from "@/lib/types";
import SiteNav from "@/components/site/SiteNav";
import SiteFooter from "@/components/site/SiteFooter";

const FALLBACK_TIERS = [
  {
    name: "Basic",
    plan: "basic",
    price_eur: 9.99,
    features: ["Single-model answers"],
    highlight: false,
  },
  {
    name: "Pro",
    plan: "pro",
    price_eur: 19.99,
    features: ["Single-model answers", "Collaborating agents (same model)"],
    highlight: true,
  },
  {
    name: "Ultra",
    plan: "ultra",
    price_eur: 39.99,
    features: [
      "Single-model answers",
      "Collaborating agents (same model)",
      "Multi-model team",
      "Automatic mode selection",
    ],
    highlight: false,
  },
];

type DisplayPlan = {
  name: string;
  plan: string;
  price_eur: number;
  features: string[];
  highlight: boolean;
};

function ProvisionalTag() {
  return (
    <div className="mt-2 inline-block rounded border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[10px] font-medium text-amber-500">
      Provisional — subject to change
    </div>
  );
}

export default function PricingPage() {
  const [plans, setPlans] = useState<DisplayPlan[]>(FALLBACK_TIERS);
  const [authenticated, setAuthenticated] = useState(false);
  const [testMode, setTestMode] = useState(false);
  const [usingLivePlans, setUsingLivePlans] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      // /billing/plans requires a session. Public visitors keep the honest
      // provisional fallback and are asked to sign in.
      try {
        await api.get("/auth/me");
        if (cancelled) return;
        setAuthenticated(true);
      } catch {
        if (!cancelled) setAuthenticated(false);
        return;
      }
      try {
        const res = await api.get<{ plans?: BillingPlan[] }>("/billing/plans");
        if (cancelled) return;
        const list = Array.isArray(res?.plans) ? res.plans : [];
        if (list.length === 0) return;
        setPlans(
          list.map((p, i) => ({
            name: p.name || p.tier || p.plan,
            plan: p.plan,
            price_eur: Number(p.price_eur ?? 0),
            features: Array.isArray(p.modes) && p.modes.length ? p.modes : ["See subscription for details"],
            highlight: i === 1,
          }))
        );
        setUsingLivePlans(true);
        try {
          const sub = await api.get<{ test_mode?: boolean }>("/billing/subscription");
          if (!cancelled && sub?.test_mode) setTestMode(true);
        } catch {
          // test mode remains unknown; do not claim it
        }
      } catch {
        if (!cancelled) setUsingLivePlans(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--text)]">
      <SiteNav />
      <main className="mx-auto max-w-6xl px-4 py-16">
        <h1 className="text-3xl font-semibold tracking-tight md:text-4xl">Pricing</h1>
        <p className="mt-3 max-w-3xl text-[var(--muted)]">
          All prices are provisional business assumptions and subject to change. Tiers gate which
          execution modes are available. No unlimited-usage claims are made.
        </p>
        <div className="mt-4 inline-block rounded border border-amber-500/40 bg-amber-500/10 px-3 py-1 text-xs font-medium text-amber-500">
          Provisional — subject to change
        </div>
        {testMode && (
          <div role="status" className="mt-3 rounded border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm text-amber-600 dark:text-amber-400">
            Test mode — no real charges.
          </div>
        )}

        <div className="mt-10 grid gap-4 md:grid-cols-3">
          {plans.map((t) => (
            <div
              key={t.plan}
              className={`rounded-lg border p-6 ${
                t.highlight
                  ? "border-[var(--accent)] bg-[var(--panel)]"
                  : "border-[var(--border)] bg-[var(--panel)]"
              }`}
            >
              <h2 className="text-xl font-semibold">{t.name}</h2>
              <div className="mt-2 text-3xl font-semibold">€{Number(t.price_eur).toFixed(2)}</div>
              <div className="text-xs text-[var(--muted)]">per month</div>
              <ProvisionalTag />
              <ul className="mt-5 space-y-2 text-sm text-[var(--muted)]">
                {t.features.map((f) => (
                  <li key={f} className="flex gap-2">
                    <span className="text-[var(--accent)]">•</span>
                    <span>{f}</span>
                  </li>
                ))}
              </ul>
              {/* A checkout path exists only as a test subscription in Settings/Billing. */}
              {usingLivePlans && authenticated && (
                <Link
                  href="/settings?section=Billing"
                  className="mt-6 block rounded-md bg-[var(--accent)] px-4 py-2 text-center text-sm font-medium text-white hover:bg-[var(--accent-hover)]"
                >
                  {testMode ? "Start test subscription" : "Manage subscription"}
                </Link>
              )}
              {!usingLivePlans && (
                <Link
                  href={authenticated ? "/settings?section=Billing" : "/login"}
                  className="mt-6 block rounded-md bg-[var(--accent)] px-4 py-2 text-center text-sm font-medium text-white hover:bg-[var(--accent-hover)]"
                >
                  {authenticated ? "Manage subscription" : "Sign in to subscribe"}
                </Link>
              )}
            </div>
          ))}
        </div>

        <div className="mt-12 rounded-lg border border-[var(--border)] bg-[var(--panel)] p-6">
          <h2 className="text-lg font-semibold">What every plan includes</h2>
          <ul className="mt-3 space-y-2 text-sm text-[var(--muted)]">
            <li>• Tenant-scoped projects, conversations, and artifacts.</li>
            <li>• Routing transparency for each execution.</li>
            <li>• Cost and usage reporting where data exists (no fabricated figures).</li>
            <li>• Hard caps and quotas enforced before enqueue.</li>
          </ul>
          <p className="mt-4 text-xs text-[var(--muted)]">
            Subscriptions are handled in test mode only; no live payment provider is connected.
          </p>
        </div>

        <div className="mt-8">
          <Link href="/faq" className="text-sm text-[var(--accent)] hover:underline">
            Read the FAQ
          </Link>
        </div>
      </main>
      <SiteFooter />
    </div>
  );
}
