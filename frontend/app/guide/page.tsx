import type { Metadata } from "next";
import DocBody from "@/components/site/DocBody";
import GiveToAi from "@/components/site/GiveToAi";
import SitePage, { SiteHero } from "@/components/site/SitePage";
import { GUIDE_UPDATED, guideMarkdown, guideSections } from "@/lib/guide";
import { siteUrl } from "@/lib/siteUrl";

export function generateMetadata(): Metadata {
  return {
    title: "Guide",
    description: "How to use Skept: getting started, routing, receipts, projects, plans, API, and what it can't do yet.",
    alternates: { types: { "text/markdown": `${siteUrl()}/guide.md` } },
  };
}

export default function GuidePage() {
  const site = siteUrl();
  return (
    <SitePage>
      <SiteHero title="How to use Skept.">
        What each part does, how to get good results, and what isn&apos;t built yet. Last updated {GUIDE_UPDATED}.
      </SiteHero>
      <GiveToAi guideUrl={`${site}/guide.md`} markdown={guideMarkdown(site)} />
      <DocBody sections={guideSections(site)} />
    </SitePage>
  );
}
