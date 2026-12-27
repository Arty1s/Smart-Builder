import type { Metadata } from "next";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import Mascot from "@/components/chat/Mascot";
import SitePage, { SiteHero } from "@/components/site/SitePage";

export const metadata: Metadata = {
  title: "About",
  description: "Why Skept exists, how it treats AI models, and who is building it.",
};

const RULES = [
  {
    t: "No favourites",
    b: "A model gets picked because it suits the task. We don't make a model of our own, so we have nothing to push.",
  },
  {
    t: "Show the working",
    b: "Each run records which model did the work, why it was chosen and what it cost.",
  },
  {
    t: "Say when we don't know",
    b: "If a price or a measurement is missing, Skept says so. It won't fill the gap with a guess.",
  },
  {
    t: "You can overrule it",
    b: "Choose the model yourself, change what matters most, or stop a run halfway.",
  },
];

const DOES = [
  {
    t: "Reads the task first",
    b: "It works out what kind of work you're asking for, how hard it is and which abilities it needs. A one-line email and a database migration don't get treated the same.",
  },
  {
    t: "Compares models on that task",
    b: "Each available model is scored on quality, cost and speed for the job in front of it. You decide which of those counts most.",
  },
  {
    t: "Runs one model or a team",
    b: "Simple work goes to one model. Bigger jobs can be split between agents that plan, do and review.",
  },
  {
    t: "Checks and reports",
    b: "The result is checked against the request, and the run's page shows the model, the reason, the time and the cost.",
  },
];

const FOR = [
  { t: "People who pay for several AIs", b: "You keep switching tabs to find the one that gets it right. Skept makes that choice for each task." },
  { t: "Builders and small teams", b: "You want good output without sending every small job to the most expensive model, and you need to see where the money went." },
  { t: "Anyone who has to explain their work", b: "When someone asks where an answer came from, you can show which model wrote it and how it was checked." },
];

export default function AboutPage() {
  return (
    <SitePage>
      <div className="sx-about-top">
        <SiteHero title="We're skeptical of AI. That's why we built this.">
          Skept puts many AI models behind one workspace and picks the right one for each task, with the reasons on show.
        </SiteHero>
        <Mascot size={340} alt="Skept's owl mascot" className="sx-about-owl" priority />
      </div>

      <section className="sx-blue sx-why" aria-label="Why we built Skept">
        <p>Most people choose one AI and use it for everything. It&apos;s a habit, and it means paying for an expensive model to write a two-line email, or trusting a cheap one with work that matters.</p>
        <p>The best model changes from task to task, and from month to month. Keeping track of that is a job for software.</p>
      </section>

      <section className="sx-split">
        <h2 className="sx-h3">What Skept does</h2>
        <dl className="sx-rows">
          {DOES.map((r) => (
            <div key={r.t}>
              <dt>{r.t}</dt>
              <dd>{r.b}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section className="sx-split">
        <h2 className="sx-h3">Who it&apos;s for</h2>
        <dl className="sx-rows">
          {FOR.map((r) => (
            <div key={r.t}>
              <dt>{r.t}</dt>
              <dd>{r.b}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section className="sx-split">
        <h2 className="sx-h3">How we want Skept to behave</h2>
        <dl className="sx-rows">
          {RULES.map((r) => (
            <div key={r.t}>
              <dt>{r.t}</dt>
              <dd>{r.b}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section className="sx-split">
        <h2 className="sx-h3">Who we are</h2>
        <div className="sx-prose">
          <p>
            We&apos;re a small independent team, and Skept is in early access. We&apos;re building it while people use it, so
            some parts are unfinished. We keep a public list of{" "}
            <Link href="/guide#what-skept-can-t-do-yet">what Skept can&apos;t do yet</Link>.
          </p>
          <p>
            Working today: routing, receipts, projects with file history, usage reports, an API, and connections for Telegram,
            custom APIs and MCP servers. We&apos;re working on chats that remember what you said earlier, and on letting agents use
            your files and connected tools.
          </p>
          <p>If something is broken, confusing or missing, tell us. It helps us decide what to build next.</p>
        </div>
      </section>

      <div className="sx-end">
        <h2 className="lx-h2">Put it to the test.</h2>
        <div className="sx-end-row">
          <Link href="/login?mode=register" className="lx-btn lx-btn-primary">
            Start for free <ArrowRight size={17} />
          </Link>
          <Link href="/contact" className="lx-btn lx-btn-ghost">
            Contact us
          </Link>
        </div>
      </div>
    </SitePage>
  );
}
