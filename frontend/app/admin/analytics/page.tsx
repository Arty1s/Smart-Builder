"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  Coins,
  LineChart,
  Pencil,
  Plus,
  RefreshCw,
  Scale,
  Trash2,
  Users,
  Wallet,
} from "lucide-react";
import { useAuth } from "@/lib/auth";
import {
  createOperatingCost,
  deleteOperatingCost,
  getAnalyticsOverview,
  getAnalyticsUsers,
  listOperatingCosts,
  updateOperatingCost,
  type AnalyticsOverview,
  type AnalyticsUserRow,
  type OperatingCost,
  type OperatingCostInput,
} from "@/lib/adminAnalytics";
import PageHeader from "@/components/ui/PageHeader";
import Button from "@/components/ui/Button";
import Input from "@/components/ui/Input";
import Select from "@/components/ui/Select";
import Badge from "@/components/ui/Badge";
import Dialog from "@/components/ui/Dialog";
import Spinner from "@/components/ui/Spinner";
import ErrorBanner from "@/components/ui/ErrorBanner";

const RANGES = [
  { value: "7", label: "Last 7 days" },
  { value: "30", label: "Last 30 days" },
  { value: "90", label: "Last 90 days" },
  { value: "365", label: "Last 12 months" },
];

const VENDOR_LABEL: Record<string, string> = {
  opencode: "OpenCode",
  hosting: "Hosting",
  domain: "Domain",
  email: "Email",
  payments: "Payments",
  other: "Other",
};

const PERIOD_LABEL: Record<string, string> = { monthly: "per month", yearly: "per year", one_time: "one-off" };

// ---------------------------------------------------------------------------
// Formatting
// ---------------------------------------------------------------------------
function usd(v: number | null | undefined, opts: { precise?: boolean } = {}): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  const n = Number(v);
  if (n !== 0 && Math.abs(n) < 0.01 && opts.precise) return `${n < 0 ? "-" : ""}$${Math.abs(n).toFixed(4)}`;
  return n.toLocaleString(undefined, { style: "currency", currency: "USD", maximumFractionDigits: 2 });
}

function eur(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  return Number(v).toLocaleString(undefined, { style: "currency", currency: "EUR", maximumFractionDigits: 2 });
}

function compact(n: number | null | undefined): string {
  return Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 }).format(n || 0);
}

function pct(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  return `${Math.round(v * 100)}%`;
}

