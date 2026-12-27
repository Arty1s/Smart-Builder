import type { Metadata } from "next";
import Link from "next/link";
import SitePage, { SiteHero } from "@/components/site/SitePage";
import { LEGAL, LEGAL_DOCS } from "@/lib/legal";

export const metadata: Metadata = {
  title: "Legal",
  description: "Skept's terms of service, privacy policy and cookie notice.",
};

const PROMISES = [
  { t: "Your prompts reach one kind of outsider", b: "The AI provider whose model runs your task. Skept shows you which model that was." },
  { t: "We don't sell data or show ads", b: "There are no advertising or analytics trackers on this site." },
  { t: "We don't train AI models on your work", b: "Ratings you give only affect which models Skept picks." },
  { t: "You can ask for your data, or ask us to delete it", b: "Send a message from the contact page and choose \"Privacy or my data\"." },
];

export default function LegalPage() {
  return (
    <SitePage>
      <SiteHero title="The fine print, in plain words.">
        Three documents cover how you can use Skept and what happens to your data.
      </SiteHero>
      <ul className="sx-docs">
        {Object.values(LEGAL_DOCS).map((d) => (
          <li key={d.href}>
            <Link href={d.href}>
              <h2>{d.title}</h2>
              <p>{d.summary}</p>
              <small>
                Version {d.version}, {d.updated}
              </small>
            </Link>
          </li>
        ))}
      </ul>
      <section className="sx-split">
        <h2 className="sx-h3">The short version</h2>
        <dl className="sx-rows">
          {PROMISES.map((p) => (
            <div key={p.t}>
              <dt>{p.t}</dt>
              <dd>{p.b}</dd>
            </div>
          ))}
        </dl>
      </section>
      <p className="sx-note">
        {LEGAL.entity
          ? `Skept is operated by ${LEGAL.entity}.`
          : "Skept is run by a small independent team and isn't a registered company yet. We'll add the company's details here once it is."}{" "}
        Questions? <Link href="/contact?topic=privacy" className="sx-link">Contact us</Link>.
      </p>
    </SitePage>
  );
}
