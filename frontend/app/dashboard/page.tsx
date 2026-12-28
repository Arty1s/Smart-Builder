"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import { getMonthlyReport } from "@/lib/costApi";
import { getMyUsage, type MyUsage } from "@/lib/myUsage";
import UsageExtras, { ReportProblem } from "@/components/usage/UsageExtras";
import Link from "next/link";
import Card from "@/components/ui/Card";
import Button from "@/components/ui/Button";
import EmptyState from "@/components/ui/EmptyState";
import ProgressBoard from "@/components/progress/ProgressBoard";
import Tabs from "@/components/ui/Tabs";
import PageHeader from "@/components/ui/PageHeader";
import Badge from "@/components/ui/Badge";
import Spinner from "@/components/ui/Spinner";
import { getModels } from "@/lib/modelCache";
import type { Entitlement, Execution, Model } from "@/lib/types";
import { Activity, ArrowUpRight, BarChart3, CheckCircle2, Gauge, RefreshCw, Wallet } from "lucide-react";

const HISTORY_PREVIEW = 8;
const TABS = [{ id: "progress", label: "Progress" }, { id: "usage", label: "Usage and costs" }];

function modeLabel(mode?: string | null): string {
  switch (mode) {
    case "SINGLE": return "Single-model";
    case "SAME_MODEL_MULTI": return "Collaborating agents";
    case "MULTI_MODEL_MULTI": return "Multi-model team";
    case "AUTO": return "Automatic";
    default: return mode || "Unknown";
  }
}

function countCompleted(executions: Execution[]): number {
  return executions.filter((e) => e.status === "COMPLETED").length;
}

function groupSpendByDay(executions: Execution[]): Array<{ day: string; value: number }> {
  const map = new Map<string, number>();
  for (const e of executions) {
    const day = e.created_at ? String(e.created_at).slice(0, 10) : "unknown";
    const cost = typeof e.total_cost === "number" ? e.total_cost : 0;
    map.set(day, (map.get(day) || 0) + cost);
  }
  return Array.from(map.entries())
    .map(([day, value]) => ({ day, value }))
    .sort((a, b) => a.day.localeCompare(b.day));
}

