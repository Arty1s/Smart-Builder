import SiteNav from "@/components/site/SiteNav";
import SiteFooter from "@/components/site/SiteFooter";

const faqs = [
  {
    q: "What is Skept?",
    a: "Skept is an orchestration platform that breaks a task into steps and routes each step to a model that fits its cost and quality profile, instead of defaulting to one model for everything.",
  },
  {
    q: "Is this production-ready?",
    a: "The platform is in active development. Billing runs in test mode, and several features are partial. Nothing here should be treated as a committed SLA or guaranteed uptime.",
  },
  {
    q: "What is real versus mock data?",
    a: "Mock provider responses are flagged as mock and are never presented as real. Benchmark scores for competitors are only recorded when actually executed through the same harness. Registries ship empty; no competitor prices are seeded as real data.",
  },
  {
    q: "How does routing work?",
    a: "Skept analyzes the task, plans steps, routes each step to candidate models, executes with budget guards, and verifies and reports the result. You can inspect the routing decision for each execution.",
  },
  {
    q: "What are the execution modes and tiers?",
    a: "Basic includes single-model execution (SINGLE). Pro adds same-model multi-agent (SAME_MODEL_MULTI). Ultra adds multi-model multi-agent (MULTI_MODEL_MULTI) and AUTO mode, where Skept selects the mode.",
  },
  {
    q: "Why are prices marked provisional?",
    a: "All prices are unvalidated business assumptions. Final prices, currency, allowances, and overage rules are not yet decided. See the pricing assumptions documentation for details.",
  },
  {
    q: "How is my data used?",
    a: "Data is tenant-scoped. Secrets are redacted. Usage is tracked for cost and quota enforcement. Data is not sold. Billing and usage figures are only shown where real data exists.",
  },
  {
    q: "Can I use my own providers or models?",
    a: "The platform supports registering providers and models. Availability depends on your deployment and configured credentials.",
  },
  {
    q: "Are cost savings guaranteed?",
    a: "No. Cost comparisons are estimates with stated assumptions and evidence levels. Equal tokens do not imply equal quality, and no savings numbers are fabricated.",
  },
  {
    q: "How do I get started?",
    a: "Create an account, create a project, and start a task from the chat. You can also inspect models and usage from the sidebar once signed in.",
  },
];

export default function FaqPage() {
  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--text)]">
      <SiteNav />
      <main className="mx-auto max-w-3xl px-4 py-16">
        <h1 className="text-3xl font-semibold tracking-tight md:text-4xl">Frequently asked questions</h1>
        <p className="mt-3 text-[var(--muted)]">
          Honest answers. Where data is missing, we say so instead of guessing.
        </p>
        <div className="mt-8 space-y-3">
          {faqs.map((f) => (
            <details
              key={f.q}
              className="group rounded-lg border border-[var(--border)] bg-[var(--panel)] p-4"
            >
              <summary className="cursor-pointer list-none font-medium text-[var(--text)]">
                {f.q}
              </summary>
              <p className="mt-3 text-sm text-[var(--muted)]">{f.a}</p>
            </details>
          ))}
        </div>
        <div className="mt-8">
          <a href="/pricing" className="text-sm text-[var(--accent)] hover:underline">
            See pricing
          </a>
        </div>
      </main>
      <SiteFooter />
    </div>
  );
}