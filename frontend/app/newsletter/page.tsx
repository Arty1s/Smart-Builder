import type { Metadata } from "next";
import NewsletterLink from "@/components/site/NewsletterLink";
import NewsletterSignup from "@/components/site/NewsletterSignup";
import SitePage, { SiteHero } from "@/components/site/SitePage";

export const metadata: Metadata = {
  title: "Newsletter",
  description: "News about Skept by email, when there's something worth reading.",
};

type Query = { confirm?: string | string[]; unsubscribe?: string | string[] };

export default function NewsletterPage({ searchParams }: { searchParams: Query }) {
  const { confirm, unsubscribe } = searchParams;
  if (typeof confirm === "string") {
    return (
      <SitePage>
        <NewsletterLink action="confirm" token={confirm} />
      </SitePage>
    );
  }
  if (typeof unsubscribe === "string") {
    return (
      <SitePage>
        <NewsletterLink action="unsubscribe" token={unsubscribe} />
      </SitePage>
    );
  }
  return (
    <SitePage>
      <SiteHero title="The Skept newsletter.">New features, what we learned, and what comes next.</SiteHero>
      <NewsletterSignup />
    </SitePage>
  );
}
