"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import AuthCard, { FormError } from "@/components/site/AuthCard";
import { confirmEmailVerification } from "@/lib/api";

export default function VerifyEmailPage() {
  const [token, setToken] = useState<string | null>(null);
  const [state, setState] = useState<"idle" | "saving" | "done" | "expired" | "error">("idle");
  const started = useRef(false);

  // The token sits after "#", so it never reaches server or proxy logs.
  useEffect(() => {
    const read = () => setToken(new URLSearchParams(window.location.hash.slice(1)).get("token") || "");
    read();
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, []);

  useEffect(() => {
    if (token === null || started.current) return;
    if (!token) return;
    started.current = true;
    setState("saving");
    confirmEmailVerification(token)
      .then(() => setState("done"))
      .catch((err) => {
        const status = (err as { status?: number })?.status;
        setState(status === 400 ? "expired" : "error");
      });
  }, [token]);

  if (token === null) return null;
  if (state === "saving") {
    return (
      <AuthCard title="Verifying your email">
        <p role="status" className="text-[15px] leading-relaxed text-[var(--text-secondary)]">
          One moment…
        </p>
      </AuthCard>
    );
  }
  if (state === "done") {
    return (
      <AuthCard title="Email verified">
        <p role="status" className="text-[15px] leading-relaxed text-[var(--text-secondary)]">
          Your address is confirmed.{" "}
          <Link href="/chat" className="font-medium text-[var(--accent-text)] hover:underline">Open Skept</Link>.
        </p>
      </AuthCard>
    );
  }
  if (state === "expired" || !token) {
    return (
      <AuthCard title="This link doesn't work">
        <p role="alert" className="text-[15px] leading-relaxed text-[var(--text-secondary)]">
          It may have expired, been used already or been cut off. Sign in and request a new verification email in
          Settings.
        </p>
      </AuthCard>
    );
  }
  return (
    <AuthCard title="Couldn't verify your email">
      <FormError>Check your connection and try the link again.</FormError>
    </AuthCard>
  );
}
