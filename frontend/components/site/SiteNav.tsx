"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { ArrowRight, Menu, X } from "lucide-react";
import Logo from "@/components/brand/Logo";
import { ThemeToggle } from "@/components/chat/TopBar";

const navLinks = [
  { href: "/#engine", label: "Try the engine" },
  { href: "/#how-it-works", label: "How it works" },
  { href: "/#receipts", label: "Receipts" },
  { href: "/pricing", label: "Pricing" },
  { href: "/faq", label: "FAQ" },
];

export default function SiteNav() {
  const pathname = usePathname() || "";
  const [open, setOpen] = useState(false);

  return (
    <header className="sticky top-0 z-40 border-b border-[var(--border)] bg-[var(--bg)]/75 backdrop-blur-xl">
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-4 px-5">
        <Link href="/" aria-label="Skept home" className="rounded-lg">
          <Logo size={32} />
        </Link>
        <nav className="hidden items-center gap-1 text-[14px] md:flex" aria-label="Site">
          {navLinks.map((l) => {
            const active = !l.href.includes("#") && (pathname === l.href || pathname.startsWith(l.href + "/"));
            return (
              <Link
                key={l.href}
                href={l.href}
                className={`rounded-lg px-3 py-2 transition-colors ${
                  active ? "font-medium text-[var(--text)]" : "text-[var(--text-secondary)] hover:text-[var(--text)]"
                }`}
              >
                {l.label}
              </Link>
            );
          })}
        </nav>
        <div className="hidden items-center gap-2 md:flex">
          <ThemeToggle />
          <Link
            href="/login"
            className="rounded-[10px] border border-[var(--border-strong)] px-3.5 py-2 text-[14px] font-medium text-[var(--text)] hover:bg-[var(--hover)]"
          >
            Log in
          </Link>
          <Link
            href="/login?mode=register"
            className="inline-flex items-center gap-1.5 rounded-[10px] bg-[var(--accent)] px-3.5 py-2 text-[14px] font-semibold text-white shadow-[0_8px_20px_-8px_var(--accent-ring)] hover:bg-[var(--accent-hover)]"
          >
            Start for free <ArrowRight size={15} />
          </Link>
        </div>
        <button
          type="button"
          className="rounded-lg p-2 text-[var(--text)] hover:bg-[var(--hover)] md:hidden"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          aria-label={open ? "Close menu" : "Open menu"}
        >
          {open ? <X size={20} /> : <Menu size={20} />}
        </button>
      </div>
      {open && (
        <div className="border-t border-[var(--border)] px-5 pb-5 pt-2 md:hidden">
          <nav className="flex flex-col" aria-label="Site mobile">
            {navLinks.map((l) => (
              <Link key={l.href} href={l.href} onClick={() => setOpen(false)} className="rounded-lg px-2 py-2.5 text-[15px] text-[var(--text-secondary)] hover:text-[var(--text)]">
                {l.label}
              </Link>
            ))}
          </nav>
          <div className="mt-3 flex items-center gap-2">
            <ThemeToggle />
            <Link href="/login" className="flex-1 rounded-[10px] border border-[var(--border-strong)] px-3 py-2 text-center text-sm font-medium">Log in</Link>
            <Link href="/login?mode=register" className="flex-1 rounded-[10px] bg-[var(--accent)] px-3 py-2 text-center text-sm font-semibold text-white">Start free</Link>
          </div>
        </div>
      )}
    </header>
  );
}
