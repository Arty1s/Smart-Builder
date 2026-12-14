"use client";

import React, { useState } from "react";
import Card from "@/components/ui/Card";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { downloadArtifact } from "@/lib/api";
import type { Execution, ExecutionEvent } from "@/lib/types";

function payloadOf(ev: ExecutionEvent): Record<string, any> {
  return (ev.payload as Record<string, any>) || {};
}

function modelList(events: ExecutionEvent[]): string[] {
  const models = new Set<string>();
  for (const ev of events) {
    const p = payloadOf(ev);
    if (ev.event_type === "ROUTE_DECISION") {
      if (p.model_id) models.add(String(p.model_id));
      if (Array.isArray(p.candidates)) {
        for (const c of p.candidates) {
          if (c?.model_id) models.add(String(c.model_id));
        }
      }
    }
    if (ev.event_type.startsWith("agent:") && p.model_id) {
      models.add(String(p.model_id));
    }
  }
  return Array.from(models);
}

function agentsList(events: ExecutionEvent[]): string[] {
  const agents = new Set<string>();
  for (const ev of events) {
    const p = payloadOf(ev);
    if (ev.event_type.startsWith("agent:")) {
      if (p.role) agents.add(String(p.role));
      else if (p.agent) agents.add(String(p.agent));
    }
  }
  return Array.from(agents);
}

function taskClassification(events: ExecutionEvent[]): string | null {
  for (const ev of events) {
    if (ev.event_type.toUpperCase() === "ANALYSIS" || ev.event_type.toUpperCase() === "ANALYZED") {
      const p = payloadOf(ev);
      const category = p.task_category ?? p.category ?? p.task_type ?? p.intent;
      const complexity = p.complexity;
      const parts = [category, complexity].filter((x) => x != null && String(x).trim() !== "");
      if (parts.length) return parts.map(String).join(" · ");
    }
  }
  return null;
}

function escalationOccurred(events: ExecutionEvent[]): boolean {
  return events.some((ev) => {
    const t = ev.event_type.toLowerCase();
    const p = payloadOf(ev);
    return t.includes("escalat") || JSON.stringify(p).toLowerCase().includes("escalat");
  });
}

type EvidenceRow = { check: string; passed: boolean; message: string; source?: string };

function evidenceFrom(value: any): EvidenceRow[] {
  if (!value || !Array.isArray(value.evidence)) return [];
  return value.evidence.map((row: any, i: number) => ({
    check: String(row?.check ?? row?.name ?? `check ${i + 1}`),
    passed: Boolean(row?.passed),
    message: String(
      (Array.isArray(row?.reasons) ? row.reasons.join("; ") : row?.message ?? row?.detail ?? "") ||
        (row?.passed ? "passed" : "did not pass")
    ),
    source: row?.source ? String(row.source) : undefined,
  }));
}

function verificationOf(events: ExecutionEvent[]): { status: string; evidence: EvidenceRow[] } {
  let status = "UNVERIFIED";
  let evidence: EvidenceRow[] = [];
  for (const ev of events) {
    const p = payloadOf(ev);
    const candidate = p.verification || p.details?.verification || p.validation?.verification;
    if (candidate && typeof candidate === "object") {
      const raw = String(
        candidate.status ?? candidate.verification_status ?? p.validation?.status ?? ""
      ).toUpperCase();
      if (raw) status = raw;
      const rows = evidenceFrom(candidate);
      if (rows.length) evidence = rows;
    }
    if (p.details?.kind_evidence && Array.isArray(p.details.kind_evidence)) {
      const rows = evidenceFrom({ evidence: p.details.kind_evidence });
      if (rows.length) evidence = rows;
    }
    if (Array.isArray(p.evidence)) {
      const rows = evidenceFrom({ evidence: p.evidence });
      if (rows.length) evidence = rows;
    }
  }
  if (!evidence.length) {
    // Legacy events: a scalar status, no per-check evidence rows.
    for (const ev of [...events].reverse()) {
      const p = payloadOf(ev);
      const v = p.validation || p;
      const raw = String(v?.status ?? v?.verification_status ?? v?.quality ?? "").toUpperCase();
      if (raw.includes("PARTIAL")) { status = "PARTIALLY"; break; }
      if (raw.includes("UNVERIFIED")) { status = "UNVERIFIED"; break; }
      if (raw.includes("FAIL")) { status = "FAILED"; break; }
      if (raw.includes("VERIFIED") || raw === "VALID" || raw === "OK" || raw === "TRUE") {
        status = "VERIFIED"; break;
      }
    }
  }
  if (status.includes("PARTIAL")) status = "PARTIALLY";
  return { status, evidence };
}

