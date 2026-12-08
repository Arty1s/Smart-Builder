import { api, ApiError } from "./api";

export type EvidenceLevel =
  | "MEASURED"
  | "VERIFIED_OFFICIAL"
  | "CALCULATED_ESTIMATE"
  | "OBSERVED"
  | "UNKNOWN";

export type Confidence = "low" | "medium" | "high";

export interface Counterfactual {
  competitor: string;
  cost_low_usd: number | null;
  cost_central_usd: number | null;
  cost_high_usd: number | null;
  evidence: EvidenceLevel;
  methodology?: string | null;
  assumptions?: string[] | null;
  source_url?: string | null;
  verification_date?: string | null;
  confidence?: Confidence | null;
  quality_caveat?: string | null;
  is_demo?: boolean;
  model_match?: string | null;
}

export interface SubscriptionImpact {
  competitor?: string;
  fraction_used?: number | null;
  windows_equivalent?: number | null;
  evidence: EvidenceLevel;
  notes?: string | null;
  is_demo?: boolean;
}

export interface ValidationSummary {
  [key: string]: unknown;
}

export interface EfficiencyReport {
  id?: number;
  execution_id: number;
  actual_cost_usd: number | null;
  duration_s?: number | null;
  models_used?: unknown;
  agents_used?: unknown;
  validation_summary?: ValidationSummary | null;
  counterfactuals?: Counterfactual[] | null;
  subscription_impacts?: SubscriptionImpact[] | Record<string, SubscriptionImpact> | null;
  methodology_version?: string | null;
  created_at?: string | null;
  routing_explanation?: string | null;
  is_demo?: boolean;
}

export interface DetailedEfficiencyReport extends EfficiencyReport {
  methodology?: unknown;
  assumptions?: string[] | null;
  sources?: Array<{ name?: string | null; url?: string | null; verification_date?: string | null }> | null;
}

export interface MonthlyReport {
  id?: number;
  organization_id?: number | null;
  user_id?: number | null;
  year_month: string;
  tasks_completed: number;
  models_used?: unknown;
  total_cost_usd: number | null;
  savings_vs_reference?: unknown;
  aggregates?: unknown;
  created_at?: string | null;
  is_demo?: boolean;
}

export async function getEfficiency(executionId: number): Promise<EfficiencyReport> {
  return api.get<EfficiencyReport>(`/executions/${executionId}/efficiency`);
}

export async function getEfficiencyDetailed(executionId: number): Promise<DetailedEfficiencyReport> {
  return api.get<DetailedEfficiencyReport>(`/executions/${executionId}/efficiency/detailed`);
}

export async function getMonthlyReport(month: string): Promise<MonthlyReport | null> {
  try {
    return await api.get<MonthlyReport>(`/reports/monthly?month=${encodeURIComponent(month)}`);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
}
