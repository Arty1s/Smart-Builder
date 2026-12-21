"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ArrowRight, ArrowUp, Check, ChevronDown, Coins, ListChecks, Sparkles, SlidersHorizontal, X } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { PENDING_PROMPT_KEY } from "@/lib/pendingPrompt";
import Mascot from "@/components/chat/Mascot";
import SiteNav from "@/components/site/SiteNav";
import SiteFooter from "@/components/site/SiteFooter";
import EngineIntro from "@/components/site/landing/EngineIntro";
import Pipeline, { MODES } from "@/components/site/landing/Pipeline";
import EngineDemo from "@/components/site/landing/EngineDemo";
import { initLanding } from "@/components/site/landing/fx";
import "./landing.css";

const EXAMPLES = [
  "Analyse the EV market in Europe and write a brief",
  "Refactor my checkout code and add tests",
  "Turn these meeting notes into a project plan",
  "Compare three pricing strategies for my SaaS",
];

const CHIPS = ["Write a report", "Refactor my code", "Research a market", "Plan a launch"];

function Words({ text, accent }: { text: string; accent?: string }) {
  return (
    <>
      {text.split(" ").map((w, i) => (
        <span key={i} className="lx-w">
          {w}{" "}
        </span>
      ))}
      {accent && (
        <span className="lx-w lx-w-accent">
          {accent}
        </span>
      )}
    </>
  );
}

