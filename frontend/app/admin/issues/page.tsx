"use client";

import { useCallback, useEffect, useState } from "react";
import { MessageSquareWarning } from "lucide-react";
import AdminGate from "@/components/admin/AdminGate";
import ReportList from "@/components/admin/ReportList";
import { Section, relTime } from "@/components/admin/shared";
import ErrorBanner from "@/components/ui/ErrorBanner";
import PageHeader from "@/components/ui/PageHeader";
import Select from "@/components/ui/Select";
import Spinner from "@/components/ui/Spinner";
import { getIssues, setReportStatus, type Issues, type ProblemReport } from "@/lib/adminMonitor";

export default function IssuesPage() {
  return <AdminGate><IssuesView /></AdminGate>;
}

function IssuesView() {
  const [days, setDays] = useState("30");
  const [data, setData] = useState<Issues | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await getIssues(Number(days)));
      setError(null);
    } catch (err: any) {
      setError(err?.message || "Could not load issues");
    }
  }, [days]);

  useEffect(() => {
    load();
  }, [load]);

  const setStatus = async (id: number, status: ProblemReport["status"]) => {
    try {
      await setReportStatus(id, status);
      await load();
    } catch (err: any) {
      setError(err?.message || "Could not update the report");
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Internal"
        title="Issues"
        description="Problems users reported, runs that failed and answers they disliked."
        icon={<MessageSquareWarning size={20} />}
        actions={
          <>
            <label htmlFor="issue-range" className="sr-only">Date range</label>
            <Select id="issue-range" value={days} onChange={(e) => setDays(e.target.value)} className="h-9"
              options={[{ value: "1", label: "Today" }, { value: "7", label: "Last 7 days" }, { value: "30", label: "Last 30 days" }, { value: "90", label: "Last 90 days" }]} />
          </>
        }
      />
      {error && <ErrorBanner message={error} />}
      {!data ? (
        error ? null : <div className="flex justify-center py-20"><Spinner /></div>
      ) : (
        <>
          <Section title="Reported by users" subtitle="Sent with Report a problem on the Usage page">
            <ReportList reports={data.reports} onStatus={setStatus} />
          </Section>
          <Section title="Failed runs by cause" subtitle={`${data.failed_runs} failed ${data.failed_runs === 1 ? "run" : "runs"} in this range`}>
            {data.errors.length === 0 ? (
              <p className="text-[13px] text-[var(--muted)]">No failed runs.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-[13px]">
                  <thead className="text-left text-[12px] text-[var(--muted)]">
                    <tr><th className="py-2 pr-4 font-medium">Error</th><th className="py-2 pr-4 text-right font-medium">Runs</th><th className="py-2 pr-4 text-right font-medium">Users</th><th className="py-2 pr-4 font-medium">Last run</th></tr>
                  </thead>
                  <tbody>
                    {data.errors.map((e) => (
                      <tr key={e.error} className="border-t border-[var(--border)] align-top">
                        <td className="min-w-[240px] break-words py-2 pr-4">{e.example || e.error}</td>
                        <td className="py-2 pr-4 text-right tabular-nums">{e.count}</td>
                        <td className="py-2 pr-4 text-right tabular-nums" title={e.user_emails.join(", ")}>{e.users_affected}</td>
                        <td className="whitespace-nowrap py-2 pr-4 text-[var(--text-secondary)]">#{e.last_run_id}, {relTime(e.last_seen).toLowerCase()}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Section>
          <Section title="Disliked answers" subtitle="Rejected, or rated 1 or 2 out of 5">
            {data.disliked.length === 0 ? (
              <p className="text-[13px] text-[var(--muted)]">None.</p>
            ) : (
              <ul className="divide-y divide-[var(--border)] text-[13px]">
                {data.disliked.map((d, i) => (
                  <li key={i} className="flex flex-wrap gap-x-4 py-2">
                    <span className="font-medium">{d.model}</span>
                    <span>{d.rating ? `Rated ${d.rating} of 5` : "Rejected"}</span>
                    <span className="text-[var(--muted)]">{d.user_email || "Unknown user"}, run #{d.run_id}, {relTime(d.created_at).toLowerCase()}</span>
                  </li>
                ))}
              </ul>
            )}
          </Section>
        </>
      )}
    </div>
  );
}
