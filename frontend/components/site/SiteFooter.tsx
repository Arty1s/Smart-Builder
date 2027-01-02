import Link from "next/link";
import Logo from "@/components/brand/Logo";

const cols = [
  {
    title: "Product",
    links: [
      { href: "/#engine", label: "Try the engine" },
      { href: "/#how-it-works", label: "How it works" },
      { href: "/#savings", label: "Savings calculator" },
      { href: "/pricing", label: "Pricing" },
    ],
  },
  {
    title: "Help",
    links: [
      { href: "/guide", label: "Guide" },
      { href: "/faq", label: "FAQ" },
      { href: "/guide#use-the-api", label: "API" },
      { href: "/contact", label: "Contact" },
    ],
  },
  {
    title: "Skept",
    links: [
      { href: "/about", label: "About" },
      { href: "/blog", label: "Blog" },
      { href: "/newsletter", label: "Newsletter" },
      { href: "/login", label: "Log in" },
      { href: "/login?mode=register", label: "Create an account" },
    ],
  },
  {
    title: "Legal",
    links: [
      { href: "/legal", label: "All documents" },
      { href: "/privacy", label: "Privacy" },
      { href: "/cookies", label: "Cookies" },
      { href: "/terms", label: "Terms" },
    ],
  },
];

export default function SiteFooter() {
  return (
    <footer className="site-footer relative border-t border-[var(--border)] bg-[#05080f]">
      <div className="mx-auto max-w-[1200px] px-5 pb-10 pt-14">
        <div className="grid grid-cols-2 gap-10 lg:grid-cols-[1.5fr_1fr_1fr_1fr_1fr]">
          <div className="col-span-2 lg:col-span-1">
            <Logo size={34} />
            <p className="mt-4 max-w-xs text-[14px] leading-relaxed text-[var(--text-secondary)]">
              Every AI, one engine. Skept picks the right model for every task and gives you a receipt for every run.
            </p>
          </div>
          {cols.map((c) => (
            <div key={c.title}>
              <div className="text-[13px] font-medium text-[var(--text)]">{c.title}</div>
              <ul className="mt-4 space-y-2.5 text-[14px]">
                {c.links.map((l) => (
                  <li key={l.href}>
                    <Link href={l.href} className="text-[var(--text-secondary)] hover:text-[var(--text)]">
                      {l.label}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
        <div className="mt-12 flex flex-col gap-2 border-t border-[var(--border)] pt-6 text-[12.5px] text-[var(--muted)] sm:flex-row sm:items-center sm:justify-between">
          <span>
            {/* Built pages keep the year they were built in. Without the flag, a new year fails
                hydration, and links to other pages stop working across the whole site. */}
            &copy; <span suppressHydrationWarning>{new Date().getFullYear()}</span> Skept. All rights reserved.
          </span>
          <span>Prices and performance figures are provisional unless labelled otherwise.</span>
        </div>
      </div>
    </footer>
  );
}
