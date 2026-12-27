"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import AuthCard, { FormError } from "@/components/site/AuthCard";
import Button from "@/components/ui/Button";
import Input from "@/components/ui/Input";
import { ApiError, resetPassword } from "@/lib/api";

export default function ResetPasswordPage() {
  const [token, setToken] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [state, setState] = useState<"idle" | "saving" | "done" | "expired">("idle");
  const [error, setError] = useState("");

  // The token comes after "#", so it never reaches a server log.
  useEffect(() => {
    const read = () => setToken(new URLSearchParams(window.location.hash.slice(1)).get("token") || "");
    read();
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (password !== again) {
      setError("The two passwords don't match.");
      return;
    }
    setError("");
    setState("saving");
    try {
      await resetPassword(token || "", password);
      setState("done");
    } catch (err) {
      if (err instanceof ApiError && err.status === 400) {
        setState("expired");
        return;
      }
      setState("idle");
      setError("Your password wasn't changed. Check your connection and try again.");
    }
  };

  if (token === null) return null;
  if (state === "done") {
    return (
      <AuthCard title="Password changed">
        <p role="status" className="text-[15px] leading-relaxed text-[var(--text-secondary)]">
          Sign in with your new password. You&apos;ve been signed out everywhere else.
        </p>
      </AuthCard>
    );
  }
  if (state === "expired" || !token) {
    return (
      <AuthCard title="This link doesn't work">
        <p role="alert" className="text-[15px] leading-relaxed text-[var(--text-secondary)]">
          It may have expired, been used already or been cut off.{" "}
          <Link href="/forgot-password" className="font-medium text-[var(--accent-text)] hover:underline">Ask for a new link</Link>.
        </p>
      </AuthCard>
    );
  }
  return (
    <AuthCard title="Choose a new password" intro="Use at least 6 characters.">
      <form onSubmit={submit} className="space-y-4">
        <div>
          <label htmlFor="password" className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">New password</label>
          <Input id="password" type="password" required minLength={6} maxLength={256} autoComplete="new-password" className="h-11"
            value={password} onChange={(e) => setPassword(e.target.value)} />
        </div>
        <div>
          <label htmlFor="again" className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">New password again</label>
          <Input id="again" type="password" required autoComplete="new-password" className="h-11"
            value={again} onChange={(e) => setAgain(e.target.value)} />
        </div>
        {error && <FormError>{error}</FormError>}
        <Button type="submit" className="h-11 w-full text-[15px]" disabled={state === "saving"}>
          {state === "saving" ? "Please wait…" : "Change password"}
        </Button>
      </form>
    </AuthCard>
  );
}
