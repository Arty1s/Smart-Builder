"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import Button from "@/components/ui/Button";
import Input from "@/components/ui/Input";
import Link from "next/link";
import Mascot from "@/components/chat/Mascot";
import Logo from "@/components/brand/Logo";
import { CheckCircle2, Eye, EyeOff } from "lucide-react";

export default function LoginPage() {
  const { login, register, user, loading } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [mode, setMode] = useState<"login" | "register">("login");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [showPassword, setShowPassword] = useState(false);

  // /login?mode=register opens the sign-up form (landing-page CTAs).
  useEffect(() => {
    try {
      const m = new URLSearchParams(window.location.search).get("mode");
      if (m === "register") setMode("register");
    } catch {}
  }, []);

  // Already signed in (e.g. local auto-session): never show the form.
  useEffect(() => {
    if (!loading && user) router.replace("/chat");
  }, [loading, user, router]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      if (mode === "login") await login(email, password);
      else await register(email, password, name);
      router.push("/chat");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="grid min-h-screen bg-[var(--bg)] text-[var(--text)] lg:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)]">
      <main className="flex flex-col px-6 py-6 sm:px-10">
        <div className="flex items-center justify-between">
          <Link href="/" aria-label="Skept home" className="rounded-lg"><Logo size={32} /></Link>
        </div>
        <div className="mx-auto flex w-full max-w-[400px] flex-1 flex-col justify-center py-12 animate-fade-up">
          <h1 className="text-[30px] font-semibold leading-tight">
            {mode === "login" ? "Welcome back" : "Create your account"}
          </h1>
          <p className="mt-2 text-[15px] text-[var(--text-secondary)]">
            {mode === "login"
              ? "Sign in to pick up where you left off."
              : "Stop guessing which AI to use. Start with the right one."}
          </p>
          <form onSubmit={submit} className="mt-8 space-y-4">
            {mode === "register" && (
              <Field label="Full name" htmlFor="name">
                <Input
                  id="name"
                  placeholder="Ada Lovelace"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  autoComplete="name"
                  className="h-11"
                />
              </Field>
            )}
            <Field label="Email" htmlFor="email">
              <Input
                id="email"
                type="email"
                placeholder="you@company.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                autoComplete="email"
                className="h-11"
              />
            </Field>
            <Field label="Password" htmlFor="password">
              <div className="relative">
                <Input
                  id="password"
                  type={showPassword ? "text" : "password"}
                  placeholder={mode === "login" ? "Your password" : "At least 6 characters"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  autoComplete={mode === "login" ? "current-password" : "new-password"}
                  className="h-11 pr-11"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-1.5 text-[var(--muted)] hover:text-[var(--text)]"
                >
                  {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </Field>
            {error && (
              <p role="alert" className="rounded-[10px] border border-red-500/40 bg-red-500/10 px-3 py-2 text-sm text-red-500">
                {error}
              </p>
            )}
            <Button type="submit" className="h-11 w-full text-[15px]" disabled={submitting}>
              {submitting
                ? "Please wait…"
                : mode === "login"
                ? "Sign in"
                : "Create account"}
            </Button>
          </form>
          <p className="mt-6 text-center text-sm text-[var(--text-secondary)]">
            {mode === "login" ? "New to Skept? " : "Already have an account? "}
            <button
              type="button"
              className="font-medium text-[var(--accent-text)] hover:underline"
              onClick={() => {
                setMode(mode === "login" ? "register" : "login");
                setError("");
              }}
            >
              {mode === "login" ? "Create an account" : "Sign in"}
            </button>
          </p>
          <p className="mt-8 text-center text-[13px] leading-relaxed text-[var(--muted)]">
            {mode === "register" ? (
              <>
                By creating an account you accept the{" "}
                <Link href="/terms" className="underline hover:text-[var(--text)]">terms</Link> and confirm you&apos;ve read the{" "}
                <Link href="/privacy" className="underline hover:text-[var(--text)]">privacy policy</Link>.
              </>
            ) : (
              <>
                Forgot your password or locked out?{" "}
                <Link href="/contact?topic=account" className="underline hover:text-[var(--text)]">Contact us</Link>.
              </>
            )}
          </p>
        </div>
      </main>
      <aside className="relative hidden overflow-hidden border-l border-[var(--border)] bg-[#060a14] lg:block" aria-hidden="true">
        <div className="absolute inset-0 bg-[radial-gradient(60%_50%_at_50%_40%,rgba(47,107,255,0.28),transparent_70%)]" />
        <div className="absolute inset-0 grid-fade opacity-40" />
        <div className="relative flex h-full flex-col items-center justify-center px-12 text-center text-white">
          <div className="relative">
            <div className="absolute bottom-2 left-1/2 h-10 w-64 -translate-x-1/2 rounded-[50%] border border-[#2f6bff]/50 bg-[#2f6bff]/15 shadow-[0_0_60px_10px_rgba(47,107,255,0.25)]" />
            <div className="relative animate-float pb-5"><Mascot size={360} alt="" priority /></div>
          </div>
          <h2 className="mt-6 max-w-md text-[28px] font-semibold leading-tight tracking-tight">
            We challenge your <span className="text-[#79a1ff]">blind loyalty</span> towards AIs.
          </h2>
          <ul className="mt-6 space-y-2.5 text-left text-[14px] text-[#aab3c8]">
            {["The right model for each task, picked automatically", "Single model, agent teams or multi-model, as needed", "A receipt for every run: models, cost and checks"].map((t) => (
              <li key={t} className="flex items-center gap-2.5">
                <CheckCircle2 size={16} className="shrink-0 text-[#4b80ff]" /> {t}
              </li>
            ))}
          </ul>
        </div>
      </aside>
    </div>
  );
}
function Field({ label, htmlFor, children }: { label: string; htmlFor: string; children: React.ReactNode }) {
  return (
    <div>
      <label htmlFor={htmlFor} className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">
        {label}
      </label>
      {children}
    </div>
  );
}
