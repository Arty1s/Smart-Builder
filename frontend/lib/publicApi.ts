import { getCsrfToken } from "./api";

/**
 * Unauthenticated calls used by the marketing site (/public/*).
 * Plain fetch: no auth headers, no login redirect on errors. The CSRF header is
 * sent when the cookie exists, because a signed-in visitor's cookies make the
 * API require it on every POST.
 */

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export type RoutePreview = {
  category: string | null;
  domain: string | null;
  complexity: number | null;
  capabilities: string[];
  deliverable: string | null;
  needs_validation: boolean;
  mode: string;
  strategy_rationale: string | null;
  expected_quality: number | null;
  expected_cost_usd: number | null;
  expected_latency_s: number | null;
  models: { model: string; score: number; cost_estimate_usd: number; selected: boolean }[];
  explanation: string;
  candidate_count: number;
};

export type TrialAnswer = { model: string; answer: string; free: boolean };

export type PublicStats = {
  providers: string[];
  model_count: number;
  completed_runs: number;
  receipts: number;
  median_saving_pct: number | null;
};

export class PublicApiError extends Error {
  constructor(public status: number, public detail: string) {
    super(detail);
  }
}

type Mock = { route?: RoutePreview; trial?: TrialAnswer; stats?: PublicStats };

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  // The static design preview has no API; it can inject sample data.
  const mock = (globalThis as { __SKEPT_PUBLIC_MOCK__?: Mock }).__SKEPT_PUBLIC_MOCK__;
  if (mock) {
    await new Promise((r) => setTimeout(r, path === "/public/try" ? 1400 : 500));
    const key = path === "/public/route" ? "route" : path === "/public/try" ? "trial" : "stats";
    const v = mock[key as keyof Mock];
    if (!v) throw new PublicApiError(503, "unavailable");
    return v as T;
  }
  const csrf = getCsrfToken();
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(csrf ? { "X-CSRF-Token": csrf } : {}), ...(init?.headers || {}) },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body?.detail === "string" ? body.detail : detail;
    } catch {}
    throw new PublicApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export type ContactTopic = "question" | "account" | "privacy" | "business" | "bug";
export type ContactInput = { name: string; email: string; topic: ContactTopic; message: string; website: string };

export const publicApi = {
  route: (prompt: string) => call<RoutePreview>("/public/route", { method: "POST", body: JSON.stringify({ prompt }) }),
  trial: (prompt: string) => call<TrialAnswer>("/public/try", { method: "POST", body: JSON.stringify({ prompt }) }),
  contact: (input: ContactInput) => call<{ ok: boolean }>("/public/contact", { method: "POST", body: JSON.stringify(input) }),
  newsletterSignup: (input: { email: string; website: string }) =>
    call<{ ok: boolean }>("/public/newsletter", { method: "POST", body: JSON.stringify(input) }),
  newsletterConfirm: (token: string) =>
    call<{ ok: boolean }>("/public/newsletter/confirm", { method: "POST", body: JSON.stringify({ token }) }),
  newsletterUnsubscribe: (token: string) =>
    call<{ ok: boolean }>(`/public/newsletter/unsubscribe?token=${encodeURIComponent(token)}`, { method: "POST" }),
  stats: () => call<PublicStats>("/public/stats"),
};
