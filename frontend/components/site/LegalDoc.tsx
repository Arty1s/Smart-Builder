import Link from "next/link";
import DocBody from "@/components/site/DocBody";
import SitePage, { SiteHero } from "@/components/site/SitePage";
import { splitSections } from "@/lib/guide";
import { LEGAL_DOCS, type LegalDocKey } from "@/lib/legal";

export default function LegalDoc({ doc, intro, markdown }: { doc: LegalDocKey; intro: string; markdown: string }) {
  const d = LEGAL_DOCS[doc];
  return (
    <SitePage>
      <SiteHero title={d.title}>{intro}</SiteHero>
      <p className="sx-note">
        Version {d.version}, updated {d.updated}. <Link href="/legal" className="sx-link">All legal documents</Link>
      </p>
      <DocBody sections={splitSections(markdown)} />
    </SitePage>
  );
}
