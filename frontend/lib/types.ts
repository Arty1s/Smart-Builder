export type User = {
  id: number;
  email: string;
  full_name?: string | null;
  is_active?: boolean;
  is_admin?: boolean;
  organization_id?: number | null;
  // Migration 0007: returned by /auth/me. Absent on legacy databases.
  is_verified?: boolean;
  // Dev-only (ALLOW_DEV_DEFAULTS): raw token returned by /auth/register.
  verification_token?: string | null;
};

export type TokenResponse = { access_token: string; token_type?: string };

export type ProjectType =
  | "General"
  | "Website"
  | "Application"
  | "Coding"
  | "Research"
  | "Writing"
  | "Data analysis"
  | "Design"
  | "Automatic";

export type Project = {
  id: number;
  name: string;
  description?: string | null;
  instructions?: string | null;
  type?: ProjectType | string | null;
  is_favorite?: boolean | null;
  is_archived?: boolean | null;
  icon?: string | null;
  organization_id?: number | null;
  user_id?: number | null;
  created_at?: string | null;
  updated_at?: string | null;
  /** What the signed-in person may do in it. */
  role?: "owner" | "editor" | "viewer";
  owner_name?: string | null;
  member_count?: number;
};

export type Conversation = {
  id: number;
  title?: string | null;
  project_id?: number | null;
  user_id?: number | null;
  /** Who started it. Only filled in for a project's chats. */
  author_name?: string | null;
  created_at?: string | null;
  pinned?: boolean;
  context?: Record<string, unknown> | null;
};

export type Message = {
  id: number;
  conversation_id: number;
  role: string;
  content?: string | null;
  execution_id?: number | null;
  author_id?: number | null;
  author_name?: string | null;
  created_at?: string | null;
};

export type Provider = {
  id: number;
  name: string;
  kind: string;
  base_url?: string | null;
  is_enabled: boolean;
  is_healthy: boolean;
  is_mock: boolean;
  extra?: Record<string, unknown> | null;
  organization_id?: number | null;
};

export type Model = {
  id: number;
  provider_id: number;
  name: string;
  display_name?: string | null;
  is_enabled: boolean;
  is_verified?: boolean;
  is_mock?: boolean;
  verification_date?: string | null;
  context_window?: number | null;
  max_output_tokens?: number | null;
  supports_tools?: boolean;
  supports_vision?: boolean;
  extra?: Record<string, unknown> | null;
};

export type Execution = {
  id: number;
  status: string;
  mode: string;
  profile: string;
  prompt?: string | null;
  budget?: number | null;
  total_cost?: number | null;
  error?: string | null;
  routing_explanation?: string | null;
  project_id?: number | null;
  conversation_id?: number | null;
  created_at?: string | null;
  updated_at?: string | null;
  tasks?: any[] | null;
  metadata?: Record<string, unknown> | null;
};

export type ExecutionEvent = {
  id: number;
  execution_id: number;
  event_type: string;
  payload?: Record<string, unknown> | null;
  sequence: number;
  created_at?: string | null;
};

export type Workspace = {
  id: number;
  name: string;
  path?: string | null;
  project_id?: number | null;
};

export type Entitlement = {
  id?: number | null;
  organization_id?: number | null;
  user_id?: number | null;
  tier: string;
  allowed_modes?: string[] | null;
  limits?: Record<string, unknown> | null;
};

// ---------------------------------------------------------------------------
// Project memory (POST/GET/DELETE /projects/{id}/documents, /search,
// GET /projects/{id}/context-preview)
// ---------------------------------------------------------------------------
export type MemoryDocument = {
  id: number;
  name: string;
  content_type?: string | null;
  source?: string | null;
  status?: string | null;
  token_count?: number | null;
  project_id?: number | null;
  // The list endpoint currently does NOT return created_at; only show it when present.
  created_at?: string | null;
};

export type MemorySearchHit = {
  chunk_id: number;
  document_id?: number | null;
  name?: string | null;
  text: string;
  score: number;
  project_id?: number | null;
};

export type ContextSegment = {
  kind: string;
  text: string;
  tokens: number;
  chunk_id?: number | null;
  document_id?: number | null;
  score?: number | null;
};

export type ContextPreview = {
  project_id?: number | null;
  segments: ContextSegment[];
  tokens_used: number;
  budget_tokens: number;
  excluded: Array<{ kind: string; tokens?: number; reason: string }>;
  memory_used?: boolean;
};

// ---------------------------------------------------------------------------
// Sessions, API keys, billing and observability
// ---------------------------------------------------------------------------
export type AuthSession = {
  id: number;
  session_id?: string | null;
  user_agent?: string | null;
  ip?: string | null;
  created_at?: string | null;
  last_seen_at?: string | null;
  revoked_at?: string | null;
};

export type ApiKeyPublic = {
  id: number;
  name: string;
  key_prefix: string;
  scopes: string[];
  is_active?: boolean;
  last_used_at?: string | null;
  created_at?: string | null;
  revoked_at?: string | null;
};

export type ApiKeyCreated = ApiKeyPublic & {
  // Only present in the create/rotate response; shown once and never persisted.
  secret: string;
};

export type BillingPlan = {
  name: string;
  plan: string;
  tier?: string;
  price_eur: number;
  modes: string[];
  provisional?: boolean;
};

export type BillingPlansResponse = {
  plans: BillingPlan[];
  provisional?: boolean;
  unvalidated?: boolean;
};

export type Subscription = {
  organization_id?: number | null;
  tier: string;
  plan?: string;
  status: string;
  provider?: string | null;
  provider_ref?: string | null;
  cancel_at_period_end?: boolean;
  current_period_end?: string | null;
  expired?: boolean;
  access_allowed?: boolean;
  test_mode?: boolean;
  billing_enabled?: boolean;
};

export type BillingReceipt = { test_mode?: boolean; receipt_id?: string; [key: string]: unknown };

export type BillingMutation = {
  receipt?: BillingReceipt;
  subscription: Subscription;
  test_mode?: boolean;
};

export type Invoice = {
  id: number;
  organization_id?: number | null;
  user_id?: number | null;
  period_start?: string | null;
  period_end?: string | null;
  amount_eur: number;
  status?: string | null;
  provider_ref?: string | null;
  created_at?: string | null;
};

export type UsageSummary = {
  organization_id?: number | null;
  period_start?: string | null;
  period_end?: string | null;
  tokens?: number;
  total_tokens?: number;
  input_tokens?: number;
  output_tokens?: number;
  cached_tokens?: number;
  estimated_cost?: number;
  total_cost?: number;
  executions?: number;
  executions_count?: number;
  records?: number;
  test_mode?: boolean;
};

export type TraceSpan = {
  trace_id?: string | null;
  name: string;
  kind?: string;
  started?: number | null;
  duration_ms?: number;
  status?: string;
  attrs?: Record<string, unknown>;
  correlation_id?: string | null;
  error?: string | null;
};

export type ProviderMetric = {
  provider: string;
  count?: number;
  requests?: number;
  failures?: number;
  errors?: number;
  avg_latency_ms?: number;
  [key: string]: unknown;
};

export type MetricsSnapshot = {
  counters?: Record<string, number>;
  gauges?: Record<string, unknown>;
  ratelimit_backend?: string;
  storage?: { backend?: string; ok?: boolean; detail?: string | null } | null;
  traces_count?: number;
  [key: string]: unknown;
};