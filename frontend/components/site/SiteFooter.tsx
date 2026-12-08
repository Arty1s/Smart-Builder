import Link from "next/link";

export default function SiteFooter() {
  return (
    <footer className="border-t border-[var(--border)] bg-[var(--panel)]">
      <div className="mx-auto max-w-6xl px-4 py-10">
        <div className="grid gap-8 md:grid-cols-3">
          <div>
            <div className="flex items-center gap-2 font-semibold text-[var(--text)]">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src="/skept-owl.svg" alt="" className="h-6 w-6" />
              <span>Skept</span>
            </div>
            <p className="mt-2 text-sm text-[var(--muted)]">
              We challenge your blind loyalty towards AIs.
            </p>
          </div>
          <div>
            <div className="text-xs font-semibold uppercase tracking-wider text-[var(--muted)]">
              Explore
            </div>
            <ul className="mt-3 space-y-2 text-sm">
              <li>
                <Link href="/chat" className="text-[var(--muted)] hover:text-[var(--text)]">
                  Product
                </Link>
              </li>
              <li>
                <Link href="/models" className="text-[var(--muted)] hover:text-[var(--text)]">
                  Models
                </Link>
              </li>
              <li>
                <Link href="/pricing" className="text-[var(--muted)] hover:text-[var(--text)]">
                  Pricing
                </Link>
              </li>
              <li>
                <Link href="/faq" className="text-[var(--muted)] hover:text-[var(--text)]">
                  FAQ
                </Link>
              </li>
            </ul>
          </div>
          <div>
            <div className="text-xs font-semibold uppercase tracking-wider text-[var(--muted)]">
              Account
            </div>
            <ul className="mt-3 space-y-2 text-sm">
              <li>
                <Link href="/login" className="text-[var(--muted)] hover:text-[var(--text)]">
                  Sign in
                </Link>
              </li>
              <li>
                <Link href="/login" className="text-[var(--muted)] hover:text-[var(--text)]">
                  Get started
                </Link>
              </li>
            </ul>
            <p className="mt-4 text-xs text-[var(--muted)]">
              Pricing and performance figures are provisional or illustrative unless labeled otherwise.
            </p>
          </div>
        </div>
        <div className="mt-8 border-t border-[var(--border)] pt-4 text-xs text-[var(--muted)]">
          &copy; Skept. All rights reserved.
        </div>
      </div>
    </footer>
  );
}