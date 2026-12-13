import { api } from "./api";

export interface IntelligencePricing {
  in: number | null;
  out: number | null;
  cached: number | null;
  currency: string | null;
  verified_at: string | null;
}

export interface IntelligenceStats {
  success_rate: number | null;
  n: number;
  p50_ms: number | null;
  p95_ms: number | null;
  avg_cost: number | null;
  cost_per_success: number | null;
  confidence: number | null;
  last_at: string | null;
}

export interface IntelligenceModel {
  id: number;
  name: string;
  provider: string;
  status: string;
  enabled: boolean;
  verified: boolean;
  capabilities: string[];
  context_window: number | null;
  max_output: number | null;
  pricing: IntelligencePricing;
  benchmark: Record<string, number | null> | null;
  benchmark_samples: Record<string, number> | null;
  stats: IntelligenceStats;
}

export interface IntelligenceDecision {
  execution_id: number | null;
  mode: string | null;
  profile: string | null;
  strategy: string | null;
  rationale: string | null;
  estimated_cost: number | null;
  candidates: unknown;
  created_at: string | null;
}

export interface IntelligenceRanking {
  model_id: number | null;
  name: string | null;
  score: number | null;
  components: Record<string, number> | null;
  expected_cost: number | null;
  expected_latency_ms: number | null;
  confidence: number | null;
  assumptions: string[] | null;
  // RU unification labels: simulation pick vs authoritative dispatch-router
  // pick (dry-run). Row 0 is NOT necessarily what dispatch would execute.
  is_ranking_pick?: boolean | null;
  is_router_pick?: boolean | null;
  router_pick_model_id?: string | null;
  router_note?: string | null;
}

export interface IntelligencePolicy {
  id: number;
  name: string;
  profile: string;
  weights: Record<string, unknown> | null;
  thresholds: Record<string, unknown> | null;
  is_default: boolean;
  is_active: boolean;
  version: number | null;
}

export interface IntelligenceSummary {
  models_by_status: Record<string, number>;
  models_total: number;
  providers: { healthy: number; total: number };
  benchmark_samples: number;
  decisions_last_7d: number;
}

export const getIntelligenceModels = () =>
  api.get<IntelligenceModel[]>("/intelligence/models");

export const getIntelligenceDecisions = (limit = 50, executionId?: number) =>
  api.get<IntelligenceDecision[]>(
    `/intelligence/decisions?limit=${limit}${executionId ? `&execution_id=${executionId}` : ""}`
  );

export const getIntelligenceRankings = (domain: string, policy: string) =>
  api.get<IntelligenceRanking[]>(
    `/intelligence/rankings?domain=${encodeURIComponent(domain)}&policy=${encodeURIComponent(policy)}`
  );

export const getIntelligencePolicies = () =>
  api.get<IntelligencePolicy[]>("/intelligence/policies");

export const updateIntelligencePolicy = (id: number, body: Record<string, unknown>) =>
  api.put<IntelligencePolicy>(`/intelligence/policies/${id}`, body);

export const getIntelligenceDiscovery = () =>
  api.get<IntelligenceModel[]>("/intelligence/discovery");

export const setModelLifecycle = (id: number, status: string) =>
  api.post<{ id: number; status: string; lifecycle_status: string }>(
    `/intelligence/models/${id}/lifecycle`,
    { status }
  );

export const getIntelligenceSummary = () =>
  api.get<IntelligenceSummary>("/intelligence/summary");