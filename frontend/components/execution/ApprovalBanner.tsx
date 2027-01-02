"use client";

import { useState } from "react";
import Card from "@/components/ui/Card";
import Button from "@/components/ui/Button";
import type { ExecutionEvent } from "@/lib/types";
import { api } from "@/lib/api";

export interface ApprovalBannerProps {
  executionId: number;
  status?: string | null;
  events?: ExecutionEvent[];
  onResolved?: () => void;
  className?: string;
}

function isRevisionEvent(ev: ExecutionEvent): boolean {
  const t = (ev.event_type || "").toLowerCase();
  return t.includes("revision") || t.includes("approval") || t.includes("plan");
}

function payloadOf(ev: ExecutionEvent | null): Record<string, unknown> {
  const p = ev?.payload;
  return p && typeof p === "object" && !Array.isArray(p) ? (p as Record<string, unknown>) : {};
}

function isPendingRevision(ev: ExecutionEvent, status: string): boolean {
  const p = payloadOf(ev);
  if (p.pending === true) return true;
  if (typeof p.status === "string" && /pending/i.test(p.status)) return true;
  if (typeof p.approved === "boolean") return false;
  if (p.changes || p.pending_changes || p.items) return true;
  return status === "AWAITING_APPROVAL";
}

function formatCost(v: unknown): string | null {
  if (typeof v === "number" && Number.isFinite(v)) return v.toFixed(4);
  if (typeof v === "string" && v.trim()) return v;
  return null;
}

function changeLabel(c: unknown): string {
  if (typeof c === "string") return c;
  if (c && typeof c === "object") {
    const o = c as Record<string, unknown>;
    return String(o.description ?? o.summary ?? o.change ?? o.name ?? o.title ?? JSON.stringify(c));
  }
  return String(c);
}

export default function ApprovalBanner({
  executionId,
  status,
  events = [],
  onResolved,
  className,
}: ApprovalBannerProps) {
  const statusUpper = String(status || "").toUpperCase();
  const revisionCandidates = events.filter(isRevisionEvent);
  const pendingEvent =
    [...revisionCandidates].reverse().find((ev) => isPendingRevision(ev, statusUpper)) ||
    (statusUpper === "AWAITING_APPROVAL" ? revisionCandidates[revisionCandidates.length - 1] ?? null : null);

  const show =
    statusUpper === "AWAITING_APPROVAL" || pendingEvent !== null;

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!show) return null;

  const p = payloadOf(pendingEvent);
  const summary = (p.summary ?? p.revision_summary ?? p.reason ?? p.message ?? p.description) as
    | string
    | undefined;
  const costDelta = formatCost(
    p.cost_delta ?? p.cost_delta_usd ?? p.estimated_cost_delta ?? p.delta_cost ?? p.costDelta
  );
  const changesRaw = p.changes ?? p.pending_changes ?? p.items ?? p.pendingChanges;
  const changes = Array.isArray(changesRaw) ? changesRaw : [];

  const decide = async (approved: boolean) => {
    setBusy(true);
    setError(null);
    try {
      await api.post(`/executions/${executionId}/approve`, { approved });
      onResolved?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Decision failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className={`border-[var(--warning-line)] bg-[var(--warning-bg)] ${className || ""}`}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-sm font-semibold text-[var(--warning)]">
            Approval required
          </div>
          <p className="mt-1 text-sm text-[var(--text-secondary)]">
            {summary || "This execution paused and is waiting for your decision before continuing."}
          </p>
          {costDelta !== null && (
            <p className="mt-1 text-xs text-[var(--muted)]">
              Cost delta: {costDelta}
            </p>
          )}
          {changes.length > 0 && (
            <ul className="mt-2 space-y-1 text-sm text-[var(--text-secondary)] list-disc pl-5">
              {changes.map((c, i) => (
                <li key={i}>{changeLabel(c)}</li>
              ))}
            </ul>
          )}
          {error && (
            <p role="alert" className="mt-2 text-xs text-red-600 dark:text-red-400">
              {error}
            </p>
          )}
        </div>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" onClick={() => decide(true)} disabled={busy}>
          {busy ? "Working..." : "Approve"}
        </Button>
        <Button variant="danger" size="sm" onClick={() => decide(false)} disabled={busy}>
          {busy ? "Working..." : "Reject"}
        </Button>
      </div>
    </Card>
  );
}

export { ApprovalBanner };