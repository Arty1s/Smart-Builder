import SiteNav from "@/components/site/SiteNav";
import SiteFooter from "@/components/site/SiteFooter";
import { LEGAL } from "@/lib/legal";

export type LegalSection = { h: string; p: (string | string[])[] };

export default function LegalPage({ title, intro, sections }: { title: string; intro: string; sections: LegalSection[] }) {
  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--text)]">
      <SiteNav />
      <main className="mx-auto max-w-3xl px-5 py-16 md:py-24">
        <p className="font-mono text-[12px] text-[var(--accent-text)]">Last updated {LEGAL.lastUpdated}</p>
        <h1 className="mt-3 text-[40px] font-semibold leading-[1.05] tracking-[-0.04em] md:text-[52px]">{title}</h1>
        <p className="mt-5 text-[17px] leading-relaxed text-[var(--text-secondary)]">{intro}</p>
        <nav aria-label="On this page" className="mt-8 flex flex-wrap gap-2">
          {sections.map((s, i) => (
            <a
              key={s.h}
              href={`#s${i + 1}`}
              className="rounded-full border border-[var(--border)] px-3 py-1.5 text-[13px] text-[var(--text-secondary)] hover:text-[var(--text)]"
            >
              {s.h}
            </a>
          ))}
        </nav>
        <div className="mt-12 space-y-12">
          {sections.map((s, i) => (
            <section key={s.h} id={`s${i + 1}`} className="scroll-mt-20">
              <h2 className="text-[22px] font-semibold tracking-[-0.02em]">{s.h}</h2>
              <div className="mt-3 space-y-3 text-[15.5px] leading-relaxed text-[var(--text-secondary)]">
                {s.p.map((block, j) =>
                  Array.isArray(block) ? (
                    <ul key={j} className="list-disc space-y-1.5 pl-5">
                      {block.map((li) => (
                        <li key={li}>{li}</li>
                      ))}
                    </ul>
                  ) : (
                    <p key={j}>{block}</p>
                  ),
                )}
              </div>
            </section>
          ))}
        </div>
        {(LEGAL.email || LEGAL.entity) && (
          <div className="mt-14 rounded-2xl border border-[var(--border)] bg-[var(--panel)] p-5 text-[14.5px] text-[var(--text-secondary)]">
            {LEGAL.entity && <p>Operator: {LEGAL.entity}</p>}
            {LEGAL.email && (
              <p>
                Contact:{" "}
                <a className="text-[var(--accent-text)] hover:underline" href={`mailto:${LEGAL.email}`}>
                  {LEGAL.email}
                </a>
              </p>
            )}
          </div>
        )}
      </main>
      <SiteFooter />
    </div>
  );
}
