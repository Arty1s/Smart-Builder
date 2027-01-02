"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { ArrowRight } from "lucide-react";
import { useAuth } from "@/lib/auth";
import Mascot from "@/components/chat/Mascot";
import SiteNav from "@/components/site/SiteNav";
import SiteFooter from "@/components/site/SiteFooter";
import { IntroBoot, IntroReel } from "@/components/site/landing/EngineIntro";
import Pipeline from "@/components/site/landing/Pipeline";
import EngineDemo from "@/components/site/landing/EngineDemo";
import TryBox from "@/components/site/landing/TryBox";
import ProofStrip from "@/components/site/landing/ProofStrip";
import LoyaltyCard from "@/components/site/landing/LoyaltyCard";
import Receipt from "@/components/site/landing/Receipt";
import SavingsCalc from "@/components/site/landing/SavingsCalc";
import { initLanding } from "@/components/site/landing/fx";
import "./landing.css";

/** Keep these in step with /privacy. */
const TRUST = [
  { t: "Never used for training", b: "Skept doesn't train AI models on your prompts or files. Your ratings only tune which model gets picked." },
  { t: "Keys stay locked", b: "Provider API keys are encrypted at rest and never shown back. Passwords are hashed." },
  { t: "Closed to other customers", b: "Every query is scoped to your organisation, so nobody else can reach your projects or history." },
  { t: "You know who saw it", b: "Each step goes only to the model that runs it, and your receipt names every one." },
  { t: "Tools run in a sandbox", b: "Code runs with a time limit, and web fetches can't reach private networks." },
  { t: "Plans pay for it", b: "No ads and no data sales. We never sell personal information." },
];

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
      <IntroBoot />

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
          <div className="lx-title">
            <IntroReel />
            <h1 className="lx-h1">
              <span className="lx-h1-a">Every AI.</span> <span className="lx-h1-b">One engine.</span>
            </h1>
          </div>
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

      {/* Favourite AI */}
      <section className="lx-section">
        <div className="lx-wrap">
          <h2 className="lx-statement">
            You have a favourite AI.
            <br />
            Your task doesn&apos;t.
          </h2>
          <LoyaltyCard />
        </div>
      </section>

      {/* Try the engine */}
      <section id="engine" className="lx-section scroll-mt-16">
        <div className="lx-wrap">
          <h2 className="lx-h2">Your favourite AI vs. the engine.</h2>
          <p className="lx-sub">Pick a task and say what matters. Watch the engine wire up the models that fit.</p>
          <EngineDemo />
        </div>
      </section>

      {/* How it works */}
      <section id="how-it-works" className="lx-section scroll-mt-16">
        <div className="lx-wrap">
          <div className="lx-how-head">
            <h2 className="lx-h2">
              From request to result,
              <br />
              in six steps.
            </h2>
            <Mascot size={230} alt="" />
          </div>
          <Pipeline />
        </div>
      </section>

      {/* Receipts */}
      <section id="receipts" className="lx-section scroll-mt-16">
        <div className="lx-wrap">
          <Receipt />
        </div>
      </section>

      {/* Savings */}
      <section id="savings" className="lx-section scroll-mt-16">
        <div className="lx-wrap">
          <SavingsCalc />
        </div>
      </section>

      {/* Trust */}
      <section id="trust" className="lx-section scroll-mt-16">
        <div className="lx-wrap">
          <div className="lx-trust">
            <h2 className="lx-h2">Your work stays yours.</h2>
            <dl>
              {TRUST.map(({ t, b }) => (
                <div key={t}>
                  <dt>{t}</dt>
                  <dd>{b}</dd>
                </div>
              ))}
            </dl>
            <p>
              Read the <Link href="/privacy">privacy policy</Link> and <Link href="/terms">terms of service</Link>.
            </p>
          </div>
        </div>
      </section>

      {/* CTA */}
      <section className="lx-section lx-cta">
        <div className="lx-wrap lx-cta-in">
          <div>
            <h2 className="lx-h2 lx-h2-xl">Don&apos;t trust us blindly either.</h2>
            <p className="lx-sub">Compare the results. See the costs. Decide for yourself.</p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link href="/login?mode=register" className="lx-btn lx-btn-primary">
                Start for free <ArrowRight size={17} />
              </Link>
              <Link href="/pricing" className="lx-btn lx-btn-ghost">
                View pricing
              </Link>
            </div>
            <p className="lx-fine">No credit card required.</p>
          </div>
          <Mascot size={400} alt="" className="lx-cta-owl" />
        </div>
      </section>

      <SiteFooter />
    </div>
  );
}
