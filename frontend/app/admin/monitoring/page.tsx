"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { Activity, AlertTriangle, CheckCircle2, RefreshCw } from "lucide-react";
import AdminGate from "@/components/admin/AdminGate";
import { Meter, Section, Stat, relTime, usd } from "@/components/admin/shared";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import ErrorBanner from "@/components/ui/ErrorBanner";
import PageHeader from "@/components/ui/PageHeader";
import Spinner from "@/components/ui/Spinner";
import {
  checkOpenCode,
  getAlerts,
  getOpenCodeStatus,
  updateAlert,
  type AlertList,
  type OpenCodeStatus,
  type PlatformAlert,
} from "@/lib/adminMonitor";

const WINDOW_LABEL = { rolling: "5-hour limit", weekly: "Weekly limit", monthly: "Monthly limit" };

export default function MonitoringPage() {
  return <AdminGate><Monitoring /></AdminGate>;
}

function Monitoring() {
  const [alerts, setAlerts] = useState<AlertList | null>(null);
  const [oc, setOc] = useState<OpenCodeStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = useCallback(async (first?: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await first?.();
      const [a, o] = await Promise.all([getAlerts(), getOpenCodeStatus()]);
      setAlerts(a);
      setOc(o);
    } catch (err: any) {
      setError(err?.message || "Could not load monitoring");
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    run();
  }, [run]);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Internal"
        title="Monitoring"
        description="What needs attention right now, and how much OpenCode we have left."
        icon={<Activity size={20} />}
        actions={
          <Button variant="secondary" onClick={() => run(checkOpenCode)} disabled={busy}>
            <RefreshCw size={15} className={busy ? "animate-spin" : ""} /> Check now
          </Button>
        }
      />
      {error && <ErrorBanner message={error} />}
      {!alerts || !oc ? (
        error ? null : <div className="flex justify-center py-20"><Spinner /></div>
      ) : (
        <>
          <Section title="Open alerts" subtitle="Alerts close by themselves once the cause is gone. Admins see new ones on every page.">
            {alerts.open.length === 0 ? (
              <p className="flex items-center gap-2 text-[13.5px] text-[var(--text-secondary)]">
                <CheckCircle2 size={16} className="text-[var(--success)]" /> Nothing needs attention.
              </p>
            ) : (
              <ul className="space-y-3">
                {alerts.open.map((a) => (
                  <AlertRow key={a.id} alert={a} busy={busy} onAction={(action) => run(() => updateAlert(a.id, action))} />
                ))}
              </ul>
            )}
          </Section>
          <OpenCode status={oc} />
          {alerts.past.length > 0 ? (
            <Section title="Past alerts" subtitle="The last 20 that were closed">
              <ul className="divide-y divide-[var(--border)] text-[13px]">
                {alerts.past.map((a) => (
                  <li key={a.id} className="flex flex-wrap justify-between gap-x-4 py-2">
                    <span>{a.title}</span>
                    <span className="text-[var(--muted)]">Closed {relTime(a.resolved_at).toLowerCase()}</span>
                  </li>
                ))}
              </ul>
            </Section>
          ) : null}
        </>
      )}
    </div>
  );
}

function AlertRow({ alert: a, busy, onAction }: { alert: PlatformAlert; busy: boolean; onAction: (action: "acknowledge" | "resolve") => void }) {
  const critical = a.severity === "critical";
  return (
    <li className={`flex flex-wrap items-start gap-3 rounded-xl border p-4 ${critical ? "border-red-500/40 bg-red-500/5" : "border-[var(--warning-line)] bg-[var(--warning-bg)]"}`}>
      <AlertTriangle size={17} className={`mt-0.5 shrink-0 ${critical ? "text-[var(--danger)]" : "text-[var(--warning)]"}`} />
      <div className="min-w-0 flex-1 basis-60">
        <div className="flex flex-wrap items-center gap-2 text-[14px] font-semibold">
          {a.title}
          <Badge variant={critical ? "danger" : "warning"}>{critical ? "Critical" : "Warning"}</Badge>
          {a.acknowledged_at ? <Badge variant="muted">Seen</Badge> : null}
        </div>
        <p className="mt-1 text-[13px] text-[var(--text-secondary)]">{a.detail}</p>
        <p className="mt-1.5 text-[12px] text-[var(--muted)]">Opened {relTime(a.opened_at).toLowerCase()}, last seen {relTime(a.last_seen_at).toLowerCase()}</p>
      </div>
      <div className="flex gap-2">
        {!a.acknowledged_at ? <Button size="sm" variant="secondary" disabled={busy} onClick={() => onAction("acknowledge")}>Mark as seen</Button> : null}
        {/* Alerts from the regular check would reopen, so only those from refused calls can be closed by hand. */}
        {a.key.startsWith("opencode-call:") ? <Button size="sm" variant="ghost" disabled={busy} onClick={() => onAction("resolve")}>Fixed</Button> : null}
      </div>
    </li>
  );
}

