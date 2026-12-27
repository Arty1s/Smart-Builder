import { api } from "./api";

export type MyUsage = {
  month: string;
  spend: { total_cost_usd: number; input_tokens: number; output_tokens: number; cached_tokens: number; record_count: number };
  simulated_records: number;
  usage_by_model: Array<{ model_id: number; name: string; input_tokens: number; output_tokens: number; cost_usd: number; records: number }>;
  daily: Array<{ day: string; cost_usd: number; tokens: number; runs: number }>;
  runs: { total: number; completed: number; failed: number };
  plan: string;
  limit: { cap_usd: number | null; used_pct: number | null; state: "ok" | "near" | "reached" | null };
};

export const getMyUsage = (month: string) => api.get<MyUsage>(`/usage/me?month=${encodeURIComponent(month)}`);

export const reportProblem = (body: { message: string; page?: string; execution_id?: number }) =>
  api.post<{ id: number; status: string }>("/problem-reports", body);
