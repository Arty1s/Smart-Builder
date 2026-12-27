import SiteNav from "@/components/site/SiteNav";
import SiteFooter from "@/components/site/SiteFooter";
import "@/app/landing.css";
import "@/app/site.css";

/** Shell for every public page except the homepage: same aura, nav and footer. */
export default function SitePage({ children }: { children: React.ReactNode }) {
  return (
    <div className="lx min-h-screen text-[var(--text)]">
      <div className="lx-aura" aria-hidden="true" />
      <SiteNav />
      <main className="lx-wrap sx-main">{children}</main>
      <SiteFooter />
    </div>
  );
}

export function SiteHero({ title, children }: { title: React.ReactNode; children?: React.ReactNode }) {
  return (
    <header className="sx-hero">
      <h1 className="lx-h2 lx-h2-xl">{title}</h1>
      {children && <p className="lx-sub">{children}</p>}
    </header>
  );
}
