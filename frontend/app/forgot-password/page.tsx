"use client";

import { useState } from "react";
import AuthCard, { FormError } from "@/components/site/AuthCard";
import Button from "@/components/ui/Button";
import Input from "@/components/ui/Input";
import { ApiError, requestPasswordReset } from "@/lib/api";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [state, setState] = useState<"idle" | "sending" | "emailed" | "queued">("idle");
  const [error, setError] = useState("");

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setState("sending");
    try {
      const res = await requestPasswordReset(email.trim());
      setState(res.email_enabled ? "emailed" : "queued");
    } catch (err) {
      setState("idle");
      setError(
        err instanceof ApiError && err.status === 429
          ? "Too many tries. Wait a minute and try again."
          : "Your request wasn't sent. Check the address and your connection, then try again.",
      );
    }
  };

  if (state === "emailed" || state === "queued") {
    return (
      <AuthCard title={state === "emailed" ? "Check your email" : "Request received"}>
        <p role="status" className="text-[15px] leading-relaxed text-[var(--text-secondary)]">
          {state === "emailed"
            ? `If ${email} has a Skept account, we've sent it a link to choose a new password. The link works once and expires in an hour. Look in spam if you don't see it.`
            : `If ${email} has a Skept account, someone from our team will email it a link to choose a new password. We do this by hand for now, so it won't arrive straight away.`}
        </p>
      </AuthCard>
    );
  }
  return (
    <AuthCard title="Reset your password" intro="Enter the email address you signed up with.">
      <form onSubmit={submit} className="space-y-4">
        <div>
          <label htmlFor="email" className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]">Email</label>
          <Input id="email" type="email" required autoComplete="email" placeholder="you@company.com" className="h-11"
            value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        {error && <FormError>{error}</FormError>}
        <Button type="submit" className="h-11 w-full text-[15px]" disabled={state === "sending"}>
          {state === "sending" ? "Please wait…" : "Send me a link"}
        </Button>
      </form>
    </AuthCard>
  );
}
