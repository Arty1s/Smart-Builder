import SiteNav from "@/components/site/SiteNav";
import SiteFooter from "@/components/site/SiteFooter";

const tiers = [
  {
    name: "Basic",
    price: "€9.99",
    tag: "Provisional — subject to change",
    features: ["Single-model execution (SINGLE)"],
    cta: "Get started",
  },
  {
    name: "Pro",
    price: "€19.99",
    tag: "Provisional — subject to change",
    features: ["Single-model execution (SINGLE)", "Same-model multi-agent (SAME_MODEL_MULTI)"],
    cta: "Get started",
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
    cta: "Get started",
  },
];

export default function Home() {
  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--text)]">
      <SiteNav />
      <main>
        {/* Hero */}
        <section className="mx-auto max-w-6xl px-4 py-16 md:py-24">
          <div className="grid items-center gap-10 md:grid-cols-2">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wider text-[var(--accent)]">
                Skept
              </p>
              <h1 className="mt-3 text-3xl font-semibold leading-tight tracking-tight md:text-5xl">
                Stop defaulting to one model for every task.
              </h1>
              <p className="mt-4 text-base text-[var(--muted)] md:text-lg">
                We challenge your blind loyalty towards AIs. Skept breaks a task into steps and routes
                each step to the model that fits its cost and quality profile — then shows you why.
              </p>
              <div className="mt-6 flex flex-wrap gap-3">
                <a
                  href="/login"
                  className="rounded-md bg-[var(--accent)] px-5 py-2.5 text-sm font-medium text-white hover:bg-[var(--accent-hover)]"
                >
                  Get started
                </a>
                <a
                  href="#how"
                  className="rounded-md border border-[var(--border)] px-5 py-2.5 text-sm font-medium text-[var(--text)] hover:bg-[var(--panel)]"
                >
                  See how it works
                </a>
              </div>
            </div>
            <div className="flex justify-center">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src="/skept-owl.svg"
                alt="Skept owl mascot"
                className="h-40 w-40 md:h-56 md:w-56"
              />
            </div>
          </div>
        </section>

        {/* Why one model is inefficient */}
        <section className="border-t border-[var(--border)] bg-[var(--panel)]">
          <div className="mx-auto max-w-6xl px-4 py-16">
            <h2 className="text-2xl font-semibold tracking-tight md:text-3xl">
              Why one model is inefficient
            </h2>
            <p className="mt-3 max-w-3xl text-[var(--muted)]">
              A single model is rarely the right tool for every step of a task. Using one model for
              everything means overpaying for simple steps and underperforming on the hard ones.
            </p>
            <div className="mt-8 grid gap-4 md:grid-cols-3">
              {[
                {
                  title: "Cost mismatch",
                  body: "Expensive models get spent on steps that a cheaper model handles well.",
                },
                {
                  title: "Quality mismatch",
                  body: "The same model that is cheap and fast may not be the one you want for high-stakes steps.",
                },
                {
                  title: "No visibility",
                  body: "With one model, you cannot see which step drove cost or quality.",
                },
              ].map((c) => (
                <div
                  key={c.title}
                  className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-5"
                >
                  <h3 className="font-semibold">{c.title}</h3>
                  <p className="mt-2 text-sm text-[var(--muted)]">{c.body}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* How Skept decides */}
        <section id="how" className="border-t border-[var(--border)]">
          <div className="mx-auto max-w-6xl px-4 py-16">
            <h2 className="text-2xl font-semibold tracking-tight md:text-3xl">How Skept decides</h2>
            <p className="mt-3 max-w-3xl text-[var(--muted)]">
              Five stages. Each is inspectable. No hidden heuristics are presented as fact.
            </p>
            <ol className="mt-8 grid gap-4 md:grid-cols-5">
              {[
                { n: "1", title: "Analyze", body: "Understand scope, constraints, and risk of the task." },
                { n: "2", title: "Plan", body: "Break the task into steps and dependencies." },
                { n: "3", title: "Route", body: "Match each step to candidate models by capability and cost." },
                { n: "4", title: "Execute", body: "Run with budget and cost guards." },
                { n: "5", title: "Verify", body: "Check results and report what happened and why." },
              ].map((s) => (
                <li
                  key={s.n}
                  className="rounded-lg border border-[var(--border)] bg-[var(--panel)] p-4"
                >
                  <div className="text-xs font-semibold text-[var(--accent)]">{s.n}</div>
                  <h3 className="mt-1 font-semibold">{s.title}</h3>
                  <p className="mt-2 text-xs text-[var(--muted)]">{s.body}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        {/* Model specialization */}
        <section className="border-t border-[var(--border)] bg-[var(--panel)]">
          <div className="mx-auto max-w-6xl px-4 py-16">
            <h2 className="text-2xl font-semibold tracking-tight md:text-3xl">
              Model specialization
            </h2>
            <p className="mt-3 max-w-3xl text-[var(--muted)]">
              Models differ in capability. Skept matches a step to the capability it needs instead of
              assuming one model fits all. No benchmark scores are invented here.
            </p>
            <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {[
                { title: "Reasoning", body: "Deeper analysis for high-stakes steps." },
                { title: "Code", body: "Generation and review of software." },
                { title: "Long context", body: "Large inputs and documents." },
                { title: "Tool use", body: "Calling external tools and APIs." },
              ].map((c) => (
                <div
                  key={c.title}
                  className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-4"
                >
                  <h3 className="font-semibold">{c.title}</h3>
                  <p className="mt-2 text-sm text-[var(--muted)]">{c.body}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Cost / quality trade-offs */}
        <section className="border-t border-[var(--border)]">
          <div className="mx-auto max-w-6xl px-4 py-16">
            <h2 className="text-2xl font-semibold tracking-tight md:text-3xl">
              Cost and quality trade-offs
            </h2>
            <p className="mt-3 max-w-3xl text-[var(--muted)]">
              Cheaper is not always better, and expensive is not always necessary. Skept lets you set
              budget caps and quality thresholds, and reports the trade-off instead of hiding it. Equal
              tokens do not imply equal quality.
            </p>
            <p className="mt-4 text-sm text-[var(--muted)]">
              Illustrative example only — no savings or benchmark numbers are claimed on this page.{" "}
              <a
                href="/reports/monthly"
                className="text-[var(--accent)] hover:underline"
              >
                Read the methodology
              </a>
              .
            </p>
          </div>
        </section>

        {/* Collaboration */}
        <section className="border-t border-[var(--border)] bg-[var(--panel)]">
          <div className="mx-auto max-w-6xl px-4 py-16">
            <h2 className="text-2xl font-semibold tracking-tight md:text-3xl">Collaboration</h2>
            <p className="mt-3 max-w-3xl text-[var(--muted)]">
              Work in projects, keep conversations and artifacts together, and inspect routing
              decisions. Teams can review what ran, at what cost, and why.
            </p>
          </div>
        </section>

        {/* Demo */}
        <section className="border-t border-[var(--border)]">
          <div className="mx-auto max-w-6xl px-4 py-16">
            <h2 className="text-2xl font-semibold tracking-tight md:text-3xl">
              Product preview (illustrative)
            </h2>
            <p className="mt-3 max-w-3xl text-[var(--muted)]">
              Illustrative example — a static mock of the product UI, not a live screenshot.
            </p>
            <div className="mt-8 overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--panel)]">
              <div className="flex items-center gap-2 border-b border-[var(--border)] px-3 py-2">
                <span className="h-2.5 w-2.5 rounded-full bg-red-400" />
                <span className="h-2.5 w-2.5 rounded-full bg-yellow-400" />
                <span className="h-2.5 w-2.5 rounded-full bg-green-400" />
                <span className="ml-2 text-xs text-[var(--muted)]">skept.app / chat</span>
              </div>
              <div className="grid gap-0 md:grid-cols-[200px_1fr_220px]">
                <div className="hidden border-r border-[var(--border)] p-3 md:block">
                  <div className="text-xs font-semibold text-[var(--muted)]">Recent</div>
                  <div className="mt-2 space-y-1 text-xs text-[var(--muted)]">
                    <div className="rounded bg-[var(--bg)] px-2 py-1">Research task</div>
                    <div className="rounded px-2 py-1">Code review</div>
                    <div className="rounded px-2 py-1">Report draft</div>
                  </div>
                </div>
                <div className="p-4">
                  <div className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3 text-sm">
                    Summarize this document and extract action items.
                  </div>
                  <div className="mt-3 rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3 text-sm text-[var(--muted)]">
                    Routing: SINGLE → SAME_MODEL_MULTI (2 agents). Budget cap applied.
                  </div>
                </div>
                <div className="hidden border-l border-[var(--border)] p-3 md:block">
                  <div className="text-xs font-semibold text-[var(--muted)]">Routing</div>
                  <div className="mt-2 space-y-2 text-xs">
                    <div className="rounded bg-[var(--bg)] px-2 py-1">Step 1: SINGLE</div>
                    <div className="rounded bg-[var(--bg)] px-2 py-1">Step 2: MULTI</div>
                    <div className="rounded bg-[var(--bg)] px-2 py-1">Cost: measured</div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Pricing */}
        <section className="border-t border-[var(--border)] bg-[var(--panel)]">
          <div className="mx-auto max-w-6xl px-4 py-16">
            <h2 className="text-2xl font-semibold tracking-tight md:text-3xl">Pricing</h2>
            <p className="mt-3 max-w-3xl text-[var(--muted)]">
              All prices are provisional and subject to change. Tiers gate execution modes.
            </p>
            <div className="mt-8 grid gap-4 md:grid-cols-3">
              {tiers.map((t) => (
                <div
                  key={t.name}
                  className={`rounded-lg border p-5 ${
                    t.highlight
                      ? "border-[var(--accent)] bg-[var(--bg)]"
                      : "border-[var(--border)] bg-[var(--bg)]"
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <h3 className="font-semibold">{t.name}</h3>
                    {t.highlight && (
                      <span className="text-xs text-[var(--accent)]">Popular</span>
                    )}
                  </div>
                  <div className="mt-2 text-2xl font-semibold">{t.price}</div>
                  <div className="text-xs text-[var(--muted)]">per month</div>
                  <div className="mt-2 inline-block rounded border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[10px] font-medium text-amber-500">
                    {t.tag}
                  </div>
                  <ul className="mt-4 space-y-2 text-sm text-[var(--muted)]">
                    {t.features.map((f) => (
                      <li key={f} className="flex gap-2">
                        <span className="text-[var(--accent)]">•</span>
                        <span>{f}</span>
                      </li>
                    ))}
                  </ul>
                  <a
                    href="/login"
                    className="mt-5 block rounded-md bg-[var(--accent)] px-4 py-2 text-center text-sm font-medium text-white hover:bg-[var(--accent-hover)]"
                  >
                    {t.cta}
                  </a>
                </div>
              ))}
            </div>
            <div className="mt-6">
              <a href="/pricing" className="text-sm text-[var(--accent)] hover:underline">
                See full pricing details
              </a>
            </div>
          </div>
        </section>

        {/* Final CTA */}
        <section className="border-t border-[var(--border)]">
          <div className="mx-auto max-w-6xl px-4 py-16 text-center">
            <h2 className="text-2xl font-semibold tracking-tight md:text-3xl">
              Ready to challenge your model loyalty?
            </h2>
            <p className="mt-3 text-[var(--muted)]">
              Start a task and see which model each step actually needs.
            </p>
            <div className="mt-6 flex justify-center gap-3">
              <a
                href="/login"
                className="rounded-md bg-[var(--accent)] px-5 py-2.5 text-sm font-medium text-white hover:bg-[var(--accent-hover)]"
              >
                Get started
              </a>
              <a
                href="/chat"
                className="rounded-md border border-[var(--border)] px-5 py-2.5 text-sm font-medium text-[var(--text)] hover:bg-[var(--panel)]"
              >
                Open chat
              </a>
            </div>
          </div>
        </section>
      </main>
      <SiteFooter />
    </div>
  );
}