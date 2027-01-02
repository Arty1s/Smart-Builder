import React from "react";
import Card from "@/components/ui/Card";
import type { Execution } from "@/lib/types";

export default function UsageSummary({ execution }: { execution: Execution | null }) {
  return (
    <Card className="text-sm space-y-1">
      <div className="font-semibold mb-2">Usage summary</div>
      {!execution && <p className="text-[var(--muted)]">No execution yet.</p>}
      {execution && (
        <>
          <div>Status: {execution.status}</div>
          <div>Mode: {execution.mode}</div>
          <div>Profile: {execution.profile}</div>
          <div>Total cost: {execution.total_cost ?? "-"}</div>
          {execution.error && <div className="text-red-400">Error: {execution.error}</div>}
        </>
      )}
    </Card>
  );
}