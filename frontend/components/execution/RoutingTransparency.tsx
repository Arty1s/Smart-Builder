"use client";

import React, { useState } from "react";
import Card from "@/components/ui/Card";
import type { Execution, ExecutionEvent } from "@/lib/types";

function modelList(events: ExecutionEvent[]): string[] {
  const models = new Set<string>();
  for (const ev of events) {
    const p: any = ev.payload || {};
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
    const p: any = ev.payload || {};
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
      const p: any = ev.payload || {};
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
    const p = ev.payload || {};
    return t.includes("escalat") || JSON.stringify(p).toLowerCase().includes("escalat");
  });
}

function verificationStatus(events: ExecutionEvent[]): { status: string } {
  for (const ev of [...events].reverse()) {
    const p: any = ev.payload || {};
    const v = p.validation || p;
    const raw = String(v?.status ?? v?.verification_status ?? v?.quality ?? "").toUpperCase();
    if (raw.includes("PARTIAL")) return { status: "PARTIALLY" };
    if (raw.includes("UNVERIFIED")) return { status: "UNVERIFIED" };
    if (raw.includes("FAIL")) return { status: "FAILED" };
    if (raw.includes("VERIFIED") || raw === "VALID" || raw === "OK" || raw === "TRUE") {
      return { status: "VERIFIED" };
    }
  }
  return { status: "UNVERIFIED" };
}

function verificationColor(status: string): string {
  if (status === "VERIFIED") return "text-green-400";
  if (status === "PARTIALLY") return "text-yellow-400";
  if (status === "FAILED") return "text-red-400";
  return "text-[var(--muted)]";
}

function durationFrom(events: ExecutionEvent[]): string {
  for (const ev of [...events].reverse()) {
    const p: any = ev.payload || {};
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
    const p: any = ev.payload || {};
    if (typeof p.total_cost_usd === "number") return `$${p.total_cost_usd.toFixed(4)}`;
    if (typeof p.total_cost === "number") return `$${p.total_cost.toFixed(4)}`;
  }
  return "Not available";
}

export default function RoutingTransparency({
  execution,
  events,
}: {
  execution: Execution;
  events: ExecutionEvent[];
}) {
  const [expanded, setExpanded] = useState(false);
  const models = modelList(events);
  const agents = agentsList(events);
  const multiAgent = agents.length >= 2;
  const escalated = escalationOccurred(events);
  const verification = verificationStatus(events);
  const routeEvent = [...events].reverse().find((e) => e.event_type === "ROUTE_DECISION");
  const routePayload: any = routeEvent?.payload || {};
  const rationale =
    (typeof routePayload.rationale === "string" && routePayload.rationale.trim()) ||
    (typeof execution.routing_explanation === "string" && execution.routing_explanation.trim()) ||
    "Not available";
  const classification = taskClassification(events);
  const limitations = execution.error || "None reported";

  const contentId = `routing-details-${execution.id}`;

  return (
    <Card className="space-y-2 text-sm">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        aria-expanded={expanded}
        aria-controls={contentId}
        className="w-full flex items-center justify-between text-left font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)] rounded"
      >
        <span>Routing transparency</span>
        <span className="text-[var(--muted)] text-xs">{expanded ? "Hide" : "Show"}</span>
      </button>

      {expanded && (
        <div id={contentId} className="space-y-2 pt-2 border-t border-[var(--border)]">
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
            <span className={verificationColor(verification.status)}>
              {verification.status}
            </span>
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
      )}
    </Card>
  );
}