"use client";

import { useId, useState } from "react";
import Link from "next/link";
import { publicApi, PublicApiError } from "@/lib/publicApi";

export default function NewsletterSignup() {
  const id = useId();
  const [email, setEmail] = useState("");
  const [website, setWebsite] = useState("");
  const [state, setState] = useState<"idle" | "sending" | "sent">("idle");
  const [error, setError] = useState("");

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (state === "sending") return;
    setError("");
    setState("sending");
    try {
      await publicApi.newsletterSignup({ email, website });
      setState("sent");
    } catch (err) {
      setState("idle");
      const status = err instanceof PublicApiError ? err.status : 0;
      setError(
        status === 429
          ? "Too many tries from here. Try again in an hour."
          : status === 422
            ? "Check your email address, then try again."
            : "That didn't go through. Check your connection and try again.",
      );
    }
  };

  return (
    <section className="sx-blue sx-news" aria-labelledby={`${id}-title`}>
      <div>
        <h2 className="sx-h3" id={`${id}-title`}>
          Get Skept news by email.
        </h2>
        <p>What&apos;s new in Skept, when there&apos;s something worth reading. Unsubscribe in one click.</p>
      </div>
      {state === "sent" ? (
        <p role="status" className="sx-news-done">
          Thanks. We&apos;ll email you a link to confirm your address before your first newsletter.
        </p>
      ) : (
        <form onSubmit={submit}>
          <div className="sx-news-row">
            <label htmlFor={`${id}-email`} className="sr-only">
              Your email
            </label>
            <input id={`${id}-email`} type="email" required maxLength={255} autoComplete="email" placeholder="you@example.com" value={email} onChange={(e) => setEmail(e.target.value)} />
            <button type="submit" disabled={state === "sending"}>
              Sign up
            </button>
          </div>
          <div className="sx-hp" aria-hidden="true">
            <label htmlFor={`${id}-website`}>Leave this empty</label>
            <input id={`${id}-website`} type="text" tabIndex={-1} autoComplete="off" value={website} onChange={(e) => setWebsite(e.target.value)} />
          </div>
          {error ? (
            <p role="alert" className="sx-news-fine">
              {error}
            </p>
          ) : (
            <p className="sx-news-fine">
              We only use your address for this. See the <Link href="/privacy">privacy policy</Link>.
            </p>
          )}
        </form>
      )}
    </section>
  );
}
