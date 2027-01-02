"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { publicApi, PublicApiError, type ContactTopic } from "@/lib/publicApi";

export const TOPICS: { value: ContactTopic; label: string }[] = [
  { value: "question", label: "A question" },
  { value: "account", label: "My account" },
  { value: "bug", label: "Something's broken" },
  { value: "privacy", label: "Privacy or my data" },
  { value: "business", label: "Working together" },
];

export default function ContactForm() {
  const [topic, setTopic] = useState<ContactTopic>("question");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState("");
  const [website, setWebsite] = useState("");
  const [state, setState] = useState<"idle" | "sending" | "sent">("idle");
  const [error, setError] = useState("");

  // /contact?topic=privacy preselects a topic (links from login and legal pages).
  useEffect(() => {
    const query = new URLSearchParams(window.location.search);
    const t = query.get("topic");
    // "Report it" on a shared page brings its link along.
    const shared = query.get("shared");
    if (shared && /^[\w-]+$/.test(shared)) setMessage(`Shared page: ${window.location.origin}/s/${shared}\n\nWhat's wrong with it: `);
    if (TOPICS.some((x) => x.value === t)) setTopic(t as ContactTopic);
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (state === "sending") return;
    if (message.trim().length < 10) {
      setError("Add a little more detail so we can help.");
      return;
    }
    setError("");
    setState("sending");
    try {
      await publicApi.contact({ name, email, topic, message, website });
      setState("sent");
    } catch (err) {
      setState("idle");
      const status = err instanceof PublicApiError ? err.status : 0;
      setError(
        status === 429
          ? "You've sent several messages already. Try again in an hour."
          : status === 422
            ? "Check your email address and message, then send again."
            : "Your message wasn't sent. Check your connection and try again.",
      );
    }
  };

  if (state === "sent") {
    return (
      <div className="sx-paper sx-form sx-sent" role="status">
        <h2 className="sx-h3">Message sent.</h2>
        <p className="mt-3 text-[16px] leading-relaxed text-[#44506a]">
          We&apos;ll reply to {email}. If you spot a mistake in the address, send the message again.
        </p>
      </div>
    );
  }

  return (
    <form className="sx-paper sx-form" onSubmit={submit}>
      <fieldset>
        <legend>What is it about?</legend>
        <div className="sx-topics">
          {TOPICS.map((t) => (
            <label key={t.value}>
              <input type="radio" name="topic" value={t.value} checked={topic === t.value} onChange={() => setTopic(t.value)} />
              <span>{t.label}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <div className="sx-field">
        <label htmlFor="contact-email">Your email</label>
        <input id="contact-email" type="email" required maxLength={255} autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
      </div>
      <div className="sx-field">
        <label htmlFor="contact-name">Your name (optional)</label>
        <input id="contact-name" type="text" maxLength={120} autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />
      </div>
      <div className="sx-field">
        <label htmlFor="contact-message">Message</label>
        <textarea id="contact-message" required maxLength={5000} value={message} onChange={(e) => setMessage(e.target.value)} />
      </div>
      <div className="sx-hp" aria-hidden="true">
        <label htmlFor="contact-website">Leave this empty</label>
        <input id="contact-website" type="text" tabIndex={-1} autoComplete="off" value={website} onChange={(e) => setWebsite(e.target.value)} />
      </div>
      {error && (
        <p role="alert" className="sx-form-err">
          {error}
        </p>
      )}
      <button type="submit" disabled={state === "sending"}>
        {state === "sending" ? "Sending…" : "Send message"}
      </button>
      <p className="sx-form-fine">
        We use these details to reply to you. Don&apos;t include passwords or API keys. See the{" "}
        <Link href="/privacy">privacy policy</Link>.
      </p>
    </form>
  );
}
