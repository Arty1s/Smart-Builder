import Link from "next/link";
import SiteNav from "@/components/site/SiteNav";
import SiteFooter from "@/components/site/SiteFooter";

const tiers = [
  {
    name: "Basic",
    price: "€9.99",
    tag: "Provisional — subject to change",
    features: ["Single-model execution (SINGLE)"],
  },
  {
    name: "Pro",
    price: "€19.99",
    tag: "Provisional — subject to change",
    features: ["Single-model execution (SINGLE)", "Same-model multi-agent (SAME_MODEL_MULTI)"],
    highlight: true,
  },
  {
    name: "Ultra",
    price: "€39.99",
    tag: "Provisional — subject to change",
    features: [
      "Single-model execution (SINGLE)",
      "Same-model multi-agent (SAME_MODEL_MULTI)",
      "Multi-model multi-agent (MULTI_MODEL_MULTI)",
      "AUTO mode (Skept selects the mode)",
    ],
  },
];

export default function PricingPage() {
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

        <div className="mt-10 grid gap-4 md:grid-cols-3">
          {tiers.map((t) => (
            <div
              key={t.name}
              className={`rounded-lg border p-6 ${
                t.highlight
                  ? "border-[var(--accent)] bg-[var(--panel)]"
                  : "border-[var(--border)] bg-[var(--panel)]"
              }`}
            >
              <h2 className="text-xl font-semibold">{t.name}</h2>
              <div className="mt-2 text-3xl font-semibold">{t.price}</div>
              <div className="text-xs text-[var(--muted)]">per month</div>
              <div className="mt-2 inline-block rounded border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[10px] font-medium text-amber-500">
                {t.tag}
              </div>
              <ul className="mt-5 space-y-2 text-sm text-[var(--muted)]">
                {t.features.map((f) => (
                  <li key={f} className="flex gap-2">
                    <span className="text-[var(--accent)]">•</span>
                    <span>{f}</span>
                  </li>
                ))}
              </ul>
              <Link
                href="/login"
                className="mt-6 block rounded-md bg-[var(--accent)] px-4 py-2 text-center text-sm font-medium text-white hover:bg-[var(--accent-hover)]"
              >
                Get started
              </Link>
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
            Billing runs in test mode by default; real billing provider integration is not wired.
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