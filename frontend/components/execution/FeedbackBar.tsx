"use client";

import { useState } from "react";
import Card from "@/components/ui/Card";
import Button from "@/components/ui/Button";
import { api } from "@/lib/api";

export interface FeedbackBarProps {
  executionId: number;
  status?: string | null;
  onSubmitted?: () => void;
  className?: string;
}

export default function FeedbackBar({
  executionId,
  status,
  onSubmitted,
  className,
}: FeedbackBarProps) {
  const statusUpper = String(status || "").toUpperCase();
  if (statusUpper !== "COMPLETED") return null;

  const [rating, setRating] = useState<number | null>(null);
  const [accepted, setAccepted] = useState<boolean | null>(null);
  const [regenerated, setRegenerated] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState(false);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.post("/feedback", {
        execution_id: executionId,
        rating,
        accepted,
        regenerated,
      });
      setSubmitted(true);
      onSubmitted?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Feedback failed");
    } finally {
      setBusy(false);
    }
  };

  if (submitted) {
    return (
      <Card className={className} data-testid="feedback-bar">
        <p data-testid="feedback-thanks" className="text-sm font-medium text-[var(--success)]">
          Thank you for your feedback!
        </p>
      </Card>
    );
  }

  const canSubmit = rating !== null || accepted !== null;

  return (
    <Card className={className} data-testid="feedback-bar">
      <div className="space-y-3">
        <div className="text-sm font-semibold">Feedback</div>
        <div className="flex flex-wrap gap-2">
          {[1, 2, 3, 4, 5].map((n) => (
            <button
              key={n}
              type="button"
              data-testid={`star-${n}`}
              aria-label={`Rate ${n} stars`}
              onClick={() => setRating(n)}
              className={`rounded-full border px-3 py-1 text-sm ${
                rating === n
                  ? "border-[var(--accent)] bg-[var(--accent-subtle)] text-[var(--accent-text)]"
                  : "border-[var(--border)] text-[var(--text-secondary)]"
              }`}
            >
              {n}★
            </button>
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            size="sm"
            variant={accepted === true ? "primary" : "secondary"}
            data-testid="feedback-accept"
            onClick={() => setAccepted(true)}
          >
            Accept
          </Button>
          <Button
            size="sm"
            variant={accepted === false ? "danger" : "secondary"}
            data-testid="feedback-reject"
            onClick={() => setAccepted(false)}
          >
            Reject
          </Button>
        </div>
        <label className="flex items-center gap-2 text-sm text-[var(--text-secondary)]">
          <input
            type="checkbox"
            data-testid="feedback-regenerated"
            checked={regenerated}
            onChange={(e) => setRegenerated(e.target.checked)}
          />
          Regenerated
        </label>
        {error && (
          <p role="alert" data-testid="feedback-error" className="text-xs text-red-600 dark:text-red-400">
            {error}
          </p>
        )}
        <Button
          size="sm"
          data-testid="feedback-submit"
          onClick={submit}
          disabled={busy || !canSubmit}
        >
          {busy ? "Submitting..." : "Submit feedback"}
        </Button>
      </div>
    </Card>
  );
}

export { FeedbackBar };