import type { Metadata } from "next";
import Link from "next/link";
import ContactForm from "@/components/site/ContactForm";
import SitePage, { SiteHero } from "@/components/site/SitePage";
import { LEGAL } from "@/lib/legal";

export const metadata: Metadata = {
  title: "Contact",
  description: "Ask a question, report a problem or make a request about your data.",
};

const HINTS = [
  { t: "Locked out or closing your account?", b: "Write from the email address on the account, so we know it's yours." },
  { t: "Want your data, or want it gone?", b: "Choose \"Privacy or my data\" and say whether you'd like a copy, a correction or a deletion." },
  { t: "Something's broken?", b: "Tell us what you did and what happened. If it was a run, include its number." },
  { t: "Have an idea or want to work together?", b: "Tell us what you're trying to do. We're early, so what you say can change what we build." },
];

export default function ContactPage() {
  return (
    <SitePage>
      <div className="sx-contact">
        <div>
          <SiteHero title="Talk to us.">
            The people who build Skept read these messages. For how-to questions, the{" "}
            <Link href="/guide" className="sx-link">guide</Link> may be quicker.
          </SiteHero>
          <dl className="sx-rows mt-12">
            {HINTS.map((h) => (
              <div key={h.t}>
                <dt>{h.t}</dt>
                <dd>{h.b}</dd>
              </div>
            ))}
          </dl>
          {LEGAL.email && (
            <p className="sx-note">
              Or email <a className="sx-link" href={`mailto:${LEGAL.email}`}>{LEGAL.email}</a>.
            </p>
          )}
        </div>
        <ContactForm />
      </div>
    </SitePage>
  );
}
