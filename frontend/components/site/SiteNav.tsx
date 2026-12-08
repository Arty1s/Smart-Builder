"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTheme } from "@/lib/theme";

const navLinks = [
  { href: "/chat", label: "Product" },
  { href: "/models", label: "Models" },
  { href: "/pricing", label: "Pricing" },
  { href: "/faq", label: "FAQ" },
];

export default function SiteNav() {
  const pathname = usePathname() || "";
  const { resolvedTheme, setTheme } = useTheme();

  return (
    <header className="sticky top-0 z-40 border-b border-[var(--border)] bg-[var(--bg)]/80 backdrop-blur">
      <div className="mx-auto flex h-14 max-w-6xl flex-wrap items-center justify-between gap-2 px-4">
        <Link href="/" className="flex items-center gap-2 font-semibold text-[var(--text)]">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/skept-owl.svg" alt="" className="h-7 w-7" />
          <span>Skept</span>
        </Link>
        <nav className="flex flex-wrap items-center gap-1 text-sm">
          {navLinks.map((l) => {
            const active = pathname === l.href || pathname.startsWith(l.href + "/");
            return (
              <Link
                key={l.href}
                href={l.href}
                className={`rounded-md px-2 py-1.5 transition-colors ${
                  active
                    ? "text-[var(--accent)] font-medium"
                    : "text-[var(--muted)] hover:text-[var(--text)]"
                }`}
              >
                {l.label}
              </Link>
            );
          })}
          <Link
            href="/login"
            className="rounded-md px-2 py-1.5 text-[var(--muted)] hover:text-[var(--text)]"
          >
            Sign in
          </Link>
          <Link
            href="/login"
            className="rounded-md bg-[var(--accent)] px-3 py-1.5 font-medium text-white hover:bg-[var(--accent-hover)]"
          >
            Get started
          </Link>
          <button
            type="button"
            onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
            aria-label="Toggle color theme"
            className="rounded-md border border-[var(--border)] px-2 py-1.5 text-xs text-[var(--muted)] hover:text-[var(--text)]"
          >
            {resolvedTheme === "dark" ? "Light" : "Dark"}
          </button>
        </nav>
      </div>
    </header>
  );
}