import { api } from "./api";

export type PlatformAlert = {
  id: number;
  key: string;
  severity: "warning" | "critical";
  title: string;
  detail: string | null;
  occurrences: number;
  is_open: boolean;
  opened_at: string | null;
  last_seen_at: string | null;
  acknowledged_at: string | null;
  resolved_at: string | null;
};

export type AlertList = { open: PlatformAlert[]; past: PlatformAlert[]; open_reports: number };

export type OpenCodeStatus = {
  checked_at: string | null;
  keys: Array<{
    label: string;
    state: "live" | "no_plan" | "bad_key" | "unreachable";
    meters: Array<{ window: "rolling" | "weekly" | "monthly"; percent: number; limited: boolean; resets_at: string | null }>;
  }>;
  estimated_balance: { added_usd: number; used_usd: number; left_usd: number } | null;
  threshold: number;
  interval_s: number;
};

export type ProblemReport = {
  id: number;
  user_id: number | null;
  user_email: string | null;
  run_id: number | null;
  message: string;
  page: string | null;
  status: "open" | "resolved";
  created_at: string | null;
};

export type Issues = {
  failed_runs: number;
  errors: Array<{ error: string; example: string; count: number; users_affected: number; user_emails: string[]; last_run_id: number; last_seen: string | null }>;
  reports: ProblemReport[];
  disliked: Array<{ run_id: number | null; user_email: string | null; model: string; rating: number | null; created_at: string | null }>;
};

export type UserDetail = {
  id: number;
  email: string;
  full_name: string | null;
  is_active: boolean;
  is_admin: boolean;
  organization: string | null;
  tier: string;
  created_at: string | null;
  totals: { cost_usd: number; tokens: number; runs: number; failed: number };
  daily: Array<{ day: string; cost_usd: number; runs: number }>;
  by_model: Array<{ name: string; calls: number; tokens: number; cost_usd: number }>;
  recent_runs: Array<{ id: number; status: string; mode: string; cost_usd: number; error: string | null; created_at: string | null }>;
  reports: ProblemReport[];
};

/** Fired after an alert or report changes, so counts elsewhere refresh. */
export const ALERTS_CHANGED = "skept:alerts-changed";
const changed = <T,>(v: T): T => {
  window.dispatchEvent(new Event(ALERTS_CHANGED));
  return v;
};

export const getAlerts = () => api.get<AlertList>("/admin/analytics/alerts");
export const updateAlert = (id: number, action: "acknowledge" | "resolve") =>
  api.post<PlatformAlert>(`/admin/analytics/alerts/${id}/${action}`).then(changed);
export const getOpenCodeStatus = () => api.get<OpenCodeStatus>("/admin/analytics/opencode");
export const checkOpenCode = () => api.post<OpenCodeStatus>("/admin/analytics/opencode/check").then(changed);
export const getIssues = (days: number) => api.get<Issues>(`/admin/analytics/issues?days=${days}`);
export const setReportStatus = (id: number, status: ProblemReport["status"]) =>
  api.patch<ProblemReport>(`/admin/analytics/reports/${id}`, { status }).then(changed);
export const getUserDetail = (id: number, days: number) => api.get<UserDetail>(`/admin/analytics/users/${id}?days=${days}`);
