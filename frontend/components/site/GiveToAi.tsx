"use client";

import { useState } from "react";
import { Check, Copy } from "lucide-react";

/** Hands the guide to the visitor's own assistant: copy the text, or open a chat that links to it. */
export default function GiveToAi({ guideUrl, markdown }: { guideUrl: string; markdown: string }) {
  const [copied, setCopied] = useState<"" | "yes" | "failed">("");
  const ask = encodeURIComponent(`Read ${guideUrl} and use it as the source of truth to help me use Skept. Start by asking what I want to do.`);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(markdown);
      setCopied("yes");
    } catch {
      setCopied("failed");
    }
    setTimeout(() => setCopied(""), 2500);
  };

  return (
    <section className="sx-blue sx-ai" aria-labelledby="give-to-ai">
      <div>
        <h2 id="give-to-ai" className="sx-h3">Rather ask your own AI?</h2>
        <p>Give it this guide and it can answer questions about Skept without guessing.</p>
      </div>
      <div className="sx-ai-row">
        <button type="button" onClick={copy}>
          {copied === "yes" ? <Check size={16} /> : <Copy size={16} />}
          <span aria-live="polite">{copied === "yes" ? "Copied" : copied === "failed" ? "Couldn't copy" : "Copy the guide"}</span>
        </button>
        <a href={`https://claude.ai/new?q=${ask}`} target="_blank" rel="noopener noreferrer">Open in Claude</a>
        <a href={`https://chatgpt.com/?q=${ask}`} target="_blank" rel="noopener noreferrer">Open in ChatGPT</a>
        <a href="/guide.md">Plain text</a>
      </div>
    </section>
  );
}
