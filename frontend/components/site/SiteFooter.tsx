import Link from "next/link";
import Logo from "@/components/brand/Logo";

const cols = [
  {
    title: "Product",
    links: [
      { href: "/#how-it-works", label: "How it works" },
      { href: "/#receipts", label: "Receipts" },
      { href: "/pricing", label: "Pricing" },
      { href: "/faq", label: "FAQ" },
    ],
  },
  {
    title: "Account",
    links: [
      { href: "/login", label: "Log in" },
      { href: "/login?mode=register", label: "Create an account" },
      { href: "/chat", label: "Open workspace" },
    ],
  },
];

export default function SiteFooter() {
  return (
    <footer className="border-t border-[var(--border)] bg-[var(--sidebar)]">
      <div className="mx-auto max-w-6xl px-5 py-12">
        <div className="grid gap-10 md:grid-cols-[1.4fr_1fr_1fr]">
          <div>
            <Logo size={30} />
            <p className="mt-3 max-w-xs text-sm text-[var(--text-secondary)]">
              We challenge your blind loyalty towards AIs. The right model for every task, with a receipt for every run.
            </p>
          </div>
          {cols.map((c) => (
            <div key={c.title}>
              <div className="eyebrow">{c.title}</div>
              <ul className="mt-3 space-y-2 text-sm">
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
        <div className="mt-10 flex flex-col gap-2 border-t border-[var(--border)] pt-5 text-xs text-[var(--muted)] sm:flex-row sm:justify-between">
          <span>&copy; {new Date().getFullYear()} Skept. All rights reserved.</span>
          <span>Pricing and performance figures are provisional or illustrative unless labeled otherwise.</span>
        </div>
      </div>
    </footer>
  );
}
