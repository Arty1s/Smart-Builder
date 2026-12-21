import { api } from "./api";

export type IntegrationField = {
  name: string;
  label: string;
  type: "text" | "password" | "select" | "textarea" | "checkbox";
  required?: boolean;
  secret?: boolean;
  help?: string;
  default?: string | boolean;
  options?: { value: string; label: string }[];
};

export type CatalogItem = {
  kind: string;
  label: string;
  category: string;
  description: string;
  fields: IntegrationField[];
  available: boolean;
  needs?: string;
};

export type Connection = {
  id: number;
  kind: string;
  name: string;
  status: "active" | "pending" | "needs_auth" | "needs_public_url" | "error" | string;
  status_detail?: string | null;
  config: Record<string, any>;
  secrets_set: string[];
  tool_count?: number;
  created_at?: string | null;
  last_used_at?: string | null;
};

export type IntegrationTool = {
  name: string;
  description: string;
  parameters: Record<string, any>;
  side_effects: boolean;
};

export const integrationsApi = {
  catalog: () => api.get<{ integrations: CatalogItem[] }>("/integrations/catalog"),
  list: () => api.get<Connection[]>("/integrations"),
  create: (kind: string, name: string | undefined, data: Record<string, unknown>) =>
    api.post<Connection>("/integrations", { kind, name, data }),
  update: (id: number, name: string | undefined, data: Record<string, unknown>) =>
    api.patch<Connection>(`/integrations/${id}`, { name, data }),
  reconnect: (id: number) => api.post<Connection>(`/integrations/${id}/reconnect`),
  remove: (id: number) => api.delete<{ deleted: boolean }>(`/integrations/${id}`),
  test: (id: number) =>
    api.post<{ result: Record<string, any>; integration: Connection }>(`/integrations/${id}/test`),
  tools: (id: number) => api.get<{ tools: IntegrationTool[] }>(`/integrations/${id}/tools`),
  callTool: (id: number, tool: string, args: Record<string, unknown>) =>
    api.post<{ result: unknown }>(`/integrations/${id}/tools/${encodeURIComponent(tool)}`, { arguments: args }),
};

export function statusLabel(status: string): { text: string; variant: "success" | "warning" | "danger" | "muted" } {
  switch (status) {
    case "active":
      return { text: "Connected", variant: "success" };
    case "needs_public_url":
      return { text: "Send-only", variant: "warning" };
    case "needs_auth":
      return { text: "Needs sign-in", variant: "warning" };
    case "error":
      return { text: "Error", variant: "danger" };
    default:
      return { text: "Pending", variant: "muted" };
  }
}
