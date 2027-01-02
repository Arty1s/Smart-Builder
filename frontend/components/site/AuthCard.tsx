import React from "react";
import Link from "next/link";
import Logo from "@/components/brand/Logo";

/** Plain page around the password forms, matching the sign-in form. */
export default function AuthCard({ title, intro, children }: { title: string; intro?: string; children: React.ReactNode }) {
  return (
    <main className="app flex min-h-screen flex-col bg-[var(--bg)] px-6 py-6 text-[var(--text)] sm:px-10">
      <Link href="/" aria-label="Skept home" className="self-start rounded-lg"><Logo size={32} /></Link>
      <div className="mx-auto flex w-full max-w-[400px] flex-1 flex-col justify-center py-12">
        <h1 className="text-[30px] font-semibold leading-tight">{title}</h1>
        {intro && <p className="mt-2 text-[15px] text-[var(--text-secondary)]">{intro}</p>}
        <div className="mt-8 space-y-4">{children}</div>
        <p className="mt-6 text-center text-sm">
          <Link href="/login" className="font-medium text-[var(--accent-text)] hover:underline">Back to sign in</Link>
        </p>
      </div>
    </main>
  );
}

export function FormError({ children }: { children: React.ReactNode }) {
  return (
    <p role="alert" className="rounded-[10px] border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-500">
      {children}
    </p>
  );
}
