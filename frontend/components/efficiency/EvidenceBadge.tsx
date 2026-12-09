import React from "react";
import type { EvidenceLevel } from "@/lib/costApi";
import Badge from "@/components/ui/Badge";

const VARIANT: Record<string, "success" | "accent" | "warning" | "muted" | "danger"> = {
  MEASURED: "success",
  DECLARED: "accent",
  PROVISIONAL: "warning",
  VERIFIED_OFFICIAL: "accent",
  CALCULATED_ESTIMATE: "warning",
  OBSERVED: "accent",
  UNKNOWN: "muted",
  UNVERIFIED: "muted",
  SIMULATED: "warning",
};

export default function EvidenceBadge({ evidence }: { evidence: EvidenceLevel | string }) {
  const key = String(evidence || "UNKNOWN").toUpperCase();
  const variant = VARIANT[key] || "muted";
  return (
    <Badge variant={variant} className="uppercase">
      {key}
    </Badge>
  );
}