export default function DashboardPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [month, setMonth] = useState<string>(new Date().toISOString().slice(0, 7));
  const [monthly, setMonthly] = useState<any>(null);
  const [monthlyError, setMonthlyError] = useState<string | null>(null);
  const [entitlement, setEntitlement] = useState<Entitlement | null>(null);
  const [limits, setLimits] = useState<Record<string, unknown> | null>(null);
  const [executions, setExecutions] = useState<Execution[]>([]);
  const [orgUsage, setOrgUsage] = useState<MyUsage | null>(null);
  const [tab, setTab] = useState("progress");
  const [loadingData, setLoadingData] = useState(false);
  const [models, setModels] = useState<Model[]>([]);

  const [showAllRuns, setShowAllRuns] = useState(false);
  const [latencyAvg, setLatencyAvg] = useState<number | null>(null);
  const [verificationCount, setVerificationCount] = useState(0);
  const [escalationCount, setEscalationCount] = useState(0);
  const [latencyLoading, setLatencyLoading] = useState(false);
  const [latencyFetched, setLatencyFetched] = useState(false);
  const [latencySampleSize, setLatencySampleSize] = useState(0);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = async (m: string) => {
    if (!user) return;
    setLoadingData(true);
    setMonthlyError(null);
    try { setEntitlement(await api.get<Entitlement>("/admin/entitlements")); } catch { setEntitlement(null); }
    try {
      const r = await api.get<{ limits: Record<string, unknown> }>("/admin/limits");
      setLimits(r?.limits ?? null);
    } catch { setLimits(null); }
    try { setExecutions(await api.get<Execution[]>("/executions")); } catch { setExecutions([]); }
    try { setMonthly(await getMonthlyReport(m)); } catch (e) { setMonthly(null); setMonthlyError(e instanceof Error ? e.message : "No monthly data"); }
    try { setOrgUsage(await getMyUsage(m)); } catch { setOrgUsage(null); }
    // reset deferred stats; no per-execution fan-out on load
    setLatencyAvg(null);
    setVerificationCount(0);
    setEscalationCount(0);
    setLatencyFetched(false);
    setLatencySampleSize(0);
    setLoadingData(false);
  };

  const loadLatencyStats = async () => {
    setLatencyLoading(true);
    try {
      const recent = executions.slice(0, 5);
      let latSum = 0, latN = 0, v = 0, eCount = 0;
      for (const ex of recent) {
        try {
          let events: any[] = [];
          try {
            events = await api.get<any[]>(`/executions/${ex.id}/events/list`);
          } catch {
            events = [];
          }
          for (const ev of events || []) {
            const t = String(ev.event_type || "").toLowerCase();
            if (t.includes("verif")) v += 1;
            if (t.includes("escalat")) eCount += 1;
            const payload = ev.payload || {};
            const l = payload.latency_ms ?? payload.latency;
            if (typeof l === "number") { latSum += l; latN += 1; }
          }
        } catch {}
      }
      setLatencyAvg(latN ? latSum / latN : null);
      setVerificationCount(v);
      setEscalationCount(eCount);
      setLatencySampleSize(recent.length);
    } finally {
      setLatencyLoading(false);
      setLatencyFetched(true);
    }
  };

  useEffect(() => {
    if (user) {
      load(month);
      getModels().then(setModels).catch(() => setModels([]));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id]);

  if (loading) return <div className="flex justify-center py-20"><Spinner /></div>;
  if (!user) return null;

  const spend = orgUsage?.spend;
  const byModel = orgUsage?.usage_by_model || [];
  const budget = orgUsage?.limit.cap_usd ?? (limits?.budget as number) ?? null;
  const totalCost = spend?.total_cost_usd ?? monthly?.total_cost_usd ?? 0;
  const budgetRemaining = budget !== null ? budget - (totalCost || 0) : null;

  const strategies = executions.reduce<Record<string, number>>((acc, e) => {
    const key = modeLabel(e.mode);
    acc[key] = (acc[key] || 0) + 1;
    return acc;
  }, {});
  const strategyEntries = Object.entries(strategies).sort((a, b) => b[1] - a[1]);
  const strategyMax = Math.max(1, ...strategyEntries.map(([, v]) => v));

  const modelsUsed = Array.isArray(monthly?.models_used) ? monthly.models_used : [];
  const modelName = (id: number) => {
    const m = models.find((x) => x.id === id);
    return m ? m.display_name || m.name : `Model #${id}`;
  };

  // Daily spend for the selected month, every day present so gaps read as zero.
  const spendSeries = monthDays(month).map((day) => ({ day, value: 0 }));
  const byDay = new Map(orgUsage ? orgUsage.daily.map((d) => [d.day, d.cost_usd]) : groupSpendByDay(executions).map((d) => [d.day, d.value]));
  for (const d of spendSeries) d.value = byDay.get(d.day) || 0;
  const spendMax = Math.max(...spendSeries.map((s) => s.value), 0);

  const modelMixItems = (byModel.length
    ? byModel.map((b: { model_id: number; cost_usd?: number; records?: number }) => ({ label: modelName(b.model_id), value: b.cost_usd ?? b.records ?? 0 }))
    : modelsUsed.map((m: unknown) => ({ label: String(m), value: 1 }))
  ).sort((a: { value: number }, b: { value: number }) => b.value - a.value);
  // Fixed-order categorical slots; past five, fold into "Other".
  const mix = modelMixItems.length > 5
    ? [...modelMixItems.slice(0, 4), { label: "Other", value: modelMixItems.slice(4).reduce((s: number, x: { value: number }) => s + x.value, 0) }]
    : modelMixItems;
  const modelTotal = mix.reduce((s: number, x: { label: string; value: number }) => s + (Number.isFinite(x.value) ? x.value : 0), 0);
  const mixByCost = byModel.length > 0 && byModel.some((b: { cost_usd?: number }) => (b.cost_usd ?? 0) > 0);

  const savings = monthly?.savings_vs_reference;
  const hasSavings = savings != null && (typeof savings !== "object" || Object.keys(savings as any).length > 0) && (!Array.isArray(savings) || savings.length > 0);

  const simulatedMonthly = Boolean(monthly?.is_demo);
  const tasksCompleted = orgUsage?.runs.completed ?? monthly?.tasks_completed ?? countCompleted(executions);
  const budgetPct = budget && budget > 0 ? Math.min(100, Math.max(0, ((totalCost || 0) / budget) * 100)) : null;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Your progress"
        description="Everything you have built, and what it cost."
        icon={<BarChart3 size={20} />}
        actions={<ReportProblem />}
      />
      <Tabs tabs={TABS} value={tab} onChange={setTab} />

      {tab === "progress" ? <ProgressBoard userId={user.id} /> : (
      <>
      <form
        className="flex items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          load(month);
        }}
      >
        <label htmlFor="usage-month" className="sr-only">Month</label>
        <input
          id="usage-month"
          type="month"
          value={month}
          onChange={(e) => setMonth(e.target.value)}
          className="h-9 rounded-xl border border-[var(--hairline-strong)] bg-[rgba(148,170,230,0.08)] px-3 text-sm text-[var(--text)] hover:border-[var(--border-strong)] focus:border-[var(--accent)] focus:outline-none focus:ring-4 focus:ring-[var(--accent-subtle)]"
        />
        <Button type="submit" variant="secondary" disabled={loadingData} aria-label="Refresh">
          <RefreshCw size={15} className={loadingData ? "animate-spin" : ""} />
          <span className="hidden sm:inline">{loadingData ? "Loading" : "Refresh"}</span>
        </Button>
      </form>

      {monthlyError && (
        <div className="rounded-xl border border-[var(--hairline)] bg-[var(--panel)] px-4 py-2.5 text-[13px] text-[var(--text-secondary)]">
          No monthly report for {month} yet. Figures below come from your executions.
        </div>
      )}

      <UsageExtras usage={orgUsage} />

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <section className="tile tone-blue flex flex-col p-5 sm:p-6 xl:col-span-2" aria-label="Spend">
          <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
            <div>
              <h2 className="text-[14px] font-medium tracking-normal text-[var(--text-secondary)]">Total spend</h2>
              <div className="mt-1.5 text-[44px] font-semibold leading-none tracking-[-0.045em] tabular-nums sm:text-[56px]">
                {formatUsd(totalCost)}
              </div>
            </div>
            <p className={`text-[13px] ${simulatedMonthly ? "text-[var(--warning)]" : "text-[var(--text-secondary)]"}`}>
              {simulatedMonthly ? "Simulated: mock execution, not real spend" : `Daily, ${monthLabel(month)}`}
            </p>
          </div>
          <div className="mt-6 flex-1">
            {spendMax <= 0 ? (
              <EmptyState title="No spend this month" description="Runs that cost money will show up here, one bar per day." />
            ) : (
              <SpendChart series={spendSeries} max={spendMax} />
            )}
          </div>
        </section>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3 xl:grid-cols-1">
          <StatTile tone="cyan" icon={<CheckCircle2 size={18} />} label="Tasks completed" value={String(tasksCompleted)} hint={`${orgUsage?.runs.total ?? executions.length} total runs`} />
          <StatTile
            tone="violet"
            icon={<Activity size={18} />}
            label="Tokens"
            value={compact((spend?.input_tokens ?? 0) + (spend?.output_tokens ?? 0))}
            hint={`${compact(spend?.input_tokens ?? 0)} in, ${compact(spend?.output_tokens ?? 0)} out`}
          />
          <StatTile
            tone="amber"
            icon={<Wallet size={18} />}
            label="Budget remaining"
            value={budgetRemaining !== null ? formatUsd(budgetRemaining) : "No limit"}
            hint={budget !== null ? `of ${formatUsd(budget)}` : "No budget set for this workspace"}
            progress={budgetPct}
          />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card>
          <SectionTitle title="Model mix" subtitle={mixByCost ? "Share of spend" : "Share of runs"} />
          {modelTotal <= 0 ? (
            <EmptyState title="No model usage yet" description="Once tasks run, you’ll see which models did the work." />
          ) : (
            <div className="flex flex-col items-center gap-5 pt-2 sm:flex-row xl:flex-col">
              <Donut items={mix} total={modelTotal} />
              <ul className="w-full space-y-2 text-[13px]">
                {mix.map((it: { label: string; value: number }, i: number) => (
                  <li key={it.label} className="flex items-center gap-2.5">
                    <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ backgroundColor: `var(--chart-${i + 1})` }} />
                    <span className="min-w-0 flex-1 truncate text-[var(--text-secondary)]">{it.label}</span>
                    <span className="font-medium tabular-nums text-[var(--text)]">{Math.round((it.value / modelTotal) * 100)}%</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Card>

        <Card className="flex flex-col">
          <SectionTitle title="How tasks ran" subtitle={latencyFetched ? `Checks from ${latencySampleSize} recent runs` : "By execution mode"} />
          {strategyEntries.length === 0 ? (
            <EmptyState title="No runs yet" />
          ) : (
            <>
              <ul className="space-y-3.5">
                {strategyEntries.map(([k, v]) => (
                  <li key={k}>
                    <div className="mb-1.5 flex justify-between text-[13px]">
                      <span className="text-[var(--text-secondary)]">{k}</span>
                      <span className="font-medium tabular-nums">{v}</span>
                    </div>
                    <div className="meter tone-blue">
                      <span style={{ width: `${(v / strategyMax) * 100}%` }} />
                    </div>
                  </li>
                ))}
              </ul>
              <div className="mt-auto pt-5">
                {latencyFetched ? (
                  <dl className="grid grid-cols-3 gap-3 border-t border-[var(--hairline)] pt-4">
                    <MiniStat label="Latency" value={latencyAvg !== null ? `${Math.round(latencyAvg)} ms` : "–"} />
                    <MiniStat label="Verifications" value={String(verificationCount)} />
                    <MiniStat label="Escalations" value={String(escalationCount)} />
                  </dl>
                ) : (
                  <Button size="sm" variant="secondary" onClick={loadLatencyStats} disabled={latencyLoading}>
                    <Gauge size={14} /> {latencyLoading ? "Loading" : "Load latency and checks"}
                  </Button>
                )}
              </div>
            </>
          )}
        </Card>

        <Card className="flex flex-col">
          <SectionTitle title="Savings" subtitle="Against the reference model" />
          {hasSavings ? (
            <div className="space-y-2 text-sm">
              {typeof savings === "number" ? (
                <div className="text-aurora inline-block text-[40px] font-semibold leading-none tracking-[-0.04em] tabular-nums">{formatUsd(Number(savings))}</div>
              ) : Array.isArray(savings) ? (
                <ul className="space-y-1.5">
                  {savings.map((item: any, idx: number) => (
                    <li key={idx} className="flex justify-between gap-2">
                      {typeof item === "object" ? (
                        <>
                          <span className="text-[var(--text-secondary)]">{String(item.competitor ?? idx)}</span>
                          <span className="tabular-nums">{String(item.amount ?? item.value ?? "")}</span>
                        </>
                      ) : (
                        String(item)
                      )}
                    </li>
                  ))}
                </ul>
              ) : (
                <ul className="space-y-1.5">
                  {Object.entries(savings as Record<string, unknown>).map(([k, val]) => (
                    <li key={k} className="flex justify-between gap-2">
                      <span className="text-[var(--text-secondary)]">{k}</span>
                      <span className="tabular-nums">{typeof val === "number" ? Number(val).toFixed(4) : String(val)}</span>
                    </li>
                  ))}
                </ul>
              )}
              {monthly?.is_demo ? <Badge variant="warning">Illustrative demo data</Badge> : null}
            </div>
          ) : (
            <p className="text-[13px] leading-relaxed text-[var(--muted)]">
              No reference model is set yet, so there is nothing to compare against.
            </p>
          )}
          <Link href="/reports/monthly" className="mt-auto inline-flex items-center gap-1 pt-5 text-[13px] font-medium text-[var(--accent-text)] hover:underline">
            Monthly report <ArrowUpRight size={14} />
          </Link>
        </Card>
      </div>

      <Card className="!p-0 overflow-hidden">
        <div className="px-5 pt-5">
          <SectionTitle title="Task history" subtitle={executions.length > HISTORY_PREVIEW ? `Latest ${showAllRuns ? Math.min(30, executions.length) : HISTORY_PREVIEW} of ${executions.length} runs` : undefined} />
        </div>
        {executions.length === 0 ? (
          <EmptyState title="No tasks yet" description="Start a chat and your runs will be listed here." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead>
                <tr className="border-y border-[var(--hairline)] text-[12px] text-[var(--muted)]">
                  <th className="px-5 py-2.5 font-medium">Run</th>
                  <th className="px-3 py-2.5 font-medium">Status</th>
                  <th className="px-3 py-2.5 font-medium">Mode</th>
                  <th className="px-3 py-2.5 font-medium">Profile</th>
                  <th className="px-3 py-2.5 text-right font-medium">Cost</th>
                  <th className="px-5 py-2.5 text-right font-medium">When</th>
                </tr>
              </thead>
              <tbody>
                {executions.slice(0, showAllRuns ? 30 : HISTORY_PREVIEW).map((e) => (
                  <tr key={e.id} className="border-b border-[var(--hairline)] last:border-0 hover:bg-[rgba(148,170,230,0.06)]">
                    <td className="max-w-[320px] px-5 py-3">
                      <Link href={`/executions/${e.id}`} className="block truncate font-medium text-[var(--text)] hover:text-[var(--accent-text)]">
                        {e.prompt ? e.prompt : `Execution #${e.id}`}
                      </Link>
                      <span className="text-[11px] text-[var(--muted)]">#{e.id}</span>
                    </td>
                    <td className="px-3 py-3"><StatusBadge status={e.status} /></td>
                    <td className="px-3 py-3 text-[var(--text-secondary)]">{modeLabel(e.mode)}</td>
                    <td className="px-3 py-3 text-[var(--text-secondary)]">{e.profile ? titleCase(e.profile) : "–"}</td>
                    <td className="px-3 py-3 text-right tabular-nums">{typeof e.total_cost === "number" ? formatUsd(e.total_cost) : "–"}</td>
                    <td className="whitespace-nowrap px-5 py-3 text-right text-[var(--muted)]">{e.created_at ? new Date(e.created_at).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {executions.length > HISTORY_PREVIEW ? (
              <div className="border-t border-[var(--hairline)] p-2 text-center">
                <Button variant="ghost" size="sm" onClick={() => setShowAllRuns((v) => !v)}>
                  {showAllRuns ? "Show fewer" : "Show more runs"}
                </Button>
              </div>
            ) : null}
          </div>
        )}
      </Card>
      </>
      )}
    </div>
  );
}

function formatUsd(v: number | null | undefined): string {
  const n = Number(v || 0);
  if (n === 0) return "$0.00";
  if (Math.abs(n) < 0.01) return `$${n.toFixed(4)}`;
  return n.toLocaleString(undefined, { style: "currency", currency: "USD", maximumFractionDigits: 2 });
}

function compact(n: number): string {
  return Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 }).format(n || 0);
}

function titleCase(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();
}

function monthDays(month: string): string[] {
  const [y, m] = month.split("-").map(Number);
  if (!y || !m) return [];
  const n = new Date(y, m, 0).getDate();
  return Array.from({ length: n }, (_, i) => `${month}-${String(i + 1).padStart(2, "0")}`);
}

function monthLabel(month: string): string {
  const [y, m] = month.split("-").map(Number);
  if (!y || !m) return month;
  return new Date(y, m - 1, 1).toLocaleDateString(undefined, { month: "long", year: "numeric" });
}

function SectionTitle({ title, subtitle }: { title: string; subtitle?: string }) {
  return (
    <div className="mb-4">
      <h2 className="text-[15px] font-semibold text-[var(--text)]">{title}</h2>
      {subtitle ? <p className="text-[12.5px] text-[var(--muted)]">{subtitle}</p> : null}
    </div>
  );
}

function StatTile({
  icon,
  label,
  value,
  hint,
  tone,
  progress,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  hint?: string;
  tone: "cyan" | "violet" | "amber";
  progress?: number | null;
}) {
  return (
    <div className={`tile tone-${tone} flex min-w-0 flex-col justify-center p-5`}>
      <div className="flex items-center gap-4">
        <span className="chip-icon h-11 w-11 rounded-2xl" aria-hidden="true">{icon}</span>
        <div className="min-w-0">
          <div className="truncate text-[13px] font-medium text-[var(--text-secondary)]">{label}</div>
          <div className="mt-0.5 truncate text-[26px] font-semibold leading-tight tracking-[-0.03em] tabular-nums">{value}</div>
        </div>
      </div>
      {typeof progress === "number" ? (
        <div className="meter mt-4" role="progressbar" aria-valuenow={Math.round(progress)} aria-valuemin={0} aria-valuemax={100} aria-label="Budget used">
          <span style={progress > 85 ? { width: `${progress}%`, background: "var(--danger)" } : { width: `${progress}%` }} />
        </div>
      ) : null}
      {hint ? <div className="mt-2.5 text-[12.5px] text-[var(--text-secondary)]">{hint}</div> : null}
    </div>
  );
}

function MiniStat({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="truncate text-[12px] text-[var(--muted)]">{label}</dt>
      <dd className="mt-0.5 text-[17px] font-semibold tabular-nums">{value}</dd>
    </div>
  );
}

function StatusBadge({ status }: { status: string }) {
  const s = String(status || "").toUpperCase();
  const variant = s === "COMPLETED" ? "success" : s === "FAILED" ? "danger" : s === "CANCELLED" || s === "CANCELED" ? "muted" : "accent";
  return <Badge variant={variant as any}>{titleCase(s.replace(/_/g, " "))}</Badge>;
}

function SpendChart({ series, max }: { series: Array<{ day: string; value: number }>; max: number }) {
  const [hover, setHover] = useState<number | null>(null);
  // Drawn at the container's real width so labels stay readable on phones.
  const boxRef = useRef<HTMLDivElement | null>(null);
  const [W, setW] = useState(720);
  useEffect(() => {
    const el = boxRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([entry]) => setW(Math.max(260, Math.round(entry.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const H = W < 520 ? 200 : 280, padL = 44, padB = 24, padT = 12;
  const plotW = W - padL - 8, plotH = H - padB - padT;
  const step = plotW / Math.max(series.length, 1);
  const barW = Math.max(3, Math.min(18, step - 2));
  const ticks = [0, 0.5, 1].map((f) => f * max);
  const h = hover !== null ? series[hover] : null;
  return (
    <div className="relative" ref={boxRef}>
      <svg height={H} viewBox={`0 0 ${W} ${H}`} className="block w-full" role="img" aria-label="Daily spend bar chart" onMouseLeave={() => setHover(null)}>
        <defs>
          {/* userSpace, so a tall bar reaches the bright end and a short one stays blue. */}
          <linearGradient id="spend-bar" gradientUnits="userSpaceOnUse" x1="0" x2="0" y1={padT + plotH} y2={padT}>
            <stop offset="0" stopColor="#2f6bff" />
            <stop offset="1" stopColor="#5fd0ff" />
          </linearGradient>
        </defs>
        {ticks.map((t, i) => {
          const y = padT + plotH - (t / max) * plotH;
          return (
            <g key={i}>
              <line x1={padL} x2={W - 8} y1={y} y2={y} stroke="var(--hairline)" strokeDasharray={i === 0 ? undefined : "3 4"} />
              <text x={padL - 8} y={y + 4} textAnchor="end" fontSize="11" fill="var(--muted)">{formatUsd(t)}</text>
            </g>
          );
        })}
        {series.map((s, i) => {
          const bh = max > 0 ? (s.value / max) * plotH : 0;
          const x = padL + i * step + (step - barW) / 2;
          return (
            <g key={s.day} onMouseEnter={() => setHover(i)}>
              <rect x={padL + i * step} y={padT} width={step} height={plotH} fill="transparent" />
              {bh > 0 && (
                <path
                  d={roundedTopBar(x, padT + plotH - bh, barW, bh, Math.min(4, bh))}
                  fill="url(#spend-bar)"
                  opacity={hover === null || hover === i ? 1 : 0.45}
                />
              )}
              {(i === 0 || (i + 1) % 5 === 0) && (
                <text x={padL + i * step + step / 2} y={H - 6} textAnchor="middle" fontSize="11" fill="var(--muted)">{Number(s.day.slice(8))}</text>
              )}
            </g>
          );
        })}
      </svg>
      {h && (
        <div className="pointer-events-none absolute top-0 rounded-lg border border-[var(--hairline)] bg-[var(--panel)] px-2.5 py-1.5 text-[12px] shadow-[var(--shadow-md)]"
          style={{ left: `${((padL + (hover! + 0.5) * step) / W) * 100}%`, transform: "translateX(-50%)" }}>
          <div className="text-[var(--muted)]">{new Date(h.day + "T00:00:00").toLocaleDateString(undefined, { month: "short", day: "numeric" })}</div>
          <div className="font-semibold tabular-nums">{formatUsd(h.value)}</div>
        </div>
      )}
    </div>
  );
}

function roundedTopBar(x: number, y: number, w: number, h: number, r: number): string {
  return `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`;
}

function Donut({ items, total }: { items: Array<{ label: string; value: number }>; total: number }) {
  const r = 52, circ = 2 * Math.PI * r, gap = items.length > 1 ? 2 : 0;
  let off = 0;
  return (
    <svg width="148" height="148" viewBox="0 0 140 140" className="shrink-0" role="img" aria-label="Model mix">
      <circle cx="70" cy="70" r={r} fill="none" stroke="rgba(148,170,230,0.12)" strokeWidth="16" />
      {items.map((it, i) => {
        const frac = total > 0 ? it.value / total : 0;
        const dash = Math.max(0, frac * circ - gap);
        const el = (
          <circle key={it.label} cx="70" cy="70" r={r} fill="none" stroke={`var(--chart-${i + 1})`} strokeWidth="16"
            strokeDasharray={`${dash} ${circ - dash}`} strokeDashoffset={-off} transform="rotate(-90 70 70)">
            <title>{`${it.label}: ${Math.round(frac * 100)}%`}</title>
          </circle>
        );
        off += frac * circ;
        return el;
      })}
      <text x="70" y="66" textAnchor="middle" fontSize="11" fill="var(--muted)">models</text>
      <text x="70" y="84" textAnchor="middle" fontSize="20" fontWeight="600" fill="var(--text)">{items.length}</text>
    </svg>
  );
}
