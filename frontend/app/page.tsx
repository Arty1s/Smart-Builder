"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { useAuth } from "@/lib/auth";
import Mascot from "@/components/chat/Mascot";
import SiteNav from "@/components/site/SiteNav";
import SiteFooter from "@/components/site/SiteFooter";
import EngineIntro from "@/components/site/landing/EngineIntro";
import Pipeline, { MODES } from "@/components/site/landing/Pipeline";
import EngineDemo from "@/components/site/landing/EngineDemo";
import TryBox from "@/components/site/landing/TryBox";
import ProofStrip from "@/components/site/landing/ProofStrip";
import EyeChart from "@/components/site/landing/EyeChart";
import LoyaltyCard from "@/components/site/landing/LoyaltyCard";
import Receipt from "@/components/site/landing/Receipt";
import SavingsCalc from "@/components/site/landing/SavingsCalc";
import WhoSees from "@/components/site/landing/WhoSees";
import { initLanding } from "@/components/site/landing/fx";
import "./landing.css";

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
          <h2 className="lx-h2 max-w-3xl">Stop paying for AIs you only half use.</h2>
          <SavingsCalc />
        </div>
      </section>

      {/* Receipts */}
      <section id="receipts" className="lx-section scroll-mt-16">
        <div className="lx-wrap">
          <Receipt />
        </div>
      </section>

      {/* Trust */}
      <section id="trust" className="lx-section scroll-mt-16">
        <div className="lx-wrap">
          <h2 className="lx-h2">Your work stays yours.</h2>
          <p className="lx-sub">Here is one prompt. Pick who&apos;s looking at it.</p>
          <WhoSees />
          <p className="lx-sees-more">
            Passwords are hashed, code runs in a time-limited sandbox, and web fetches can&apos;t reach private networks. The
            rest is in the <Link href="/privacy">privacy policy</Link> and <Link href="/terms">terms of service</Link>.
          </p>
        </div>
      </section>

      {/* CTA */}
      <section className="lx-section lx-cta">
        <div className="lx-wrap">
          <EyeChart />
        </div>
      </section>

      <SiteFooter />
    </div>
  );
}