export default function Home() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [ask, setAsk] = useState("");
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!loading && user) router.replace("/chat");
  }, [loading, user, router]);

  useEffect(() => {
    if (!rootRef.current) return;
    return initLanding(rootRef.current);
  }, []);

  const submitAsk = (e: React.FormEvent) => {
    e.preventDefault();
    const text = ask.trim();
    try {
      if (text) sessionStorage.setItem(PENDING_PROMPT_KEY, text);
    } catch {}
    router.push(user ? "/chat" : "/login?mode=register");
  };

  return (
    <div ref={rootRef} className="lx min-h-screen text-[var(--text)]">
      <EngineIntro />

      {/* One continuous aura behind every section. */}
      <div className="lx-aura" aria-hidden="true">
        <div className="lx-blob lx-blob-a" />
        <div className="lx-blob lx-blob-b" />
        <div className="lx-blob lx-blob-c" />
        <div className="lx-grain" />
      </div>

      <SiteNav />

      {/* Hero */}
      <section className="lx-hero">
        <div className="lx-hero-media" aria-hidden="true">
          <video
            className="lx-hero-video"
            src="/media/skept-demo.mp4"
            poster="/media/skept-demo.jpg"
            autoPlay
            muted
            loop
            playsInline
            preload="metadata"
          />
          <div className="lx-hero-spot" />
          <div className="lx-hero-fade" />
        </div>

        <div className="lx-hero-inner">
          <div className="lx-pill lx-enter" style={{ ["--d" as string]: 0 }}>
            <span className="lx-pill-dot" />
            The AI workspace that picks the model for you
          </div>
          <h1 className="lx-h1 lx-enter" style={{ ["--d" as string]: 1 }}>
            We challenge your <span className="lx-blind">blind</span> loyalty towards&nbsp;AIs.
          </h1>
          <p className="lx-lead lx-enter" style={{ ["--d" as string]: 2 }}>
            Stop relying on just one AI. Skept picks the right model for every task, so you get better results, lower
            costs and a simpler workflow, all in one workspace.
          </p>

          <form onSubmit={submitAsk} className="lx-ask lx-enter" style={{ ["--d" as string]: 3 }}>
            <label htmlFor="landing-ask" className="sr-only">
              Describe your task
            </label>
            <input
              id="landing-ask"
              value={ask}
              onChange={(e) => setAsk(e.target.value)}
              placeholder={EXAMPLES[0]}
              data-typer={EXAMPLES.join("|")}
              autoComplete="off"
            />
            <div className="lx-ask-row">
              <span className="lx-auto">
                <Sparkles size={14} /> Auto routing
              </span>
              <button type="submit" aria-label="Start" className="lx-send">
                <ArrowUp size={18} strokeWidth={2.4} />
              </button>
            </div>
          </form>

          <div className="lx-chips lx-enter" style={{ ["--d" as string]: 4 }}>
            {CHIPS.map((c) => (
              <button key={c} type="button" onClick={() => setAsk(c)} className="lx-chip">
                {c}
              </button>
            ))}
          </div>

          <a href="#engine" className="lx-scrollcue lx-enter" style={{ ["--d" as string]: 5 }}>
            Try the engine <ChevronDown size={16} />
          </a>
        </div>
      </section>

      {/* Try the engine */}
      <section id="engine" className="lx-section scroll-mt-16">
        <div className="lx-wrap">
          <div className="max-w-3xl">
            <div className="lx-eyebrow">Try the engine</div>
            <h2 className="lx-h2">Your favourite AI vs. the engine.</h2>
            <p className="lx-sub">
              Pick a task and tell it what matters. Watch Skept score every model, wire up the best ones and compare
              the result with the AI you&apos;d have used anyway.
            </p>
          </div>
          <EngineDemo />
        </div>
      </section>

      {/* Statement */}
      <section className="lx-section">
        <div className="lx-wrap grid gap-14 lg:grid-cols-[1.25fr_1fr] lg:items-end">
          <h2 className="lx-statement">
            <Words text="You have a favourite AI." />
            <br />
            <Words text="Your task" accent="doesn't." />
          </h2>
          <ul className="grid gap-3">
            {[
              { icon: Sparkles, t: "Popular doesn't mean better.", b: "The most recognisable AI isn't always the right one for your work." },
              { icon: Coins, t: "More expensive doesn't mean smarter.", b: "Pay for the intelligence you need, not the name behind it." },
              { icon: SlidersHorizontal, t: "Stop choosing models.", b: "Tell us what you need. We'll handle the rest." },
            ].map(({ icon: Icon, t, b }, i) => (
              <li key={t} className="lx-point">
                <span className="lx-point-icon">
                  <Icon size={18} />
                </span>
                <div>
                  <div className="lx-point-title">{t}</div>
                  <div className="lx-point-body">{b}</div>
                </div>
              </li>
            ))}
          </ul>
        </div>
      </section>

      {/* How it works */}
      <section id="how-it-works" className="lx-section scroll-mt-16">
        <div className="lx-wrap">
          <div className="lx-how-head">
            <div>
              <div className="lx-eyebrow">How it works</div>
              <h2 className="lx-h2">
                From request to result,
                <br />
                in six steps.
              </h2>
              <p className="lx-sub">
                Every request goes through the same pipeline: understand it, plan it, pick the models, run it, check it,
                and hand it back.
              </p>
            </div>
            <div className="lx-how-mascot" aria-hidden="true">
              <div className="lx-float-card lx-fc-a">&lt;/&gt;</div>
              <div className="lx-float-card lx-fc-b">
                <span />
                <span />
                <span />
              </div>
              <Mascot size={260} alt="" />
            </div>
          </div>

          <Pipeline />

          <div className="lx-modes">
            <div className="lx-modes-label">Execution modes</div>
            {MODES.map(({ icon: Icon, title, tag }) => (
              <div key={title} className="lx-mode">
                <span className="lx-mode-icon">
                  <Icon size={18} />
                </span>
                <div>
                  <div className="lx-mode-title">{title}</div>
                  <div className="lx-mode-tag">{tag}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Value */}
      <section className="lx-section">
        <div className="lx-wrap grid items-center gap-12 lg:grid-cols-[1fr_1.2fr]">
          <div>
            <div className="lx-eyebrow">Why Skept</div>
            <h2 className="lx-h2">Why pay for a single AI?</h2>
            <p className="lx-sub">
              The big assistants are excellent, but each has strengths, trade-offs and limits. Instead of committing to
              one, get the right intelligence for every task in one workspace.
            </p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="lx-glass p-6">
              <div className="text-[14px] text-[var(--text-secondary)]">A single AI subscription</div>
              <div className="mt-1 text-[28px] font-semibold tracking-[-0.03em]">One model</div>
              <ul className="mt-5 space-y-2.5 text-[14px]">
                <Li ok>Access to one model</Li>
                <Li ok>Great at some tasks</Li>
                <Li>Not always the best choice</Li>
                <Li>Another subscription for more</Li>
              </ul>
            </div>
            <div className="lx-glass lx-glass-hot p-6">
              <div className="flex items-center gap-2 text-[14px] font-medium">
                <Mascot size={22} variant="head" alt="" /> Skept
              </div>
              <div className="mt-1 text-[28px] font-semibold tracking-[-0.03em]">
                From <span className="lx-grad-text">€9.99</span>
                <span className="text-[15px] font-normal text-[var(--muted)]"> / month</span>
              </div>
              <ul className="mt-5 space-y-2.5 text-[14px]">
                <Li ok accent>Multiple leading models</Li>
                <Li ok accent>The right AI for each task</Li>
                <Li ok accent>One workspace, one plan</Li>
                <Li ok accent>A receipt for every run</Li>
              </ul>
              <Link href="/pricing" className="mt-5 inline-flex items-center gap-1 text-[14px] font-medium text-[var(--accent-text)] hover:underline">
                Compare plans <ArrowRight size={15} />
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* Receipts */}
      <section id="receipts" className="lx-section scroll-mt-16">
        <div className="lx-wrap grid items-center gap-12 lg:grid-cols-[0.9fr_1.1fr]">
          <div>
            <div className="lx-eyebrow">Receipts</div>
            <h2 className="lx-h2">
              Intelligence.
              <br />
              With receipts.
            </h2>
            <p className="lx-sub">Every run tells you what was used, why it was picked, what it cost, and how the result was checked.</p>
            <ul className="mt-6 space-y-3 text-[15px]">
              {["Which models ran, and in what role", "Why they were selected", "Actual cost next to the single-model estimate", "How the result was validated"].map((t) => (
                <li key={t} className="flex items-center gap-2.5">
                  <span className="lx-tick">
                    <Check size={13} strokeWidth={2.6} />
                  </span>
                  {t}
                </li>
              ))}
            </ul>
          </div>
          <div>
            <ReceiptCard />
          </div>
        </div>
      </section>

      {/* CTA */}
      <section className="lx-section lx-cta">
        <div className="lx-cta-glow" aria-hidden="true" />
        <div className="lx-wrap relative text-center">
          <div className="mx-auto mb-6 w-fit lx-cta-badge">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/brand/owl-badge.webp" alt="" width={72} height={72} />
          </div>
          <h2 className="lx-h2 lx-h2-xl">Don&apos;t trust us blindly either.</h2>
          <p className="lx-sub mx-auto">Compare the results. See the costs. Decide for yourself.</p>
          <div className="mt-8 flex flex-wrap justify-center gap-3">
            <Link href="/login?mode=register" className="lx-btn lx-btn-primary">
              Start for free <ArrowRight size={17} />
            </Link>
            <Link href="/pricing" className="lx-btn lx-btn-ghost">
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
    <div className="lx-glass lx-receipt p-5">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 text-[15px] font-medium">
          <ListChecks size={18} className="text-[var(--accent-text)]" /> Execution report
        </div>
        <div className="flex items-center gap-2">
          <span className="rounded-full border border-[var(--border)] px-2 py-0.5 text-[11px] text-[var(--muted)]">Example</span>
          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-[var(--success)]">
            <Check size={12} /> Completed
          </span>
        </div>
      </div>
      <div className="mt-4 grid gap-3 sm:grid-cols-[1.2fr_1fr]">
        <div className="lx-inset p-4">
          <div className="text-[12px] text-[var(--muted)]">Models used</div>
          <ul className="mt-3 space-y-3 text-[13px]">
            {[
              { m: "Model A", r: "Planning & structure", c: "var(--chart-1)", w: 34 },
              { m: "Model B", r: "Implementation", c: "var(--chart-3)", w: 48 },
              { m: "Model C", r: "Review & tests", c: "var(--chart-2)", w: 18 },
            ].map((x) => (
              <li key={x.m}>
                <div className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-2">
                    <span className="h-2 w-2 rounded-full" style={{ background: x.c }} /> {x.m}
                  </span>
                  <span className="text-[var(--text-secondary)]">{x.r}</span>
                </div>
                <div className="lx-bar mt-1.5">
                  <span style={{ width: `${x.w}%`, background: x.c }} />
                </div>
              </li>
            ))}
          </ul>
        </div>
        <div className="lx-inset p-4">
          <div className="text-[12px] text-[var(--muted)]">Total cost</div>
          <div className="mt-1 font-mono text-[28px] font-medium tabular-nums">
            $0.68
          </div>
          <div className="mt-1 flex justify-between text-[12px] text-[var(--text-secondary)]">
            <span>Single-model estimate</span>
            <span className="font-mono tabular-nums">$2.40</span>
          </div>
          <div className="mt-3 rounded-lg bg-emerald-500/15 px-2.5 py-1.5 text-[12px] font-medium text-[var(--success)]">
            ↓ 72% lower on this run
          </div>
        </div>
      </div>
      <div className="mt-3 space-y-2">
        {["Why these models?", "Result validation"].map((t) => (
          <div key={t} className="lx-inset flex items-center justify-between px-4 py-2.5 text-[13px] font-medium">
            {t} <ChevronDown size={16} className="text-[var(--muted)]" />
          </div>
        ))}
      </div>
    </div>
  );
}
