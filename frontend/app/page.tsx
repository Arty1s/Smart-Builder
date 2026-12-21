"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { ArrowRight, Building2, Check, ChevronDown, Coins, EyeOff, KeyRound, ListChecks, ReceiptText, ShieldCheck, Sparkles, SlidersHorizontal } from "lucide-react";
import { useAuth } from "@/lib/auth";
import Mascot from "@/components/chat/Mascot";
import SiteNav from "@/components/site/SiteNav";
import SiteFooter from "@/components/site/SiteFooter";
import EngineIntro from "@/components/site/landing/EngineIntro";
import Pipeline, { MODES } from "@/components/site/landing/Pipeline";
import EngineDemo from "@/components/site/landing/EngineDemo";
import TryBox from "@/components/site/landing/TryBox";
import ProofStrip from "@/components/site/landing/ProofStrip";
import SavingsCalc from "@/components/site/landing/SavingsCalc";
import { initLanding } from "@/components/site/landing/fx";
import "./landing.css";

const TRUST = [
  { icon: EyeOff, t: "No training on your work", b: "Skept doesn't train AI models on your prompts or files. Your ratings only tune which model gets picked." },
  { icon: KeyRound, t: "Encrypted keys and passwords", b: "Provider API keys are encrypted at rest and never shown back. Passwords are hashed, never stored in plain text." },
  { icon: Building2, t: "Isolated workspaces", b: "Every query is scoped to your organisation, so no other customer can reach your projects or history." },
  { icon: ReceiptText, t: "A receipt for every run", b: "See which models handled your data, why they were picked and what each step cost." },
  { icon: ShieldCheck, t: "Sandboxed tools", b: "Code runs in a time-limited sandbox, and web fetches are blocked from reaching private networks." },
  { icon: Sparkles, t: "No ads, no data sales", b: "We make money from plans, not from your data. We never sell personal information." },
];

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
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!loading && user) router.replace("/chat");
  }, [loading, user, router]);

  useEffect(() => {
    if (!rootRef.current) return;
    return initLanding(rootRef.current);
  }, []);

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
            We challenge your blind loyalty towards AIs
          </div>
          <h1 className="lx-h1 lx-enter" style={{ ["--d" as string]: 1 }}>
            Every AI.
            <br />
            <span className="lx-blind">One engine.</span>
          </h1>
          <p className="lx-lead lx-enter" style={{ ["--d" as string]: 2 }}>
            Skept reads your task, scores every model for quality, cost and speed, and runs the best one, or a whole
            team of them. Better answers, lower bills, one workspace.
          </p>

          <TryBox signedIn={!!user} />

          <div className="lx-enter mt-10 w-full" style={{ ["--d" as string]: 5 }}>
            <ProofStrip />
          </div>
        </div>
      </section>

      {/* Try the engine */}
      <section id="engine" className="lx-section scroll-mt-16">
        <div className="lx-wrap">
          <div className="max-w-3xl">
            <div className="lx-eyebrow">Engine playground</div>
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

      {/* Savings */}
      <section id="savings" className="lx-section scroll-mt-16">
        <div className="lx-wrap">
          <div className="max-w-3xl">
            <div className="lx-eyebrow">Savings calculator</div>
            <h2 className="lx-h2">Stop paying for AIs you only half use.</h2>
            <p className="lx-sub">
              Most people pay for two or three assistants and still use the wrong one half the time. See what one Skept
              plan costs instead.
            </p>
          </div>
          <SavingsCalc />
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

      {/* Trust */}
      <section id="trust" className="lx-section scroll-mt-16">
        <div className="lx-wrap">
          <div className="max-w-3xl">
            <div className="lx-eyebrow">Trust and security</div>
            <h2 className="lx-h2">Your work stays yours.</h2>
            <p className="lx-sub">
              Skept sends each step only to the model that runs it, and tells you exactly which one did.
            </p>
          </div>
          <div className="lx-trust">
            {TRUST.map(({ icon: Icon, t, b }) => (
              <div key={t} className="lx-trust-card">
                <span className="lx-point-icon">
                  <Icon size={18} />
                </span>
                <div className="lx-point-title">{t}</div>
                <p>{b}</p>
              </div>
            ))}
          </div>
          <p className="mt-6 text-[14px] text-[var(--text-secondary)]">
            Read the{" "}
            <Link href="/privacy" className="text-[var(--accent-text)] hover:underline">
              privacy policy
            </Link>{" "}
            and{" "}
            <Link href="/terms" className="text-[var(--accent-text)] hover:underline">
              terms of service
            </Link>
            .
          </p>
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
