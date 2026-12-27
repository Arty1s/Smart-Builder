"use client";

import { useCallback, useState } from "react";
import { usePathname } from "next/navigation";
import Button from "@/components/ui/Button";
import Dialog from "@/components/ui/Dialog";
import ErrorBanner from "@/components/ui/ErrorBanner";
import { reportProblem, type MyUsage } from "@/lib/myUsage";

const money = (v: number) => v.toLocaleString(undefined, { style: "currency", currency: "USD" });

/** Spending-limit notice, practice-run note and the "Report a problem" form. */
export default function UsageExtras({ usage }: { usage: MyUsage | null }) {
  const limit = usage?.limit;
  const over = limit?.state === "reached";
  return (
    <div className="space-y-3">
      {usage && limit?.cap_usd && (limit.state === "near" || over) ? (
        <div role="status" className={`rounded-xl border px-4 py-3 text-[13.5px] ${over ? "border-red-500/40 bg-red-500/5" : "border-amber-500/40 bg-amber-500/5"}`}>
          <strong className="font-semibold">{over ? "You have reached your spending limit." : `You have used ${Math.round((limit.used_pct || 0) * 100)}% of your spending limit.`}</strong>{" "}
          <span className="text-[var(--text-secondary)]">{money(usage.spend.total_cost_usd)} of {money(limit.cap_usd)} this month.</span>
        </div>
      ) : null}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-[var(--muted)]">
          {usage && usage.simulated_records > 0 ? "Some runs used a test model. They cost nothing and are not counted in spend or tokens." : ""}
        </p>
        <ReportProblem />
      </div>
    </div>
  );
}

function ReportProblem() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Dialog refocuses its first field when onClose changes, so keep it stable while typing.
  const close = useCallback(() => setOpen(false), []);

  const send = async () => {
    setBusy(true);
    setError(null);
    try {
      await reportProblem({ message: message.trim(), page: pathname || undefined });
      setSent(true);
      setMessage("");
    } catch (err: any) {
      setError(err?.message || "Could not send your report");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <Button size="sm" variant="secondary" onClick={() => { setSent(false); setError(null); setOpen(true); }}>Report a problem</Button>
      <Dialog
        open={open}
        onClose={close}
        title="Report a problem"
        footer={
          sent ? <Button onClick={close}>Done</Button> : (
            <>
              <Button variant="secondary" onClick={close}>Cancel</Button>
              <Button onClick={send} disabled={busy || message.trim().length < 5}>{busy ? "Sending" : "Send"}</Button>
            </>
          )
        }
      >
        {sent ? (
          <p>Thanks, the team has your report.</p>
        ) : (
          <>
            {error ? <ErrorBanner message={error} /> : null}
            <label htmlFor="problem-message" className="mb-1.5 block text-[13px] text-[var(--text-secondary)]">What went wrong, and what were you trying to do?</label>
            <textarea
              id="problem-message"
              rows={5}
              maxLength={4000}
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              className="w-full rounded-[10px] border border-[var(--border)] bg-[var(--panel)] px-3 py-2 text-[14px] focus:border-[var(--accent)] focus:outline-none focus:ring-4 focus:ring-[var(--accent-subtle)]"
            />
          </>
        )}
      </Dialog>
    </>
  );
}
