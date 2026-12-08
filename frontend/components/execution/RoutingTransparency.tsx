"use client";

import React from "react";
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
    if (ev.event_type.startsWith("agent:")) {
      if (p.model_id) models.add(String(p.model_id));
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
      if (p.agent) agents.add(String(p.agent));
    }
  }
  return Array.from(agents);
}

function escalationOccurred(events: ExecutionEvent[]): boolean {
  return events.some((ev) => {
    const t = ev.event_type.toLowerCase();
    const p = ev.payload || {};
    return t.includes("escalat") || JSON.stringify(p).toLowerCase().includes("escalat");
  });
}

function verificationStatus(events: ExecutionEvent[]): { status: string; evidence: string } {
  // look for validation payloads
  for (const ev of [...events].reverse()) {
    const p: any = ev.payload || {};
    const v = p.validation || p;
    const raw = String(v?.status ?? v?.verification_status ?? v?.quality ?? "").toUpperCase();
    if (raw.includes("PARTIAL")) return { status: "PARTIALLY", evidence: "validation payload" };
    if (raw.includes("UNVERIFIED")) return { status: "UNVERIFIED", evidence: "validation payload" };
    if (raw.includes("FAIL")) return { status: "FAILED", evidence: "validation payload" };
    if (raw.includes("VERIFIED") || raw === "VALID" || raw === "OK" || raw === "TRUE") {
      return { status: "VERIFIED", evidence: "validation payload" };
    }
  }
  // fallback to execution status
  return { status: "UNVERIFIED", evidence: "no validation evidence" };
}

function durationFrom(events: ExecutionEvent[]): string {
  for (const ev of [...events].reverse()) {
    const p: any = ev.payload || {};
    if (typeof p.duration_s === "number") return `${p.duration_s}s`;
    if (typeof p.duration === "number") return `${p.duration}s`;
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
  const models = modelList(events);
  const agents = agentsList(events);
  const escalated = escalationOccurred(events);
  const verification = verificationStatus(events);
  const routeEvent = [...events].reverse().find((e) => e.event_type === "ROUTE_DECISION");
  const routePayload: any = routeEvent?.payload || {};
  const rationale =
    (typeof routePayload.rationale === "string" && routePayload.rationale) ||
    execution.routing_explanation ||
    "Not available";
  const limitations = execution.error || "None reported";

  const badgeColor =
    verification.status === "VERIFIED"
      ? "text-green-400"
      : verification.status === "PARTIALLY"
      ? "text-yellow-400"
      : verification.status === "FAILED"
      ? "text-red-400"
      : "text-gray-400";

  return (
    <Card className="space-y-2 text-sm">
      <div className="font-semibold">Routing transparency</div>
      <div>
        <span className="text-gray-400">Models used: </span>
        {models.length ? models.join(", ") : "Not available"}
      </div>
      <div>
        <span className="text-gray-400">Why selected: </span>
        {rationale}
      </div>
      <div>
        <span className="text-gray-400">Agents collaborated: </span>
        {agents.length ? agents.join(", ") : "Not available"}
      </div>
      <div>
        <span className="text-gray-400">Escalation occurred: </span>
        {escalated ? "Yes" : "No"}
      </div>
      <div>
        <span className="text-gray-400">Verification status: </span>
        <span className={badgeColor}>
          {verification.status} ({verification.evidence})
        </span>
      </div>
      <div>
        <span className="text-gray-400">Duration: </span>
        {durationFrom(events)}
      </div>
      <div>
        <span className="text-gray-400">Cost: </span>
        {costFrom(execution, events)}
      </div>
      <div>
        <span className="text-gray-400">Limitations: </span>
        {limitations}
      </div>
    </Card>
  );
}