function badgeVariant(status: string): "success" | "warning" | "danger" | "muted" {
  if (status === "VERIFIED") return "success";
  if (status === "PARTIALLY") return "warning";
  if (status === "FAILED") return "danger";
  return "muted";
}

function durationFrom(events: ExecutionEvent[]): string {
  for (const ev of [...events].reverse()) {
    const p = payloadOf(ev);
    if (typeof p.duration_s === "number") return `${p.duration_s}s`;
    if (typeof p.duration === "number") return `${p.duration}s`;
  }
  if (events.length >= 2) {
    const first = events[0]?.created_at;
    const last = events[events.length - 1]?.created_at;
    if (first && last) {
      const d = (new Date(last).getTime() - new Date(first).getTime()) / 1000;
      if (Number.isFinite(d) && d >= 0) return `${d.toFixed(1)}s`;
    }
  }
  return "Not available";
}

function costFrom(execution: Execution, events: ExecutionEvent[]): string {
  if (typeof execution.total_cost === "number") return `$${execution.total_cost.toFixed(4)}`;
  for (const ev of [...events].reverse()) {
    const p = payloadOf(ev);
    if (typeof p.total_cost_usd === "number") return `$${p.total_cost_usd.toFixed(4)}`;
    if (typeof p.total_cost === "number") return `$${p.total_cost.toFixed(4)}`;
  }
  return "Not available";
}

type Handoff = { task: string; upstream: string[]; artifacts: string[] };

function handoffsOf(events: ExecutionEvent[]): Handoff[] {
  const rows: Handoff[] = [];
  for (const ev of events) {
    const p = payloadOf(ev);
    const source = p.upstream_outputs || p.handoff?.upstream_outputs;
    if (!source || typeof source !== "object" || Array.isArray(source)) continue;
    const upstream = Object.keys(source);
    const shared = p.shared_artifacts || p.handoff?.shared_artifacts;
    const artifacts = Array.isArray(shared?.keys) ? shared.keys.map(String) : [];
    rows.push({
      task: String(p.task_id ?? p.role ?? ev.event_type),
      upstream,
      artifacts,
    });
  }
  return rows;
}

function skipsOf(events: ExecutionEvent[]): Array<{ task: string; reason: string; when?: string }> {
  return events
    .filter((ev) => /task_skipped|routing_skipped/i.test(ev.event_type))
    .map((ev) => {
      const p = payloadOf(ev);
      return {
        task: String(p.task_id ?? p.role ?? "task"),
        reason: String(p.reason ?? "not stated"),
        when: p.when ? String(p.when) : undefined,
      };
    });
}

function replansOf(events: ExecutionEvent[]): Array<{ task: string; reason: string; type: string }> {
  return events
    .filter((ev) => /replan/i.test(ev.event_type))
    .map((ev) => {
      const p = payloadOf(ev);
      return {
        type: ev.event_type,
        task: String(p.task_id ?? "task"),
        reason: String(p.reason ?? p.cause ?? "not stated"),
      };
    });
}

function partialOutputsOf(events: ExecutionEvent[]): string[] {
  const keys = new Set<string>();
  for (const ev of events) {
    const p = payloadOf(ev);
    const partial = p.partial_outputs || p.result?.partial_outputs;
    if (partial && typeof partial === "object" && !Array.isArray(partial)) {
      Object.keys(partial).forEach((k) => keys.add(k));
    }
    const artifacts = p.artifacts || p.result?.artifacts;
    if (artifacts && typeof artifacts === "object" && !Array.isArray(artifacts)) {
      Object.keys(artifacts).filter((k) => k.startsWith("partial:")).forEach((k) => keys.add(k));
    }
  }
  return Array.from(keys);
}

