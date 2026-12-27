"use client";

import { useState } from "react";
import { publicApi, PublicApiError } from "@/lib/publicApi";

const COPY = {
  confirm: { title: "Confirm your address.", text: "One click and you're on the list.", button: "Yes, sign me up", done: "You're signed up. Thanks for reading." },
  unsubscribe: { title: "Leave the newsletter?", text: "You won't get another one after this.", button: "Unsubscribe", done: "You're unsubscribed. No more newsletters from us." },
};

/**
 * What a link in one of our emails opens. It asks for a click, because mail
 * scanners open links by themselves.
 */
export default function NewsletterLink({ action, token }: { action: keyof typeof COPY; token: string }) {
  const [state, setState] = useState<"idle" | "busy" | "done">("idle");
  const [error, setError] = useState("");
  const copy = COPY[action];

  const go = async () => {
    setState("busy");
    setError("");
    try {
      await (action === "confirm" ? publicApi.newsletterConfirm(token) : publicApi.newsletterUnsubscribe(token));
      setState("done");
    } catch (err) {
      setState("idle");
      setError(
        err instanceof PublicApiError && err.status === 404
          ? "This link is no longer valid. Use the one in our latest email."
          : "That didn't go through. Check your connection and try again.",
      );
    }
  };

  return (
    <div className="sx-paper sx-form sx-news-link">
      <h1 className="sx-h3">{state === "done" ? copy.done : copy.title}</h1>
      {state === "done" ? null : (
        <>
          <p className="mt-3 text-[16px] text-[#44506a]">{copy.text}</p>
          {error ? (
            <p role="alert" className="sx-form-err">
              {error}
            </p>
          ) : null}
          <button type="button" disabled={state === "busy"} onClick={go}>
            {copy.button}
          </button>
        </>
      )}
    </div>
  );
}
