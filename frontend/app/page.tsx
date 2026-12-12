"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  ArrowRight,
  Check,
  CheckCircle2,
  ChevronDown,
  Coins,
  GitBranch,
  ListChecks,
  Network,
  PackageCheck,
  ScanSearch,
  SendHorizontal,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Users,
  Workflow,
  X,
  Zap,
} from "lucide-react";
import { useAuth } from "@/lib/auth";
import { PENDING_PROMPT_KEY } from "@/lib/pendingPrompt";
import Mascot from "@/components/chat/Mascot";
import SiteNav from "@/components/site/SiteNav";
import SiteFooter from "@/components/site/SiteFooter";


const PIPELINE = [
  { icon: ScanSearch, title: "Analyze", body: "Reads intent, domain and complexity, and what tools the task needs." },
  { icon: ListChecks, title: "Plan", body: "Breaks the work into steps and works out what depends on what." },
  { icon: GitBranch, title: "Route", body: "Scores models on quality, cost, speed and fit, and picks the best." },
  { icon: Workflow, title: "Execute", body: "Runs one model, an agent team, or several models in parallel." },
  { icon: ShieldCheck, title: "Validate", body: "Checks accuracy and consistency, runs tests where there are any." },
  { icon: PackageCheck, title: "Deliver", body: "Hands back the result with a receipt of what was used and why." },
];

const MODES = [
  {
    icon: Zap,
    title: "Single model",
    body: "One model, direct execution. Fast and cost-efficient for focused tasks.",
    roles: ["Model A → Task"],
  },
  {
    icon: Users,
    title: "Same-model agents",
    body: "Specialised agents that share one model. Better structure and quality.",
    roles: ["Planner", "Worker", "Reviewer"],
  },
  {
    icon: Network,
    title: "Multi-model agents",
    body: "Each agent runs on the model that is best at its job. The highest quality.",
    roles: ["Planner · A", "Developer · B", "QA · C"],
  },
];

