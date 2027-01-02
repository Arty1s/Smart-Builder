import { api } from "@/lib/api";
import type { BuildLanguage } from "@/lib/canvas";

export type ProjectRole = "owner" | "editor" | "viewer";

export type ShareLink = {
  id: number;
  kind: "chat" | "preview" | "file" | "artifact";
  title: string;
  path: string;
  views: number;
  project_id: number | null;
  conversation_id: number | null;
  artifact_id: number | null;
  project_file_id: number | null;
  created_at: string;
  updated_at: string;
};

export type ShareTarget =
  | { kind: "chat"; conversation_id: number; title?: string }
  | {
      kind: "preview";
      title: string;
      content: string;
      language: BuildLanguage;
      conversation_id?: number;
      project_id?: number;
    }
  | { kind: "file"; project_id: number; project_file_id: number; title: string }
  | { kind: "artifact"; artifact_id: number; title: string };

export type Member = { user_id: number; name: string; email: string | null; role: "editor" | "viewer" };
export type Invite = { id: number; role: "editor" | "viewer"; email: string | null; expires_at: string };
export type People = {
  role: ProjectRole;
  owner: { user_id: number; name: string } | null;
  members: Member[];
  invites: Invite[];
};

export type PublicShare = {
  kind: ShareLink["kind"];
  title: string;
  updated_at: string;
  messages?: { id: number; role: "user" | "assistant"; content: string }[];
  content?: string;
  language?: BuildLanguage;
  file?: { name: string; content_type: string; size: number; text: string | null };
};

export function shareUrl(path: string): string {
  return `${typeof window === "undefined" ? "" : window.location.origin}${path}`;
}

/** Links already made for the same thing. */
export async function existingLinks(target: ShareTarget): Promise<ShareLink[]> {
  const query =
    "conversation_id" in target && target.conversation_id
      ? `?conversation_id=${target.conversation_id}`
      : "project_id" in target && target.project_id
      ? `?project_id=${target.project_id}`
      : "";
  const all = (await api.get<ShareLink[]>(`/shares${query}`)) || [];
  return all.filter((l) => {
    if (l.kind !== target.kind) return false;
    if (target.kind === "file") return l.project_file_id === target.project_file_id;
    if (target.kind === "artifact") return l.artifact_id === target.artifact_id;
    if (target.kind === "preview" && !target.conversation_id) return l.conversation_id === null;
    return true;
  });
}
