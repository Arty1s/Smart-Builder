import { isPublicRoute } from "./publicRoutes";
import type {
  ApiKeyCreated,
  ApiKeyPublic,
  AuthSession,
  BillingMutation,
  BillingPlansResponse,
  ContextPreview,
  Invoice,
  MemoryDocument,
  MemorySearchHit,
  MetricsSnapshot,
  ProviderMetric,
  Subscription,
  TraceSpan,
  UsageSummary,
} from "./types";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export class ApiError extends Error {
  status: number;
  retryAfter?: number;
  body?: string;
  constructor(message: string, status: number, retryAfter?: number, body?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.retryAfter = retryAfter;
    this.body = body;
  }
}

let inMemoryToken: string | null = null;

export function getToken(): string | null {
  return inMemoryToken;
}

export function setToken(token: string | null) {
  inMemoryToken = token;
}

export function getCsrfToken(): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]+)/);
  if (!match) return null;
  try {
    return decodeURIComponent(match[1]);
  } catch {
    return match[1];
  }
}

const MUTATING = new Set(["POST", "PUT", "PATCH", "DELETE"]);

export async function apiFetch<T = unknown>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getToken();
  const method = (options.method || "GET").toUpperCase();
  const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;
  const headers: Record<string, string> = {
    ...(isFormData ? {} : { "Content-Type": "application/json" }),
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (MUTATING.has(method)) {
    const csrf = getCsrfToken();
    if (csrf && !headers["X-CSRF-Token"]) headers["X-CSRF-Token"] = csrf;
  }

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { ...options, headers, credentials: "include" });
  } catch (err) {
    throw new ApiError(
      "Offline or network error",
      0,
      undefined,
      err instanceof Error ? err.message : String(err)
    );
  }

  if (res.status === 401) {
    if (typeof window !== "undefined") {
      // The 404 page can sit at any address, so it marks itself as public.
      const isPublic =
        isPublicRoute(window.location.pathname) || document.querySelector("[data-public-page]") !== null;
      if (!isPublic) {
        try {
          window.location.replace("/login");
        } catch {
          // jsdom / restricted environments may not implement navigation
        }
      }
    }
  }

  if (!res.ok) {
    const text = await res.text().catch(() => "");
    let message = text || `HTTP ${res.status}`;
    try {
      const parsed = JSON.parse(text);
      if (parsed && typeof parsed.detail === "string") message = parsed.detail;
    } catch {
      // keep raw text
    }
    const retryAfterHeader = res.headers.get("Retry-After");
    const retryAfter = retryAfterHeader ? Number(retryAfterHeader) : undefined;
    if (res.status === 429) {
      const seconds = Number.isFinite(retryAfter) ? retryAfter : undefined;
      message = seconds
        ? `${message} (retry after ${seconds}s)`
        : `${message} (rate limited)`;
    }
    if (res.status === 403) {
      message = message || "You are not entitled to this action";
    }
    throw new ApiError(message, res.status, retryAfter, text);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  get: <T = unknown>(path: string) => apiFetch<T>(path),
  post: <T = unknown>(path: string, body?: unknown) => {
    const isFd = typeof FormData !== "undefined" && body instanceof FormData;
    return apiFetch<T>(path, {
      method: "POST",
      body: (body === undefined || body === null
        ? undefined
        : isFd
        ? (body as any)
        : JSON.stringify(body)) as any,
    });
  },
  patch: <T = unknown>(path: string, body?: unknown) => {
    const isFd = typeof FormData !== "undefined" && body instanceof FormData;
    return apiFetch<T>(path, {
      method: "PATCH",
      body: (body === undefined || body === null
        ? undefined
        : isFd
        ? (body as any)
        : JSON.stringify(body)) as any,
    });
  },
  put: <T = unknown>(path: string, body?: unknown) => {
    const isFd = typeof FormData !== "undefined" && body instanceof FormData;
    return apiFetch<T>(path, {
      method: "PUT",
      body: (body === undefined || body === null
        ? undefined
        : isFd
        ? (body as any)
        : JSON.stringify(body)) as any,
    });
  },
  delete: <T = unknown>(path: string) => apiFetch<T>(path, { method: "DELETE" }),
};