function OpenCode({ status }: { status: OpenCodeStatus }) {
  const est = status.estimated_balance;
  return (
    <Section
      title="OpenCode"
      subtitle={`Checked ${status.checked_at ? relTime(status.checked_at).toLowerCase() : "never"}, then every ${Math.round(status.interval_s / 60)} minutes. Warns at ${Math.round(status.threshold * 100)}%.`}
      actions={<a href="https://opencode.ai/console" target="_blank" rel="noreferrer" className="text-[13px] font-medium text-[var(--accent-text)] hover:underline">OpenCode console</a>}
    >
      {status.keys.length === 0 ? (
        <p className="text-[13.5px] text-[var(--text-secondary)]">
          No OpenCode key is set up, so there is nothing to watch yet. Set OPENCODE_API_KEY on the server, or add an OpenCode provider under <Link href="/admin" className="text-[var(--accent-text)] hover:underline">Setup</Link>.
        </p>
      ) : (
        <div className="space-y-5">
          {status.keys.map((k) => (
            <div key={k.label}>
              <div className="mb-2 flex flex-wrap items-center gap-2 text-[13px] font-medium">
                {k.label}
                {k.state === "live" ? <Badge variant="success">Go plan</Badge> : null}
                {k.state === "no_plan" ? <Badge>Pay as you go</Badge> : null}
                {k.state === "bad_key" ? <Badge variant="danger">Key rejected</Badge> : null}
                {k.state === "unreachable" ? <Badge variant="warning">Could not check{k.meters.length ? ", showing the last result" : ""}</Badge> : null}
              </div>
              {k.meters.length > 0 ? (
                <div className="grid gap-3 sm:grid-cols-3">
                  {k.meters.map((m) => (
                    <div key={m.window} className="rounded-xl border border-[var(--border)] bg-[var(--panel-2)] p-3">
                      <div className="text-[12px] text-[var(--muted)]">{WINDOW_LABEL[m.window]}</div>
                      <div className="mb-2 mt-1 text-[18px] font-semibold tabular-nums">{Math.round(m.percent)}% used</div>
                      <Meter value={m.limited ? 1 : m.percent / 100} label={`${WINDOW_LABEL[m.window]} used`} />
                      {m.resets_at ? <div className="mt-2 text-[11.5px] text-[var(--muted)]">Resets {new Date(m.resets_at).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</div> : null}
                    </div>
                  ))}
                </div>
              ) : null}
              {k.state === "no_plan" ? (
                <p className="text-[13px] text-[var(--text-secondary)]">
                  OpenCode does not share its credit balance, so you are alerted the moment a paid call is refused for lack of credit. Turn on Auto top-up in its console to avoid that.
                </p>
              ) : null}
            </div>
          ))}
        </div>
      )}
      {est ? (
        <div className="mt-5 grid gap-3 sm:grid-cols-3">
          <Stat label="Credit left (estimate)" value={usd(Math.max(est.left_usd, 0))} hint="Top-ups minus metered usage" />
          <Stat label="Top-ups entered" value={usd(est.added_usd)} hint="From Operating costs" />
          <Stat label="Used since the first top-up" value={usd(est.used_usd)} hint="At list price" />
        </div>
      ) : null}
    </Section>
  );
}
