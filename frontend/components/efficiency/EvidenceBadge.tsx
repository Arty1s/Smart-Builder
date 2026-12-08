import React from "react";
import type { EvidenceLevel } from "@/lib/costApi";

const COLORS: Record<string, string> = {
  MEASURED: "bg-emerald-900/60 text-emerald-300 border-emerald-700",
  VERIFIED_OFFICIAL: "bg-blue-900/60 text-blue-300 border-blue-700",
  CALCULATED_ESTIMATE: "bg-amber-900/60 text-amber-300 border-amber-700",
  OBSERVED: "bg-purple-900/60 text-purple-300 border-purple-700",
  UNKNOWN: "bg-gray-800 text-gray-400 border-gray-700",
};

export default function EvidenceBadge({ evidence }: { evidence: EvidenceLevel | string }) {
  const key = String(evidence || "UNKNOWN").toUpperCase();
  const cls = COLORS[key] || COLORS.UNKNOWN;
  return (
    <span className={`inline-block text-[10px] px-1.5 py-0.5 rounded border ${cls} font-medium tracking-wide`}>
      {key}
    </span>
  );
}