export default function Home() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [ask, setAsk] = useState("");

  useEffect(() => {
    if (!loading && user) router.replace("/chat");
  }, [loading, user, router]);

  const submitAsk = (e: React.FormEvent) => {
    e.preventDefault();
    const text = ask.trim();
    try {
      if (text) sessionStorage.setItem(PENDING_PROMPT_KEY, text);
    } catch {}
    router.push(user ? "/chat" : "/login?mode=register");
  };

  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--text)]">
      <SiteNav />

      {/* Hero */}
      <section className="relative overflow-hidden">
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(55%_60%_at_75%_30%,var(--accent-subtle),transparent_70%)]" />
        <div className="pointer-events-none absolute inset-0 grid-fade opacity-50" />
        <div className="relative mx-auto grid max-w-6xl items-center gap-10 px-5 pb-10 pt-14 md:grid-cols-[1.15fr_0.85fr] md:pt-20">
          <div className="animate-fade-up">
            <div className="mb-5 inline-flex items-center gap-2 rounded-full border border-[var(--border)] bg-[var(--panel)] px-3 py-1 text-[12px] font-semibold uppercase tracking-[0.08em] text-[var(--text-secondary)]">
              <span className="h-1.5 w-1.5 rounded-full bg-[var(--accent)]" /> AI workspace for modern work
            </div>
            <h1 className="text-[42px] font-bold leading-[1.02] tracking-[-0.035em] sm:text-[56px] lg:text-[64px]">
              We challenge your <span className="text-gradient-accent">blind</span> loyalty towards AIs.
            </h1>
            <p className="mt-5 max-w-xl text-[17px] leading-relaxed text-[var(--text-secondary)] sm:text-[19px]">
              Stop relying on just one AI. Skept picks the right model for every task, so you get better results,
              lower costs and a simpler workflow, all in one workspace.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link
                href="/login?mode=register"
                className="inline-flex items-center gap-2 rounded-xl bg-[var(--accent)] px-5 py-3 text-[15px] font-semibold text-white shadow-[0_12px_28px_-10px_var(--accent-ring)] hover:bg-[var(--accent-hover)]"
              >
                Start for free <ArrowRight size={17} />
              </Link>
              <a
                href="#how-it-works"
                className="inline-flex items-center gap-2 rounded-xl border border-[var(--border-strong)] bg-[var(--panel)] px-5 py-3 text-[15px] font-semibold hover:bg-[var(--hover)]"
              >
                See how it works <ChevronDown size={17} />
              </a>
            </div>
          </div>
          <div className="relative mx-auto flex h-[470px] w-full max-w-[360px] items-end justify-center" aria-hidden="true">
            <div className="absolute bottom-4 left-1/2 h-12 w-[85%] -translate-x-1/2 rounded-[50%] border border-[var(--accent-ring)] bg-[var(--accent-subtle)] shadow-[0_0_60px_10px_var(--accent-subtle)]" />
            <div className="relative animate-float pb-7">
              <Mascot size={420} alt="" priority />
            </div>
          </div>
        </div>

        {/* Ask bar */}
        <div className="relative mx-auto max-w-6xl px-5 pb-20">
          <form
            onSubmit={submitAsk}
            className="grid items-center gap-4 rounded-2xl border border-[var(--border-strong)] bg-[var(--panel)] p-5 shadow-[var(--shadow-lg)] md:grid-cols-[260px_1fr]"
          >
            <div className="md:border-r md:border-[var(--border)] md:pr-5">
              <div className="text-[19px] font-semibold tracking-tight">Tell us what you need.</div>
              <div className="text-[14px] text-[var(--text-secondary)]">We&apos;ll find the right AI for the job.</div>
            </div>
            <div className="flex items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--bg)] p-1.5 pl-4 focus-within:border-[var(--accent)] focus-within:ring-4 focus-within:ring-[var(--accent-subtle)]">
              <label htmlFor="landing-ask" className="sr-only">Describe your task</label>
              <input
                id="landing-ask"
                value={ask}
                onChange={(e) => setAsk(e.target.value)}
                placeholder="e.g. Analyse a market, write a report, refactor my code…"
                className="min-w-0 flex-1 bg-transparent py-2 text-[15px] outline-none placeholder:text-[var(--muted)]"
              />
              <button
                type="submit"
                aria-label="Start"
                className="inline-flex h-10 w-11 shrink-0 items-center justify-center rounded-lg bg-[var(--accent)] text-white hover:bg-[var(--accent-hover)]"
              >
                <SendHorizontal size={18} />
              </button>
            </div>
          </form>
        </div>
      </section>

      {/* Problem */}
      <section className="border-y border-[var(--border)] bg-[var(--sidebar)]">
        <div className="mx-auto grid max-w-6xl gap-12 px-5 py-20 md:grid-cols-2">
          <div>
            <h2 className="text-[34px] font-bold leading-[1.08] tracking-[-0.03em] sm:text-[42px]">
              You have a favourite AI.
              <br />
              <span className="text-gradient-accent">Your task doesn&apos;t.</span>
            </h2>
            <p className="mt-5 max-w-md text-[16px] leading-relaxed text-[var(--text-secondary)]">
              Different tasks need different intelligence. Skept chooses the right AI for you, every time.
            </p>
          </div>
          <ul className="space-y-6">
            {[
              { icon: Sparkles, t: "Popular doesn't mean better.", b: "The most recognisable AI isn't always the right one for your work." },
              { icon: Coins, t: "More expensive doesn't mean smarter.", b: "Pay for the intelligence you need, not the name behind it." },
              { icon: SlidersHorizontal, t: "Stop choosing models. Start getting results.", b: "Tell us what you need. We'll handle the rest." },
            ].map(({ icon: Icon, t, b }) => (
              <li key={t} className="flex gap-4">
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-[var(--border)] bg-[var(--panel)] text-[var(--accent-text)]">
                  <Icon size={20} />
                </span>
                <div>
                  <div className="text-[17px] font-semibold">{t}</div>
                  <div className="mt-0.5 text-[15px] text-[var(--text-secondary)]">{b}</div>
                </div>
              </li>
            ))}
          </ul>
        </div>
      </section>

      {/* How it works */}
      <section id="how-it-works" className="scroll-mt-16">
        <div className="mx-auto max-w-6xl px-5 py-20">
          <div className="max-w-2xl">
            <div className="eyebrow mb-2">How it works</div>
            <h2 className="text-[34px] font-bold leading-tight tracking-[-0.03em] sm:text-[40px]">
              From request to result, in six steps.
            </h2>
            <p className="mt-3 text-[16px] text-[var(--text-secondary)]">
              Every request goes through the same pipeline: understand it, plan it, pick the models, run it, check it,
              and hand it back.
            </p>
          </div>
          <ol className="mt-10 grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
            {PIPELINE.map(({ icon: Icon, title, body }, i) => (
              <li key={title} className="relative rounded-2xl border border-[var(--border)] bg-[var(--panel)] p-4">
                <div className="flex items-center justify-between">
                  <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[var(--accent-subtle)] text-[var(--accent-text)]">
                    <Icon size={18} />
                  </span>
                  <span className="text-[12px] font-semibold tabular-nums text-[var(--muted)]">0{i + 1}</span>
                </div>
                <div className="mt-3 text-[15px] font-semibold">{title}</div>
                <p className="mt-1 text-[13px] leading-snug text-[var(--text-secondary)]">{body}</p>
              </li>
            ))}
          </ol>

          <div className="mt-6 grid gap-4 md:grid-cols-3">
            {MODES.map(({ icon: Icon, title, body, roles }) => (
              <div key={title} className="rounded-2xl border border-[var(--border)] bg-[var(--panel)] p-6">
                <div className="flex items-center gap-3">
                  <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-[var(--panel-2)] text-[var(--accent-text)]">
                    <Icon size={20} />
                  </span>
                  <div className="text-[17px] font-semibold">{title}</div>
                </div>
                <p className="mt-3 text-[14px] text-[var(--text-secondary)]">{body}</p>
                <div className="mt-4 flex flex-wrap gap-1.5">
                  {roles.map((r) => (
                    <span key={r} className="rounded-lg border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1 text-[12px] text-[var(--text-secondary)]">
                      {r}
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Value */}
      <section className="border-y border-[var(--border)] bg-[var(--sidebar)]">
        <div className="mx-auto grid max-w-6xl items-center gap-10 px-5 py-20 lg:grid-cols-[1fr_1.2fr]">
          <div>
            <h2 className="text-[34px] font-bold leading-[1.08] tracking-[-0.03em] sm:text-[40px]">
              Why pay for <span className="text-gradient-accent">a single AI</span>?
            </h2>
            <p className="mt-4 text-[16px] leading-relaxed text-[var(--text-secondary)]">
              The big assistants are excellent, but each has strengths, trade-offs and limits. Instead of committing to
              one, get the right intelligence for every task in one workspace.
            </p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="rounded-2xl border border-[var(--border)] bg-[var(--panel)] p-6">
              <div className="text-[14px] font-medium text-[var(--text-secondary)]">A single AI subscription</div>
              <div className="mt-1 text-[28px] font-bold tracking-tight">One model</div>
              <ul className="mt-5 space-y-2.5 text-[14px]">
                <Li ok>Access to one model</Li>
                <Li ok>Great at some tasks</Li>
                <Li>Not always the best choice</Li>
                <Li>Another subscription for more</Li>
              </ul>
            </div>
            <div className="relative rounded-2xl border border-[var(--accent)] bg-[var(--panel)] p-6 shadow-[0_0_0_1px_var(--accent),0_20px_50px_-20px_var(--accent-ring)]">
              <div className="flex items-center gap-2 text-[14px] font-semibold">
                <Mascot size={22} variant="head" alt="" /> Skept
              </div>
              <div className="mt-1 text-[28px] font-bold tracking-tight">
                From <span className="text-[var(--accent-text)]">€9.99</span>
                <span className="text-[15px] font-medium text-[var(--muted)]"> / month</span>
              </div>
              <ul className="mt-5 space-y-2.5 text-[14px]">
                <Li ok accent>Multiple leading models</Li>
                <Li ok accent>The right AI for each task</Li>
                <Li ok accent>One workspace, one plan</Li>
                <Li ok accent>A receipt for every run</Li>
              </ul>
              <Link href="/pricing" className="mt-5 inline-flex items-center gap-1 text-[14px] font-semibold text-[var(--accent-text)] hover:underline">
                Compare plans <ArrowRight size={15} />
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* Receipts */}
      <section id="receipts" className="scroll-mt-16">
        <div className="mx-auto grid max-w-6xl items-center gap-12 px-5 py-20 lg:grid-cols-[0.9fr_1.1fr]">
          <div>
            <h2 className="text-[34px] font-bold leading-[1.08] tracking-[-0.03em] sm:text-[40px]">
              Intelligence.
              <br />
              <span className="text-gradient-accent">With receipts.</span>
            </h2>
            <p className="mt-4 text-[16px] leading-relaxed text-[var(--text-secondary)]">
              Every run tells you what was used, why it was picked, what it cost, and how the result was checked.
            </p>
            <ul className="mt-6 space-y-3 text-[15px]">
              {["Which models ran, and in what role", "Why they were selected", "Actual cost next to the single-model estimate", "How the result was validated"].map((t) => (
                <li key={t} className="flex items-center gap-2.5">
                  <CheckCircle2 size={18} className="shrink-0 text-[var(--accent-text)]" /> {t}
                </li>
              ))}
            </ul>
          </div>
          <ReceiptCard />
        </div>
      </section>

      {/* CTA */}
      <section className="relative overflow-hidden border-t border-[var(--border)]">
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(50%_80%_at_50%_100%,var(--accent-subtle),transparent_70%)]" />
        <div className="relative mx-auto max-w-3xl px-5 py-24 text-center">
          <h2 className="text-[36px] font-bold leading-tight tracking-[-0.03em] sm:text-[46px]">Don&apos;t trust us blindly either.</h2>
          <p className="mt-3 text-[17px] text-[var(--text-secondary)]">Compare the results. See the costs. Decide for yourself.</p>
          <div className="mt-8 flex flex-wrap justify-center gap-3">
            <Link
              href="/login?mode=register"
              className="inline-flex items-center gap-2 rounded-xl bg-[var(--accent)] px-5 py-3 text-[15px] font-semibold text-white shadow-[0_12px_28px_-10px_var(--accent-ring)] hover:bg-[var(--accent-hover)]"
            >
              Start for free <ArrowRight size={17} />
            </Link>
            <Link href="/pricing" className="inline-flex items-center rounded-xl border border-[var(--border-strong)] bg-[var(--panel)] px-5 py-3 text-[15px] font-semibold hover:bg-[var(--hover)]">
              View pricing
            </Link>
          </div>
          <div className="mt-6 flex flex-wrap justify-center gap-x-6 gap-y-2 text-[13px] text-[var(--text-secondary)]">
            {["No credit card required", "Access to multiple models", "Full transparency"].map((t) => (
              <span key={t} className="inline-flex items-center gap-1.5">
                <Check size={15} className="text-[var(--accent-text)]" /> {t}
              </span>
            ))}
          </div>
        </div>
      </section>

      <SiteFooter />
    </div>
  );
}

function Li({ children, ok, accent }: { children: React.ReactNode; ok?: boolean; accent?: boolean }) {
  return (
    <li className="flex items-center gap-2.5">
      {ok ? (
        <Check size={16} className={accent ? "text-[var(--accent-text)]" : "text-[var(--text-secondary)]"} />
      ) : (
        <X size={16} className="text-[var(--muted)]" />
      )}
      <span className={ok ? "" : "text-[var(--text-secondary)]"}>{children}</span>
    </li>
  );
}

/** Illustrative receipt. Clearly labelled as an example: no real figures. */
function ReceiptCard() {
  return (
    <div className="rounded-2xl border border-[var(--border-strong)] bg-[var(--panel)] p-5 shadow-[var(--shadow-lg)]">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 text-[15px] font-semibold">
          <ListChecks size={18} className="text-[var(--accent-text)]" /> Execution report
        </div>
        <div className="flex items-center gap-2">
          <span className="rounded-full border border-[var(--border)] px-2 py-0.5 text-[11px] text-[var(--muted)]">Example</span>
          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-semibold text-[var(--success)]">
            <Check size={12} /> Completed
          </span>
        </div>
      </div>
      <div className="mt-4 grid gap-3 sm:grid-cols-[1.2fr_1fr]">
        <div className="rounded-xl border border-[var(--border)] bg-[var(--bg)] p-4">
          <div className="text-[12px] font-semibold text-[var(--muted)]">Models used</div>
          <ul className="mt-3 space-y-2.5 text-[13px]">
            <li className="flex items-center justify-between gap-2">
              <span className="flex items-center gap-2"><span className="h-2 w-2 rounded-full bg-[var(--chart-1)]" /> Model A</span>
              <span className="text-[var(--text-secondary)]">Planning &amp; structure</span>
            </li>
            <li className="flex items-center justify-between gap-2">
              <span className="flex items-center gap-2"><span className="h-2 w-2 rounded-full bg-[var(--chart-3)]" /> Model B</span>
              <span className="text-[var(--text-secondary)]">Implementation</span>
            </li>
            <li className="flex items-center justify-between gap-2">
              <span className="flex items-center gap-2"><span className="h-2 w-2 rounded-full bg-[var(--chart-2)]" /> Model C</span>
              <span className="text-[var(--text-secondary)]">Review &amp; tests</span>
            </li>
          </ul>
        </div>
        <div className="rounded-xl border border-[var(--border)] bg-[var(--bg)] p-4">
          <div className="text-[12px] font-semibold text-[var(--muted)]">Total cost</div>
          <div className="mt-1 text-[26px] font-bold tabular-nums">$0.68</div>
          <div className="mt-1 flex justify-between text-[12px] text-[var(--text-secondary)]">
            <span>Single-model estimate</span>
            <span className="tabular-nums">$2.40</span>
          </div>
          <div className="mt-3 rounded-lg bg-emerald-500/15 px-2.5 py-1.5 text-[12px] font-semibold text-[var(--success)]">
            ↓ 72% lower on this run
          </div>
        </div>
      </div>
      <div className="mt-3 space-y-2">
        {["Why these models?", "Result validation"].map((t) => (
          <div key={t} className="flex items-center justify-between rounded-xl border border-[var(--border)] px-4 py-2.5 text-[13px] font-medium">
            {t} <ChevronDown size={16} className="text-[var(--muted)]" />
          </div>
        ))}
      </div>
    </div>
  );
}