import TaskChips from "@/components/execution/TaskChips";

export default function RoutingTransparency({
  execution,
  events,
  artifacts = [],
  tasks = [],
}: {
  execution: Execution;
  events: ExecutionEvent[];
  artifacts?: Array<{ id: number; name?: string | null; content_type?: string | null }>;
  tasks?: any[];
}) {
  const [expanded, setExpanded] = useState(false);
  const models = modelList(events);
  const agents = agentsList(events);
  const multiAgent = agents.length >= 2;
  const escalated = escalationOccurred(events);
  const verification = verificationOf(events);
  const routeEvent = [...events].reverse().find((e) => e.event_type === "ROUTE_DECISION");
  const routePayload: any = routeEvent?.payload || {};
  const rationale =
    (typeof routePayload.rationale === "string" && routePayload.rationale.trim()) ||
    (typeof execution.routing_explanation === "string" && execution.routing_explanation.trim()) ||
    "Not available";
  const classification = taskClassification(events);
  const limitations = execution.error || "None reported";
  const handoffRows = handoffsOf(events);
  const observedTasks = events
    .filter((ev) => /task_completed/i.test(ev.event_type))
    .map((ev) => String(payloadOf(ev).task_id ?? payloadOf(ev).role ?? "task"));
  const skipRows = skipsOf(events);
  const replanRows = replansOf(events);
  const partialRows = partialOutputsOf(events);
  const visibleReplans = replanRows.slice(-5);

  const contentId = `routing-details-${execution.id}`;

  return (
    <Card className="space-y-2 text-sm">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="font-semibold">What happened</span>
          <Badge variant={badgeVariant(verification.status)}>{verification.status}</Badge>
        </div>
        <span className="text-xs text-[var(--muted)]">{execution.status}</span>
      </div>
      {Array.isArray(tasks) && tasks.length > 0 ? <TaskChips tasks={tasks} /> : null}
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        aria-expanded={expanded}
        aria-controls={contentId}
        className="w-full flex items-center justify-between text-left text-[var(--muted)] text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)] rounded"
      >
        <span>Routing transparency — step-by-step detail</span>
        <span>{expanded ? "Hide" : "Show"}</span>
      </button>

      {expanded && (
        <div id={contentId} className="space-y-3 pt-2 border-t border-[var(--border)]">
          <div className="space-y-1">
            <div>
              <span className="text-[var(--muted)]">In plain language: </span>
              {execution.status === "FAILED"
                ? "This run stopped after an error; work completed before it is preserved below."
                : execution.status === "COMPLETED"
                  ? "The work finished. Check the verification evidence before relying on the result."
                  : `The run is ${String(execution.status).toLowerCase()}.`}
            </div>
            <div>
              <span className="text-[var(--muted)]">Task classification: </span>
              {classification || "Not available"}
            </div>
            <div>
              <span className="text-[var(--muted)]">Models used: </span>
              {models.length ? models.join(", ") : "Not available"}
            </div>
            <div>
              <span className="text-[var(--muted)]">Why selected: </span>
              {rationale}
            </div>
            {multiAgent && (
              <div>
                <span className="text-[var(--muted)]">Collaboration stages: </span>
                {agents.join(" → ")}
              </div>
            )}
            <div>
              <span className="text-[var(--muted)]">Escalation occurred: </span>
              {escalated ? "Yes" : "No"}
            </div>
            <div>
              <span className="text-[var(--muted)]">Verification status: </span>
              <Badge variant={badgeVariant(verification.status)}>{verification.status}</Badge>
            </div>
            <div>
              <span className="text-[var(--muted)]">Progress: </span>
              {execution.status}
            </div>
            <div>
              <span className="text-[var(--muted)]">Duration: </span>
              {durationFrom(events)}
            </div>
            <div>
              <span className="text-[var(--muted)]">Cost: </span>
              {costFrom(execution, events)}
            </div>
            <div>
              <span className="text-[var(--muted)]">Limitations: </span>
              {limitations}
            </div>
          </div>

          <div>
            <div className="font-medium mb-1">Verification evidence</div>
            {verification.evidence.length === 0 ? (
              <p className="text-xs text-[var(--muted)]">
                No per-check evidence was emitted for this execution. The status above is the
                strongest claim available.
              </p>
            ) : (
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-left text-[var(--muted)] border-b border-[var(--border)]">
                    <th className="py-1">Check</th><th className="py-1">Result</th><th className="py-1">Message</th>
                  </tr>
                </thead>
                <tbody>
                  {verification.evidence.map((row, i) => (
                    <tr key={`${row.check}-${i}`} className="border-b border-[var(--border)] align-top">
                      <td className="py-1">
                        {row.check}
                        {row.source && <span className="text-[var(--muted)]"> ({row.source})</span>}
                      </td>
                      <td className="py-1">
                        <Badge variant={row.passed ? "success" : "danger"}>
                          {row.passed ? "Pass" : "Fail"}
                        </Badge>
                      </td>
                      <td className="py-1 text-[var(--muted)]">{row.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          <div>
            <div className="font-medium mb-1">Agent handoffs</div>
            {handoffRows.length === 0 ? (
              <div className="text-xs text-[var(--muted)] space-y-1">
                <p>
                  Handoff payloads are passed inside agent task inputs. This execution did not emit
                  an upstream mapping as an event, so which task received which output cannot be
                  shown.
                </p>
                {observedTasks.length > 0 && (
                  <p>Observed completion order: {observedTasks.join(" → ")}.</p>
                )}
              </div>
            ) : (
              <ul className="text-xs space-y-1">
                {handoffRows.map((h, i) => (
                  <li key={`${h.task}-${i}`}>
                    <strong>{h.task}</strong> received upstream work from: {h.upstream.join(", ") || "none"}.
                    {h.artifacts.length > 0 && (
                      <span className="text-[var(--muted)]"> Shared artifacts: {h.artifacts.join(", ")}.</span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div>
            <div className="font-medium mb-1">Conditional tasks that were skipped</div>
            {skipRows.length === 0 ? (
              <p className="text-xs text-[var(--muted)]">None.</p>
            ) : (
              <ul className="text-xs space-y-1">
                {skipRows.map((s, i) => (
                  <li key={`${s.task}-${i}`}>
                    {s.task}: {s.reason}
                    {s.when ? <span className="text-[var(--muted)]"> (condition: {s.when})</span> : null}
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div>
            <div className="font-medium mb-1">Plan revisions</div>
            {replanRows.length === 0 ? (
              <p className="text-xs text-[var(--muted)]">None.</p>
            ) : (
              <>
                <ul className="text-xs space-y-1">
                  {visibleReplans.map((r, i) => (
                    <li key={`${r.type}-${i}`}>
                      {r.type}: {r.task} — {r.reason}
                    </li>
                  ))}
                </ul>
                {replanRows.length > visibleReplans.length && (
                  <p className="text-xs text-[var(--muted)] mt-1">
                    {replanRows.length - visibleReplans.length} earlier replan events hidden.
                  </p>
                )}
              </>
            )}
          </div>

          {(execution.status === "FAILED" || partialRows.length > 0) && (
            <div>
              <div className="font-medium mb-1">Partial outputs</div>
              {partialRows.length === 0 ? (
                <p className="text-xs text-[var(--muted)]">
                  The run failed before any completed output was preserved.
                </p>
              ) : (
                <p className="text-xs text-[var(--muted)]">
                  Work completed before the failure was preserved: {partialRows.join(", ")}.
                </p>
              )}
            </div>
          )}

          <div>
            <div className="font-medium mb-1">Artifacts</div>
            {artifacts.length === 0 && partialRows.length === 0 ? (
              <p className="text-xs text-[var(--muted)]">No artifacts were produced.</p>
            ) : (
              <div className="space-y-1">
                {artifacts.map((a) => (
                  <div key={a.id} className="flex items-center justify-between gap-2 text-xs">
                    <span className="truncate">{a.name || `Artifact #${a.id}`}</span>
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => downloadArtifact(a.id, a.name || `artifact-${a.id}`)}
                    >
                      Download
                    </Button>
                  </div>
                ))}
                {partialRows.length > 0 && (
                  <p className="text-xs text-[var(--muted)]">
                    Preserved outputs: {partialRows.join(", ")}
                  </p>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </Card>
  );
}
