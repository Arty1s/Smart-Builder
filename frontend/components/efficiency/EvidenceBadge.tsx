import React from "react";
import type { EvidenceLevel } from "@/lib/costApi";

const COLORS: Record<string, string> = {
  MEASURED: "bg-emerald-100 text-emerald-800 border-emerald-300 dark:bg-emerald-900/60 dark:text-emerald-300 dark:border-emerald-700",
  DECLARED: "bg-blue-100 text-blue-800 border-blue-300 dark:bg-blue-900/60 dark:text-blue-300 dark:border-blue-700",
  PROVISIONAL: "bg-amber-100 text-amber-800 border-amber-300 dark:bg-amber-900/60 dark:text-amber-300 dark:border-amber-700",
  VERIFIED_OFFICIAL: "bg-blue-100 text-blue-800 border-blue-300 dark:bg-blue-900/60 dark:text-blue-300 dark:border-blue-700",
  CALCULATED_ESTIMATE: "bg-amber-100 text-amber-800 border-amber-300 dark:bg-amber-900/60 dark:text-amber-300 dark:border-amber-700",
  OBSERVED: "bg-purple-100 text-purple-800 border-purple-300 dark:bg-purple-900/60 dark:text-purple-300 dark:border-purple-700",
  UNKNOWN: "bg-gray-200 text-gray-600 border-gray-300 dark:bg-gray-800 dark:text-gray-400 dark:border-gray-700",
  UNVERIFIED: "bg-gray-200 text-gray-600 border-gray-300 dark:bg-gray-800 dark:text-gray-400 dark:border-gray-700",
  SIMULATED: "bg-yellow-100 text-yellow-800 border-yellow-300 dark:bg-yellow-900/60 dark:text-yellow-300 dark:border-yellow-700",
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