function relTime(iso: string | null | undefined): string {
  if (!iso) return "Never";
  const diff = Date.now() - new Date(iso).getTime();
  const m = Math.round(diff / 60000);
  if (m < 1) return "Just now";
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} h ago`;
  const d = Math.round(h / 24);
  if (d < 60) return `${d} d ago`;
  return new Date(iso).toLocaleDateString();
}

function shortDay(day: string): string {
  return new Date(day + "T00:00:00").toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------
export default function PlatformAnalyticsPage() {
  const { user, loading } = useAuth();
  const router = useRouter();
  const [days, setDays] = useState("30");
  const [includeMock, setIncludeMock] = useState(false);
  const [data, setData] = useState<AnalyticsOverview | null>(null);
  const [costs, setCosts] = useState<OperatingCost[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  const load = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const [o, c] = await Promise.all([getAnalyticsOverview(Number(days), includeMock), listOperatingCosts()]);
      setData(o);
      setCosts(c);
    } catch (err: any) {
      if (err?.status === 403) setForbidden(true);
      else setError(err?.message || "Could not load analytics");
    } finally {
      setBusy(false);
    }
  }, [days, includeMock]);

  useEffect(() => {
    if (user?.is_admin) load();
  }, [user, load]);

  if (loading || !user) return <div className="flex justify-center py-20"><Spinner /></div>;
  if (!user.is_admin || forbidden) {
    return (
      <div className="mx-auto max-w-lg py-20 text-center">
        <h1 className="text-xl font-semibold">Platform analytics</h1>
        <p className="mt-2 text-[14px] text-[var(--text-secondary)]">This page is only for the team that runs the platform.</p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Owner view"
        title="Platform analytics"
        description="Every user, every run and what the platform costs us, OpenCode included."
        icon={<LineChart size={20} />}
        actions={
          <>
            <Link href="/admin" className="inline-flex items-center gap-1.5 px-2 text-[13px] text-[var(--text-secondary)] hover:text-[var(--text)]">
              <ArrowLeft size={14} /> Admin
            </Link>
            <label htmlFor="range" className="sr-only">Date range</label>
            <Select id="range" value={days} onChange={(e) => setDays(e.target.value)} options={RANGES} className="h-9" />
            <label className="flex h-9 items-center gap-2 rounded-[10px] border border-[var(--border)] bg-[var(--panel)] px-3 text-[13px] text-[var(--text-secondary)]">
              <input type="checkbox" checked={includeMock} onChange={(e) => setIncludeMock(e.target.checked)} />
              Include test providers
            </label>
            <Button variant="secondary" onClick={load} disabled={busy} aria-label="Refresh">
              <RefreshCw size={15} className={busy ? "animate-spin" : ""} />
              <span className="hidden sm:inline">Refresh</span>
            </Button>
          </>
        }
      />

      {error && <ErrorBanner message={error} />}
      {!data ? (
        <div className="flex justify-center py-20"><Spinner /></div>
      ) : (
        <>
          <KpiRow data={data} />
          <OpenCodePanel data={data} hasCosts={costs.some((c) => c.vendor === "opencode")} />
          <TrendGrid data={data} />
          <div className="grid gap-6 lg:grid-cols-2">
            <CostsAndRevenue data={data} />
            <ActivityBreakdown data={data} />
          </div>
          <ModelTable data={data} />
          <UsersTable days={Number(days)} includeMock={includeMock} />
          <CostManager costs={costs} onChange={load} />
          <Failures data={data} />
        </>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Sections
// ---------------------------------------------------------------------------
function Section({ title, subtitle, actions, children }: { title: string; subtitle?: string; actions?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="surface p-5">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-[15px] font-semibold text-[var(--text)]">{title}</h2>
          {subtitle ? <p className="text-[12.5px] text-[var(--muted)]">{subtitle}</p> : null}
        </div>
        {actions}
      </div>
      {children}
    </section>
  );
}

function Tile({ icon, label, value, hint, tone }: { icon: React.ReactNode; label: string; value: string; hint?: string; tone?: "good" | "bad" }) {
  return (
    <div className="surface min-w-0 p-4">
      <div className="flex items-center justify-between">
        <span className="truncate text-[12.5px] font-medium text-[var(--text-secondary)]">{label}</span>
        <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-[var(--accent-subtle)] text-[var(--accent-text)]">{icon}</span>
      </div>
      <div className={`mt-2 truncate text-[24px] font-semibold leading-none tracking-tight tabular-nums ${tone === "bad" ? "text-[var(--danger)]" : "text-[var(--text)]"}`}>{value}</div>
      {hint ? <div className="mt-2 truncate text-[12px] text-[var(--muted)]">{hint}</div> : null}
    </div>
  );
}

function KpiRow({ data }: { data: AnalyticsOverview }) {
  const { users, activity, usage, costs, margin, range } = data;
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
      <Tile icon={<Users size={15} />} label="Users" value={compact(users.total)} hint={`+${users.new} new in ${range.days} d`} />
      <Tile icon={<Activity size={15} />} label="Active users" value={compact(users.active)} hint={`${users.active_7d} this week, ${users.active_today} today`} />
      <Tile icon={<LineChart size={15} />} label="Runs" value={compact(activity.executions)} hint={`${pct(activity.success_rate)} succeeded`} />
      <Tile icon={<Coins size={15} />} label="Model usage" value={usd(usage.cost_usd)} hint={`${compact(usage.input_tokens + usage.output_tokens)} tokens, list price`} />
      <Tile icon={<Wallet size={15} />} label="Monthly burn" value={usd(costs.monthly_burn_usd)} hint="Fixed costs per month" />
      <Tile
        icon={<Scale size={15} />}
        label="Net in range"
        value={usd(margin.net_usd)}
        tone={margin.net_usd < 0 ? "bad" : "good"}
        hint={margin.cost_per_active_user_usd != null ? `${usd(margin.cost_per_active_user_usd)} per active user` : "Revenue minus costs"}
      />
    </div>
  );
}

function Meter({ value, label }: { value: number; label: string }) {
  const w = Math.max(0, Math.min(100, value * 100));
  return (
    <div className="h-2 rounded-full bg-[var(--panel-2)]" role="progressbar" aria-label={label} aria-valuenow={Math.round(w)} aria-valuemin={0} aria-valuemax={100}>
      <div className={`h-2 rounded-full ${value > 0.85 ? "bg-[var(--danger)]" : value > 0.6 ? "bg-[var(--warning)]" : "bg-[var(--accent)]"}`} style={{ width: `${w}%` }} />
    </div>
  );
}

function OpenCodePanel({ data, hasCosts }: { data: AnalyticsOverview; hasCosts: boolean }) {
  const oc = data.opencode;
  return (
    <Section
      title="OpenCode"
      subtitle="What we pay OpenCode, and how much of the plan our users are burning through."
      actions={oc.configured ? <Badge variant="success">Provider connected</Badge> : <Badge variant="warning">No OpenCode provider yet</Badge>}
    >
      <div className="grid gap-4 md:grid-cols-4">
        <Stat label="Plan cost" value={`${usd(oc.plan_monthly_usd)}/mo`} hint={hasCosts ? `${usd(oc.plan_spend_in_range_usd)} in this range` : "Add your plan under Operating costs"} />
        <Stat label="Usage through OpenCode" value={usd(oc.metered_cost_usd, { precise: true })} hint={`${pct(oc.share_of_usage)} of all model usage, list price`} />
        <Stat label="Tokens" value={compact(oc.input_tokens + oc.output_tokens)} hint={`${compact(oc.input_tokens)} in, ${compact(oc.output_tokens)} out over ${compact(oc.records)} calls`} />
        <div className="rounded-xl border border-[var(--border)] bg-[var(--panel-2)] p-3">
          <div className="text-[12px] text-[var(--muted)]">Plan allowance this month</div>
          {oc.allowance_monthly_usd ? (
            <>
              <div className="mt-1 text-[18px] font-semibold tabular-nums">
                {usd(oc.metered_this_month_usd)} <span className="text-[13px] font-normal text-[var(--muted)]">of {usd(oc.allowance_monthly_usd)}</span>
              </div>
              <div className="mt-2"><Meter value={oc.allowance_used_pct || 0} label="OpenCode allowance used" /></div>
            </>
          ) : (
            <div className="mt-1 text-[12.5px] text-[var(--text-secondary)]">Set the plan&apos;s usage allowance on its cost entry to track it here.</div>
          )}
        </div>
      </div>
    </Section>
  );
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--panel-2)] p-3">
      <div className="text-[12px] text-[var(--muted)]">{label}</div>
      <div className="mt-1 text-[18px] font-semibold tabular-nums">{value}</div>
      {hint ? <div className="mt-1 text-[11.5px] text-[var(--muted)]">{hint}</div> : null}
    </div>
  );
}

function TrendGrid({ data }: { data: AnalyticsOverview }) {
  const d = data.daily;
  const sum = (v: number[]) => v.reduce((a, b) => a + b, 0);
  const spend = d.map((x) => x.cost_usd);
  const runs = d.map((x) => x.executions);
  const active = d.map((x) => x.active_users);
  const signups = d.map((x) => x.signups);
  const charts = [
    { title: "Model usage spend", fmt: (v: number) => usd(v, { precise: true }), values: spend, note: `${usd(sum(spend))} total` },
    { title: "Runs", fmt: compact, values: runs, note: `${compact(sum(runs))} total, ${compact(sum(d.map((x) => x.failed)))} failed` },
    { title: "Active users", fmt: compact, values: active, note: `Peak of ${Math.max(0, ...active)} in a day` },
    { title: "Sign-ups", fmt: compact, values: signups, note: `${compact(sum(signups))} total` },
  ];
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      {charts.map((c) => (
        <Section key={c.title} title={c.title} subtitle={`Per day · ${c.note}`}>
          <BarChart days={d.map((x) => x.day)} values={c.values} fmt={c.fmt} label={c.title} />
        </Section>
      ))}
    </div>
  );
}

function BarChart({ days, values, fmt, label }: { days: string[]; values: number[]; fmt: (v: number) => string; label: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 520, H = 190, padL = 58, padB = 24, padT = 10;
  const plotW = W - padL - 6, plotH = H - padB - padT;
  const max = Math.max(...values, 0) || 1;
  const step = plotW / Math.max(values.length, 1);
  const barW = Math.max(2, Math.min(16, step - 2));
  const labelEvery = Math.max(1, Math.ceil(values.length / 5));
  const allZero = values.every((v) => v === 0);
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-[190px] w-full" role="img" aria-label={`${label} per day`} onMouseLeave={() => setHover(null)}>
        {[0, 0.5, 1].map((f, i) => {
          const y = padT + plotH - f * plotH;
          return (
            <g key={i}>
              <line x1={padL} x2={W - 6} y1={y} y2={y} stroke="var(--border)" strokeDasharray={i === 0 ? undefined : "3 4"} />
              {!allZero && <text x={padL - 8} y={y + 4} textAnchor="end" fontSize="12" fill="var(--muted)">{fmt(f * max)}</text>}
            </g>
          );
        })}
        {values.map((v, i) => {
          const bh = (v / max) * plotH;
          const x = padL + i * step + (step - barW) / 2;
          const r = Math.min(4, bh, barW / 2);
          return (
            <g key={days[i]} onMouseEnter={() => setHover(i)}>
              <rect x={padL + i * step} y={padT} width={step} height={plotH} fill="transparent" />
              {bh > 0 && (
                <path
                  d={`M${x},${padT + plotH} V${padT + plotH - bh + r} Q${x},${padT + plotH - bh} ${x + r},${padT + plotH - bh} H${x + barW - r} Q${x + barW},${padT + plotH - bh} ${x + barW},${padT + plotH - bh + r} V${padT + plotH} Z`}
                  fill="var(--chart-1)"
                  opacity={hover === null || hover === i ? 1 : 0.45}
                />
              )}
              {i % labelEvery === 0 && (
                <text x={padL + i * step + step / 2} y={H - 5} textAnchor="middle" fontSize="12" fill="var(--muted)">{shortDay(days[i])}</text>
              )}
            </g>
          );
        })}
        {allZero && (
          <text x={padL + plotW / 2} y={padT + plotH / 2} textAnchor="middle" fontSize="13" fill="var(--muted)">Nothing in this range yet</text>
        )}
      </svg>
      {hover !== null && (
        <div
          className="pointer-events-none absolute top-0 rounded-lg border border-[var(--border)] bg-[var(--panel)] px-2.5 py-1.5 text-[12px] shadow-[var(--shadow-md)]"
          style={{ left: `${((padL + (hover + 0.5) * step) / W) * 100}%`, transform: "translateX(-50%)" }}
        >
          <div className="text-[var(--muted)]">{shortDay(days[hover])}</div>
          <div className="font-semibold tabular-nums">{fmt(values[hover])}</div>
        </div>
      )}
    </div>
  );
}

function HBars({ rows, fmt }: { rows: Array<{ label: string; value: number; note?: string }>; fmt: (v: number) => string }) {
  const max = Math.max(...rows.map((r) => r.value), 0) || 1;
  if (rows.length === 0) return <p className="text-[13px] text-[var(--muted)]">Nothing yet.</p>;
  return (
    <ul className="space-y-3">
      {rows.map((r) => (
        <li key={r.label}>
          <div className="flex items-baseline justify-between gap-3 text-[13px]">
            <span className="truncate text-[var(--text)]">{r.label}{r.note ? <span className="ml-1.5 text-[var(--muted)]">{r.note}</span> : null}</span>
            <span className="shrink-0 tabular-nums text-[var(--text-secondary)]">{fmt(r.value)}</span>
          </div>
          <div className="mt-1.5 h-1.5 rounded-full bg-[var(--panel-2)]">
            <div className="h-1.5 rounded-full bg-[var(--chart-1)]" style={{ width: `${(r.value / max) * 100}%` }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

function CostsAndRevenue({ data }: { data: AnalyticsOverview }) {
  const { costs, revenue, margin, range } = data;
  const rows = [
    { label: "Model usage (metered)", value: costs.metered_usage_in_range_usd },
    ...Object.entries(costs.by_vendor_in_range).map(([k, v]) => ({ label: VENDOR_LABEL[k] || k, value: v })),
  ]
    .filter((r) => r.value > 0)
    .sort((a, b) => b.value - a.value);
  return (
    <Section title="Costs and revenue" subtitle={`Last ${range.days} days, recurring costs prorated by day`}>
      <div className="grid grid-cols-3 gap-3">
        <Stat label="Revenue" value={usd(margin.revenue_usd)} hint={`${eur(revenue.collected_in_range_eur)} collected`} />
        <Stat label="Costs" value={usd(margin.costs_usd)} />
        <Stat label="Net" value={usd(margin.net_usd)} />
      </div>
      <h3 className="mb-3 mt-5 text-[13px] font-medium text-[var(--text-secondary)]">Where the money goes</h3>
      <HBars rows={rows} fmt={(v) => usd(v, { precise: true })} />
      <h3 className="mb-2 mt-5 text-[13px] font-medium text-[var(--text-secondary)]">Subscriptions</h3>
      <div className="flex flex-wrap gap-2 text-[13px]">
        {Object.keys(revenue.subscriptions_by_tier).length === 0 ? (
          <span className="text-[var(--muted)]">No active subscriptions.</span>
        ) : (
          Object.entries(revenue.subscriptions_by_tier).map(([t, n]) => (
            <Badge key={t} variant="default">{t.charAt(0) + t.slice(1).toLowerCase()}: {n}</Badge>
          ))
        )}
      </div>
      <p className="mt-3 text-[12px] text-[var(--muted)]">
        At list prices that is {eur(revenue.list_mrr_eur)} a month. Revenue above counts paid invoices only, converted at {revenue.eur_usd_rate} USD per EUR.
      </p>
    </Section>
  );
}

function ActivityBreakdown({ data }: { data: AnalyticsOverview }) {
  const { activity, users } = data;
  const status = Object.entries(activity.by_status).map(([k, v]) => ({ label: k.charAt(0) + k.slice(1).toLowerCase().replace(/_/g, " "), value: v }));
  const tiers = Object.entries(users.by_tier).map(([k, v]) => ({ label: k === "NONE" ? "No plan" : k.charAt(0) + k.slice(1).toLowerCase(), value: v }));
  return (
    <Section title="Activity" subtitle={`${compact(activity.conversations)} new chats and ${compact(activity.user_messages)} messages from users`}>
      <div className="grid gap-6 sm:grid-cols-2">
        <div>
          <h3 className="mb-3 text-[13px] font-medium text-[var(--text-secondary)]">Runs by outcome</h3>
          <HBars rows={status.sort((a, b) => b.value - a.value)} fmt={compact} />
        </div>
        <div>
          <h3 className="mb-3 text-[13px] font-medium text-[var(--text-secondary)]">Users by plan</h3>
          <HBars rows={tiers.sort((a, b) => b.value - a.value)} fmt={compact} />
          <p className="mt-4 text-[12px] text-[var(--muted)]">
            {users.organizations} workspaces, {users.admins} admins{users.disabled ? `, ${users.disabled} disabled` : ""}.
          </p>
        </div>
      </div>
    </Section>
  );
}

function ModelTable({ data }: { data: AnalyticsOverview }) {
  return (
    <Section title="Models" subtitle="Which models did the work and what they cost at list price">
      {data.by_model.length === 0 ? (
        <p className="text-[13px] text-[var(--muted)]">No model usage in this range.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-[13px]">
            <thead className="text-left text-[12px] text-[var(--muted)]">
              <tr><th className="py-2 pr-4 font-medium">Model</th><th className="py-2 pr-4 font-medium">Provider</th><th className="py-2 pr-4 text-right font-medium">Calls</th><th className="py-2 pr-4 text-right font-medium">Tokens in / out</th><th className="py-2 text-right font-medium">Cost</th></tr>
            </thead>
            <tbody>
              {data.by_model.map((m) => (
                <tr key={String(m.model_id)} className="border-t border-[var(--border)]">
                  <td className="py-2 pr-4">{m.name}</td>
                  <td className="py-2 pr-4 text-[var(--text-secondary)]">{m.provider}</td>
                  <td className="py-2 pr-4 text-right tabular-nums">{compact(m.records)}</td>
                  <td className="py-2 pr-4 text-right tabular-nums">{compact(m.input_tokens)} / {compact(m.output_tokens)}</td>
                  <td className="py-2 text-right tabular-nums">{usd(m.cost_usd, { precise: true })}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  );
}

function UsersTable({ days, includeMock }: { days: number; includeMock: boolean }) {
  const [rows, setRows] = useState<AnalyticsUserRow[]>([]);
  const [total, setTotal] = useState(0);
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState("cost");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const t = setTimeout(async () => {
      setBusy(true);
      try {
        const r = await getAnalyticsUsers({ days, search, sort, includeMock });
        if (!cancelled) {
          setRows(r.users);
          setTotal(r.total);
          setError(null);
        }
      } catch (err: any) {
        if (!cancelled) setError(err?.message || "Could not load users");
      } finally {
        if (!cancelled) setBusy(false);
      }
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [days, search, sort, includeMock]);

  return (
    <Section
      title="Users"
      subtitle={`${total} ${total === 1 ? "person" : "people"}, usage for the last ${days} days`}
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor="user-search" className="sr-only">Search users</label>
          <div className="w-56"><Input id="user-search" placeholder="Search name or email" value={search} onChange={(e) => setSearch(e.target.value)} className="h-9" /></div>
          <label htmlFor="user-sort" className="sr-only">Sort users</label>
          <Select
            id="user-sort"
            value={sort}
            onChange={(e) => setSort(e.target.value)}
            className="h-9"
            options={[
              { value: "cost", label: "Highest cost" },
              { value: "executions", label: "Most runs" },
              { value: "tokens", label: "Most tokens" },
              { value: "last_active", label: "Recently active" },
              { value: "created", label: "Newest" },
            ]}
          />
          {busy ? <Spinner /> : null}
        </div>
      }
    >
      {error && <ErrorBanner message={error} />}
      <div className="overflow-x-auto">
        <table className="w-full text-[13px]">
          <thead className="text-left text-[12px] text-[var(--muted)]">
            <tr>
              <th className="py-2 pr-4 font-medium">User</th>
              <th className="py-2 pr-4 font-medium">Plan</th>
              <th className="py-2 pr-4 font-medium">Joined</th>
              <th className="py-2 pr-4 font-medium">Last active</th>
              <th className="py-2 pr-4 text-right font-medium">Runs</th>
              <th className="py-2 pr-4 text-right font-medium">Tokens</th>
              <th className="py-2 pr-4 text-right font-medium">Cost</th>
              <th className="py-2 text-right font-medium">All time</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((u) => (
              <tr key={u.id} className="border-t border-[var(--border)]">
                <td className="py-2 pr-4">
                  <div className="flex items-center gap-2">
                    <span className="truncate font-medium">{u.full_name || u.email}</span>
                    {u.is_admin ? <Badge variant="accent">Admin</Badge> : null}
                    {!u.is_active ? <Badge variant="muted">Disabled</Badge> : null}
                  </div>
                  {u.full_name ? <div className="truncate text-[12px] text-[var(--muted)]">{u.email}</div> : null}
                </td>
                <td className="py-2 pr-4 text-[var(--text-secondary)]">{u.tier === "NONE" ? "—" : u.tier.charAt(0) + u.tier.slice(1).toLowerCase()}</td>
                <td className="py-2 pr-4 text-[var(--text-secondary)]">{u.created_at ? new Date(u.created_at).toLocaleDateString() : "—"}</td>
                <td className="py-2 pr-4 text-[var(--text-secondary)]">{relTime(u.last_active)}</td>
                <td className="py-2 pr-4 text-right tabular-nums">
                  {u.executions}
                  {u.failed ? <span className="ml-1 text-[var(--danger)]">({u.failed} failed)</span> : null}
                </td>
                <td className="py-2 pr-4 text-right tabular-nums">{compact(u.tokens)}</td>
                <td className="py-2 pr-4 text-right tabular-nums">{usd(u.cost_usd, { precise: true })}</td>
                <td className="py-2 text-right tabular-nums text-[var(--text-secondary)]">{usd(u.lifetime_cost_usd, { precise: true })}</td>
              </tr>
            ))}
            {rows.length === 0 && !busy ? (
              <tr><td colSpan={8} className="py-6 text-center text-[var(--muted)]">No users match.</td></tr>
            ) : null}
          </tbody>
        </table>
      </div>
    </Section>
  );
}

const EMPTY_COST: OperatingCostInput = {
  name: "",
  vendor: "opencode",
  category: "subscription",
  amount_usd: 0,
  billing_period: "monthly",
  allowance_usd: null,
  starts_on: new Date().toISOString().slice(0, 10),
  ends_on: null,
  notes: "",
};

function CostManager({ costs, onChange }: { costs: OperatingCost[]; onChange: () => void }) {
  const [editing, setEditing] = useState<{ id: number | null; form: OperatingCostInput } | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<OperatingCost | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const totalMonthly = useMemo(() => costs.reduce((s, c) => s + (c.monthly_equivalent_usd || 0), 0), [costs]);

  const save = async () => {
    if (!editing) return;
    setSaving(true);
    setError(null);
    try {
      const body = { ...editing.form, ends_on: editing.form.ends_on || null, allowance_usd: editing.form.allowance_usd ?? null };
      if (editing.id) await updateOperatingCost(editing.id, body);
      else await createOperatingCost(body);
      setEditing(null);
      onChange();
    } catch (err: any) {
      setError(err?.message || "Could not save");
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    if (!confirmDelete) return;
    setSaving(true);
    try {
      await deleteOperatingCost(confirmDelete.id);
      setConfirmDelete(null);
      onChange();
    } catch (err: any) {
      setError(err?.message || "Could not delete");
    } finally {
      setSaving(false);
    }
  };

  const f = editing?.form;
  const set = (patch: Partial<OperatingCostInput>) => setEditing((e) => (e ? { ...e, form: { ...e.form, ...patch } } : e));

  return (
    <Section
      title="Operating costs"
      subtitle={`What we pay to run the platform · ${usd(totalMonthly)} a month right now`}
      actions={
        <Button size="sm" onClick={() => setEditing({ id: null, form: { ...EMPTY_COST } })}>
          <Plus size={14} /> Add cost
        </Button>
      }
    >
      {error && !editing ? <ErrorBanner message={error} /> : null}
      {costs.length === 0 ? (
        <p className="text-[13px] text-[var(--text-secondary)]">
          Nothing here yet. Add your OpenCode plan (for example Go at $10 a month, with its monthly usage allowance), Zen top-ups, the server and the domain, and they will show up in the burn and margin figures above.
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-[13px]">
            <thead className="text-left text-[12px] text-[var(--muted)]">
              <tr>
                <th className="py-2 pr-4 font-medium">Name</th>
                <th className="py-2 pr-4 font-medium">Vendor</th>
                <th className="py-2 pr-4 text-right font-medium">Amount</th>
                <th className="py-2 pr-4 text-right font-medium">Per month</th>
                <th className="py-2 pr-4 font-medium">Dates</th>
                <th className="py-2" />
              </tr>
            </thead>
            <tbody>
              {costs.map((c) => (
                <tr key={c.id} className="border-t border-[var(--border)]">
                  <td className="py-2 pr-4">
                    <div className="font-medium">{c.name}</div>
                    {c.notes ? <div className="truncate text-[12px] text-[var(--muted)]">{c.notes}</div> : null}
                  </td>
                  <td className="py-2 pr-4 text-[var(--text-secondary)]">{VENDOR_LABEL[c.vendor] || c.vendor}</td>
                  <td className="py-2 pr-4 text-right tabular-nums">
                    {usd(c.amount_usd)} <span className="text-[var(--muted)]">{PERIOD_LABEL[c.billing_period]}</span>
                    {c.allowance_usd ? <div className="text-[12px] text-[var(--muted)]">{usd(c.allowance_usd)} allowance</div> : null}
                  </td>
                  <td className="py-2 pr-4 text-right tabular-nums">{c.monthly_equivalent_usd ? usd(c.monthly_equivalent_usd) : "—"}</td>
                  <td className="py-2 pr-4 text-[var(--text-secondary)]">
                    {c.starts_on}{c.ends_on ? ` to ${c.ends_on}` : c.billing_period === "one_time" ? "" : " onward"}
                    {!c.is_current ? <Badge variant="muted" className="ml-2">Ended</Badge> : null}
                  </td>
                  <td className="py-2 text-right">
                    <div className="flex justify-end gap-1">
                      <Button size="sm" variant="ghost" aria-label={`Edit ${c.name}`} onClick={() => setEditing({ id: c.id, form: { ...c, notes: c.notes || "" } })}>
                        <Pencil size={14} />
                      </Button>
                      <Button size="sm" variant="ghost" aria-label={`Delete ${c.name}`} onClick={() => setConfirmDelete(c)}>
                        <Trash2 size={14} />
                      </Button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Dialog
        open={!!editing}
        onClose={() => setEditing(null)}
        title={editing?.id ? "Edit cost" : "Add cost"}
        footer={
          <>
            <Button variant="secondary" onClick={() => setEditing(null)}>Cancel</Button>
            <Button onClick={save} disabled={saving || !f?.name.trim()}>{saving ? "Saving" : "Save"}</Button>
          </>
        }
      >
        {f ? (
          <div className="grid gap-3 sm:grid-cols-2">
            {error ? <div className="sm:col-span-2"><ErrorBanner message={error} /></div> : null}
            <Field label="Name" full>
              <Input value={f.name} onChange={(e) => set({ name: e.target.value })} placeholder="OpenCode Go" />
            </Field>
            <Field label="Vendor">
              <Select value={f.vendor} onChange={(e) => set({ vendor: e.target.value })} options={Object.entries(VENDOR_LABEL).map(([value, label]) => ({ value, label }))} className="w-full" />
            </Field>
            <Field label="Kind">
              <Select
                value={f.category}
                onChange={(e) => set({ category: e.target.value })}
                className="w-full"
                options={[
                  { value: "subscription", label: "Subscription" },
                  { value: "topup", label: "Top-up / credits" },
                  { value: "usage", label: "Usage bill" },
                  { value: "infrastructure", label: "Infrastructure" },
                  { value: "other", label: "Other" },
                ]}
              />
            </Field>
            <Field label="Amount (USD)">
              <Input type="number" min={0} step="0.01" value={String(f.amount_usd)} onChange={(e) => set({ amount_usd: Number(e.target.value) || 0 })} />
            </Field>
            <Field label="Billed">
              <Select
                value={f.billing_period}
                onChange={(e) => set({ billing_period: e.target.value })}
                className="w-full"
                options={[
                  { value: "monthly", label: "Every month" },
                  { value: "yearly", label: "Every year" },
                  { value: "one_time", label: "Once" },
                ]}
              />
            </Field>
            <Field label="Starts">
              <Input type="date" value={f.starts_on} onChange={(e) => set({ starts_on: e.target.value })} />
            </Field>
            <Field label="Ends (optional)">
              <Input type="date" value={f.ends_on || ""} onChange={(e) => set({ ends_on: e.target.value || null })} />
            </Field>
            {f.vendor === "opencode" && f.billing_period !== "one_time" ? (
              <Field label="Usage allowance (USD, optional)" full hint="The dollar budget the plan includes each period, so the dashboard can show how much is used.">
                <Input type="number" min={0} step="0.01" value={f.allowance_usd ?? ""} onChange={(e) => set({ allowance_usd: e.target.value === "" ? null : Number(e.target.value) })} />
              </Field>
            ) : null}
            <Field label="Notes (optional)" full>
              <Input value={f.notes || ""} onChange={(e) => set({ notes: e.target.value })} />
            </Field>
          </div>
        ) : null}
      </Dialog>

      <Dialog
        open={!!confirmDelete}
        onClose={() => setConfirmDelete(null)}
        title="Delete cost?"
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmDelete(null)}>Keep it</Button>
            <Button variant="danger" onClick={remove} disabled={saving}>Delete</Button>
          </>
        }
      >
        <p className="text-[14px] text-[var(--text-secondary)]">
          {confirmDelete?.name} will be removed from every figure on this page. To stop counting it from a date instead, edit it and set an end date.
        </p>
      </Dialog>
    </Section>
  );
}

function Field({ label, hint, full, children }: { label: string; hint?: string; full?: boolean; children: React.ReactNode }) {
  return (
    <label className={`block ${full ? "sm:col-span-2" : ""}`}>
      <span className="mb-1 block text-[12.5px] font-medium text-[var(--text-secondary)]">{label}</span>
      {children}
      {hint ? <span className="mt-1 block text-[11.5px] text-[var(--muted)]">{hint}</span> : null}
    </label>
  );
}

function Failures({ data }: { data: AnalyticsOverview }) {
  if (data.recent_failures.length === 0) return null;
  return (
    <Section title="Recent failed runs" subtitle="The latest runs that ended in an error">
      <ul className="divide-y divide-[var(--border)]">
        {data.recent_failures.map((f) => (
          <li key={f.id} className="flex items-start gap-3 py-2.5 text-[13px]">
            <AlertTriangle size={15} className="mt-0.5 shrink-0 text-[var(--danger)]" aria-label="Failed" />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap gap-x-3 text-[12px] text-[var(--muted)]">
                <Link href={`/executions/${f.id}`} className="hover:text-[var(--text)]">Run #{f.id}</Link>
                <span>{f.user_email || "Unknown user"}</span>
                <span>{relTime(f.created_at)}</span>
              </div>
              <div className="mt-0.5 break-words text-[var(--text-secondary)]">{f.error || "No error message"}</div>
            </div>
          </li>
        ))}
      </ul>
    </Section>
  );
}
