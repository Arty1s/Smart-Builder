export type User = {
  id: number;
  email: string;
  full_name?: string | null;
  is_active?: boolean;
  is_admin?: boolean;
  organization_id?: number | null;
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
};

export type Conversation = {
  id: number;
  title?: string | null;
  project_id?: number | null;
  pinned?: boolean;
  context?: Record<string, unknown> | null;
};

export type Message = {
  id: number;
  conversation_id: number;
  role: string;
  content?: string | null;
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