"use client";

import Link from "next/link";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { relTime } from "@/components/admin/shared";
import type { ProblemReport } from "@/lib/adminMonitor";

export default function ReportList({ reports, onStatus }: { reports: ProblemReport[]; onStatus: (id: number, status: ProblemReport["status"]) => void }) {
  if (reports.length === 0) return <p className="text-[13px] text-[var(--muted)]">No reports.</p>;
  return (
    <ul className="divide-y divide-[var(--border)]">
      {reports.map((r) => (
        <li key={r.id} className="flex flex-wrap items-start gap-3 py-3">
          <div className="min-w-0 flex-1 basis-60">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-[var(--muted)]">
              {r.user_id ? <Link href={`/admin/users/${r.user_id}`} className="hover:text-[var(--text)] hover:underline">{r.user_email || "Deleted user"}</Link> : <span>Deleted user</span>}
              <span>{relTime(r.created_at)}</span>
              {r.run_id ? <span>Run #{r.run_id}</span> : null}
              {r.page ? <span>{r.page}</span> : null}
              {r.status === "open" ? <Badge variant="warning">Open</Badge> : <Badge variant="success">Resolved</Badge>}
            </div>
            <p className="mt-1 whitespace-pre-wrap break-words text-[13.5px]">{r.message}</p>
          </div>
          <Button size="sm" variant="secondary" onClick={() => onStatus(r.id, r.status === "open" ? "resolved" : "open")}>
            {r.status === "open" ? "Mark resolved" : "Reopen"}
          </Button>
        </li>
      ))}
    </ul>
  );
}