export async function downloadArtifact(artifactId: number, filename?: string): Promise<void> {
  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(`${API_BASE}/artifacts/${artifactId}/download`, {
    credentials: "include",
    headers,
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new ApiError(text || `HTTP ${res.status}`, res.status);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename || `artifact-${artifactId}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export async function fetchArtifact(artifactId: number): Promise<any> {
  return api.get(`/artifacts/${artifactId}`);
}

// ---------------------------------------------------------------------------
// Typed helpers for the integration endpoints. These are thin wrappers around
// `api` so cookie auth + CSRF handling stays in one place (no new fetch paths).
// ---------------------------------------------------------------------------

// Project memory
export const listMemoryDocuments = (projectId: number) =>
  api.get<MemoryDocument[]>(`/projects/${projectId}/documents`);

export const createMemoryDocument = (
  projectId: number,
  body: { name: string; content: string; content_type?: string }
) => api.post<MemoryDocument>(`/projects/${projectId}/documents`, body);

export const deleteMemoryDocument = (projectId: number, documentId: number) =>
  api.delete<void>(`/projects/${projectId}/documents/${documentId}`);

export const searchMemory = (projectId: number, query: string, k = 8) =>
  api.post<MemorySearchHit[]>(`/projects/${projectId}/search`, { query, k });

export const getContextPreview = (
  projectId: number,
  task: string,
  budgetTokens = 3000
) =>
  api.get<ContextPreview>(
    `/projects/${projectId}/context-preview?task=${encodeURIComponent(task)}&budget_tokens=${budgetTokens}`
  );

// Sessions / auth lifecycle
export const listSessions = () => api.get<AuthSession[]>("/auth/sessions");
export const revokeSession = (sessionId: number) =>
  api.delete<{ status: string; revoked?: boolean }>(`/auth/sessions/${sessionId}`);
export const revokeAllSessions = () =>
  api.post<{ status: string; revoked_sessions?: number }>("/auth/sessions/revoke-all");
export const requestPasswordReset = (email: string) =>
  api.post<{ status: string; message?: string; email_enabled?: boolean; dev_token?: string | null }>(
    "/auth/request-password-reset",
    { email }
  );
export const resetPassword = (token: string, newPassword: string) =>
  api.post<{ status: string; revoked_sessions?: number; revoked_refresh?: number }>(
    "/auth/reset-password",
    { token, new_password: newPassword }
  );
export const verifyEmail = (token: string) =>
  api.post<{ status: string; verified?: boolean }>("/auth/verify-email", { token });
export const confirmEmailVerification = (token: string) =>
  api.post<{ status: string; verified?: boolean }>("/auth/email-verification/confirm", { token });
export const requestEmailVerification = () =>
  api.post<{ status: string; sent?: boolean; email_enabled?: boolean; message?: string }>(
    "/auth/email-verification/request"
  );

// API keys (dashboard-only, never /api/v1)
export const listApiKeys = () => api.get<ApiKeyPublic[]>("/keys");
export const createApiKey = (name: string, scopes: string[]) =>
  api.post<ApiKeyCreated>("/keys", { name, scopes });
export const rotateApiKey = (keyId: number) =>
  api.post<ApiKeyCreated>(`/keys/${keyId}/rotate`);
export const deleteApiKey = (keyId: number) =>
  api.delete<{ status: string; revoked?: boolean }>(`/keys/${keyId}`);

// Billing (test mode by default)
export const listBillingPlans = () => api.get<BillingPlansResponse>("/billing/plans");
export const getSubscription = () => api.get<Subscription>("/billing/subscription");
export const subscribePlan = (plan: string) =>
  api.post<BillingMutation>("/billing/subscribe", { plan });
export const changePlan = (plan: string) =>
  api.post<BillingMutation>("/billing/change-plan", { plan });
export const cancelSubscription = () => api.post<BillingMutation>("/billing/cancel");
export const reactivateSubscription = () => api.post<BillingMutation>("/billing/reactivate");
export const listInvoices = () =>
  api.get<{ invoices: Invoice[]; provisional?: boolean; test_mode?: boolean }>(
    "/billing/invoices"
  );
export const getUsageSummary = () => api.get<UsageSummary>("/billing/usage-summary");

// Observability (read-only)
export const getTraces = (limit = 200) =>
  api.get<{ traces: TraceSpan[]; count: number }>(`/metrics/traces?limit=${limit}`);
export const getProviderMetrics = () =>
  api.get<{ providers: Record<string, ProviderMetric> }>("/metrics/providers");
export const getMetrics = () => api.get<MetricsSnapshot>("/metrics");

// Artifacts: GET /artifacts/{id}/url returns a download URL (signed for S3,
// otherwise a relative URL for /artifacts/{id}/download).
export const getArtifactUrl = (artifactId: number) =>
  api.get<{ url: string; signed_url?: string }>(`/artifacts/${artifactId}/url`);

// Project files (multipart). CSRF handling stays in apiFetch for mutating calls.
export interface ProjectFile {
  id: number;
  name: string;
  folder?: string | null;
  size?: number | null;
  content_type?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  version?: number | null;
}

export interface ProjectFileVersion {
  version: number;
  size?: number | null;
  sha256?: string | null;
  created_at?: string | null;
  execution_id?: number | string | null;
  note?: string | null;
}

export const listProjectFiles = (projectId: number) =>
  api.get<ProjectFile[] | { files?: ProjectFile[] }>(`/projects/${projectId}/files`);

export const uploadProjectFile = (projectId: number, file: File, folder?: string) => {
  const form = new FormData();
  form.append("file", file);
  if (folder && folder.trim()) form.append("folder", folder.trim());
  return api.post<ProjectFile>(`/projects/${projectId}/files`, form);
};

export const renameProjectFile = (projectId: number, fileId: number, body: { name?: string; folder?: string | null }) =>
  api.patch<ProjectFile>(`/projects/${projectId}/files/${fileId}`, body);

export const deleteProjectFile = (projectId: number, fileId: number) =>
  api.delete<void>(`/projects/${projectId}/files/${fileId}`);

export async function downloadProjectFile(projectId: number, fileId: number, filename?: string): Promise<void> {
  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(`${API_BASE}/projects/${projectId}/files/${fileId}/download`, {
    credentials: "include",
    headers,
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new ApiError(text || `HTTP ${res.status}`, res.status);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename || `file-${fileId}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

// Project file versions / rollback / replace (defensive; backend may vary).
export const listProjectFileVersions = (projectId: number, fileId: number) =>
  api.get<ProjectFileVersion[] | { versions?: ProjectFileVersion[] }>(
    `/projects/${projectId}/files/${fileId}/versions`
  );

export const rollbackProjectFile = (projectId: number, fileId: number, version: number) =>
  api.post<ProjectFile>(`/projects/${projectId}/files/${fileId}/rollback`, { version });

export const replaceProjectFileContent = (
  projectId: number,
  fileId: number,
  file: File,
  expectedVersion?: number | null
) => {
  const form = new FormData();
  form.append("file", file);
  if (expectedVersion !== undefined && expectedVersion !== null) {
    form.append("expected_version", String(expectedVersion));
  }
  return api.put<ProjectFile>(`/projects/${projectId}/files/${fileId}/content`, form);
};

export async function fetchProjectFileBlob(projectId: number, fileId: number): Promise<string | null> {
  if (typeof window === "undefined") return null;
  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  try {
    const res = await fetch(`${API_BASE}/projects/${projectId}/files/${fileId}/download`, {
      credentials: "include",
      headers,
    });
    if (!res.ok) return null;
    const blob = await res.blob();
    return URL.createObjectURL(blob);
  } catch {
    return null;
  }
}

// Aliases for compatibility with various naming conventions.
export const fetchProjectFileObjectUrl = fetchProjectFileBlob;
export const getProjectFileDownloadUrl = (projectId: number, fileId: number) =>
  `${API_BASE}/projects/${projectId}/files/${fileId}/download`;