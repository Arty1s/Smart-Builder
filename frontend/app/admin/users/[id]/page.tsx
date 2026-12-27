"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, User } from "lucide-react";
import AdminGate from "@/components/admin/AdminGate";
import ReportList from "@/components/admin/ReportList";
import { BarChart, Section, Stat, compact, relTime, usd } from "@/components/admin/shared";
import Badge from "@/components/ui/Badge";
import ErrorBanner from "@/components/ui/ErrorBanner";
import PageHeader from "@/components/ui/PageHeader";
import Select from "@/components/ui/Select";
import Spinner from "@/components/ui/Spinner";
import { getUserDetail, setReportStatus, type ProblemReport, type UserDetail } from "@/lib/adminMonitor";

const sentence = (s: string) => s.charAt(0).toUpperCase() + s.slice(1).toLowerCase().replace(/_/g, " ");

export default function UserPage() {
  return <AdminGate><UserView /></AdminGate>;
}

function UserView() {
  const id = Number(useParams<{ id: string }>()?.id);
  const [days, setDays] = useState("30");
  const [u, setUser] = useState<UserDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setUser(await getUserDetail(id, Number(days)));
      setError(null);
    } catch (err: any) {
      setError(err?.message || "Could not load this user");
    }
  }, [id, days]);

  useEffect(() => {
    load();
  }, [load]);

  const setStatus = async (rid: number, status: ProblemReport["status"]) => {
    try {
      await setReportStatus(rid, status);
      await load();
    } catch (err: any) {
      setError(err?.message || "Could not update the report");
    }
  };

  return (
    <div className="space-y-6">
      <Link href="/admin/analytics" className="inline-flex items-center gap-1.5 text-[13px] text-[var(--text-secondary)] hover:text-[var(--text)]"><ArrowLeft size={14} /> All users</Link>
      {error && <ErrorBanner message={error} />}
      {!u ? (
        error ? null : <div className="flex justify-center py-20"><Spinner /></div>
      ) : (
        <>
          <PageHeader
            title={u.full_name || u.email}
            description={`${u.email}${u.organization ? `, ${u.organization}` : ""}. Joined ${u.created_at ? new Date(u.created_at).toLocaleDateString() : "at an unknown date"}.`}
            icon={<User size={20} />}
            actions={
              <>
                <Badge>{u.tier === "NONE" ? "No plan" : sentence(u.tier)}</Badge>
                {u.is_admin ? <Badge variant="accent">Admin</Badge> : null}
                {!u.is_active ? <Badge variant="muted">Disabled</Badge> : null}
                <label htmlFor="user-range" className="sr-only">Date range</label>
                <Select id="user-range" value={days} onChange={(e) => setDays(e.target.value)} className="h-9"
                  options={[{ value: "7", label: "Last 7 days" }, { value: "30", label: "Last 30 days" }, { value: "90", label: "Last 90 days" }]} />
              </>
            }
          />
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Cost to us" value={usd(u.totals.cost_usd, { precise: true })} hint="List price" />
            <Stat label="Tokens" value={compact(u.totals.tokens)} />
            <Stat label="Runs" value={compact(u.totals.runs)} />
            <Stat label="Failed runs" value={compact(u.totals.failed)} />
          </div>
          <div className="grid gap-6 lg:grid-cols-2">
            <Section title="Cost" subtitle="Per day">
              <BarChart days={u.daily.map((d) => d.day)} values={u.daily.map((d) => d.cost_usd)} fmt={(v) => usd(v, { precise: true })} label="Cost" />
            </Section>
            <Section title="Runs" subtitle="Per day">
              <BarChart days={u.daily.map((d) => d.day)} values={u.daily.map((d) => d.runs)} fmt={compact} label="Runs" />
            </Section>
          </div>
          <Section title="Problem reports">
            <ReportList reports={u.reports} onStatus={setStatus} />
          </Section>
          <Section title="Models used">
            {u.by_model.length === 0 ? <p className="text-[13px] text-[var(--muted)]">No model usage in this range.</p> : (
              <ul className="divide-y divide-[var(--border)] text-[13px]">
                {u.by_model.map((m) => (
                  <li key={m.name} className="flex justify-between gap-4 py-2">
                    <span className="min-w-0 truncate">{m.name}</span>
                    <span className="shrink-0 tabular-nums text-[var(--text-secondary)]">{compact(m.calls)} calls, {compact(m.tokens)} tokens, {usd(m.cost_usd, { precise: true })}</span>
                  </li>
                ))}
              </ul>
            )}
          </Section>
          <Section title="Recent runs" subtitle="The latest 25. Prompts are not shown.">
            {u.recent_runs.length === 0 ? <p className="text-[13px] text-[var(--muted)]">No runs in this range.</p> : (
              <ul className="divide-y divide-[var(--border)] text-[13px]">
                {u.recent_runs.map((r) => (
                  <li key={r.id} className="py-2">
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                      <span className="font-medium tabular-nums">#{r.id}</span>
                      <Badge variant={r.status === "COMPLETED" ? "success" : r.status === "FAILED" ? "danger" : "muted"}>{sentence(r.status)}</Badge>
                      <span className="text-[var(--text-secondary)]">{sentence(r.mode)}</span>
                      <span className="ml-auto tabular-nums text-[var(--muted)]">{usd(r.cost_usd, { precise: true })}, {relTime(r.created_at).toLowerCase()}</span>
                    </div>
                    {r.error ? <p className="mt-1 break-words text-[var(--text-secondary)]">{r.error}</p> : null}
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
