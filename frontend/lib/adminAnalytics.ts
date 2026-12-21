import { api } from "./api";

export type AnalyticsDaily = {
  day: string;
  signups: number;
  active_users: number;
  executions: number;
  failed: number;
  cost_usd: number;
  opencode_cost_usd: number;
  input_tokens: number;
  output_tokens: number;
};

export type AnalyticsOverview = {
  range: { start: string; end: string; days: number; include_mock: boolean };
  users: {
    total: number;
    new: number;
    active: number;
    active_today: number;
    active_7d: number;
    admins: number;
    disabled: number;
    organizations: number;
    by_tier: Record<string, number>;
  };
  activity: {
    executions: number;
    completed: number;
    failed: number;
    success_rate: number | null;
    by_status: Record<string, number>;
    by_mode: Record<string, number>;
    conversations: number;
    user_messages: number;
  };
  usage: {
    input_tokens: number;
    output_tokens: number;
    cached_tokens: number;
    cost_usd: number;
    records: number;
    avg_cost_per_execution: number | null;
  };
  opencode: {
    configured: boolean;
    metered_cost_usd: number;
    input_tokens: number;
    output_tokens: number;
    records: number;
    share_of_usage: number | null;
    plan_monthly_usd: number;
    plan_spend_in_range_usd: number;
    allowance_monthly_usd: number | null;
    metered_this_month_usd: number;
    allowance_used_pct: number | null;
  };
  costs: {
    monthly_burn_usd: number;
    fixed_in_range_usd: number;
    by_vendor_in_range: Record<string, number>;
    metered_usage_in_range_usd: number;
    total_in_range_usd: number;
  };
  revenue: {
    currency: string;
    eur_usd_rate: number;
    subscriptions_by_tier: Record<string, number>;
    list_mrr_eur: number;
    collected_in_range_eur: number;
    collected_in_range_usd: number;
  };
  margin: { revenue_usd: number; costs_usd: number; net_usd: number; cost_per_active_user_usd: number | null };
  daily: AnalyticsDaily[];
  by_model: Array<{ model_id: number | null; name: string; provider: string; records: number; input_tokens: number; output_tokens: number; cost_usd: number }>;
  by_provider: Array<{ provider_id: number | null; name: string; kind: string; is_opencode: boolean; records: number; tokens: number; cost_usd: number }>;
  top_users: Array<{ user_id: number; email: string; executions: number; tokens: number; cost_usd: number }>;
  recent_failures: Array<{ id: number; user_email: string | null; error: string; created_at: string | null }>;
};

export type AnalyticsUserRow = {
  id: number;
  email: string;
  full_name: string | null;
  is_active: boolean;
  is_admin: boolean;
  organization: string | null;
  tier: string;
  created_at: string | null;
  last_active: string | null;
  executions: number;
  failed: number;
  tokens: number;
  cost_usd: number;
  lifetime_cost_usd: number;
};

export type OperatingCostInput = {
  name: string;
  vendor: string;
  category: string;
  amount_usd: number;
  billing_period: string;
  allowance_usd: number | null;
  starts_on: string;
  ends_on: string | null;
  notes: string | null;
};

export type OperatingCost = OperatingCostInput & {
  id: number;
  monthly_equivalent_usd: number;
  is_current: boolean;
};

export function getAnalyticsOverview(days: number, includeMock = false) {
  return api.get<AnalyticsOverview>(`/admin/analytics/overview?days=${days}&include_mock=${includeMock}`);
}

export function getAnalyticsUsers(opts: { days: number; search?: string; sort?: string; includeMock?: boolean }) {
  const p = new URLSearchParams({ days: String(opts.days), sort: opts.sort || "cost", include_mock: String(!!opts.includeMock) });
  if (opts.search?.trim()) p.set("search", opts.search.trim());
  return api.get<{ total: number; users: AnalyticsUserRow[] }>(`/admin/analytics/users?${p.toString()}`);
}

export function listOperatingCosts() {
  return api.get<OperatingCost[]>("/admin/analytics/costs");
}

function costBody(c: OperatingCostInput): OperatingCostInput {
  return {
    name: c.name,
    vendor: c.vendor,
    category: c.category,
    amount_usd: c.amount_usd,
    billing_period: c.billing_period,
    allowance_usd: c.allowance_usd,
    starts_on: c.starts_on,
    ends_on: c.ends_on,
    notes: c.notes,
  };
}

export function createOperatingCost(c: OperatingCostInput) {
  return api.post<OperatingCost>("/admin/analytics/costs", costBody(c));
}

export function updateOperatingCost(id: number, c: OperatingCostInput) {
  return api.put<OperatingCost>(`/admin/analytics/costs/${id}`, costBody(c));
}

export function deleteOperatingCost(id: number) {
  return api.delete<void>(`/admin/analytics/costs/${id}`);
}
