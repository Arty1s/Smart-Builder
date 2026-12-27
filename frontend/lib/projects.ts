import type { Project, ProjectType } from "@/lib/types";
import { getToken } from "@/lib/api";

export const PROJECT_TYPES: ProjectType[] = [
  "General",
  "Website",
  "Application",
  "Coding",
  "Research",
  "Writing",
  "Data analysis",
  "Design",
  "Automatic",
];

export const PROJECT_TYPE_LABEL: Record<string, string> = {
  General: "General",
  Website: "Website",
  Application: "Application",
  Coding: "Coding",
  Research: "Research",
  Writing: "Writing",
  "Data analysis": "Data analysis",
  Design: "Design",
  Automatic: "Automatic",
};

export const PROJECT_ICONS = [
  "Folder",
  "Globe",
  "Code",
  "BookOpen",
  "Pen",
  "Database",
  "Palette",
  "Briefcase",
  "Sparkles",
  "Rocket",
] as const;

export function projectType(p: Project): string {
  const raw = (p.type || "").toString().trim().toLowerCase();
  const labels: Record<string, string> = {
    general: "General",
    website: "Website",
    application: "Application",
    coding: "Coding",
    research: "Research",
    writing: "Writing",
    data: "Data analysis",
    "data analysis": "Data analysis",
    design: "Design",
  };
  return labels[raw] || "General";
}

/** Map a UI display label to the backend enum value we accept. */
export function toApiProjectType(label: string | null | undefined): string | null {
  const key = (label || "").trim().toLowerCase();
  const map: Record<string, string> = {
    general: "general",
    website: "website",
    application: "application",
    coding: "coding",
    research: "research",
    writing: "writing",
    "data analysis": "data",
    data: "data",
    design: "design",
  };
  // "Automatic" lets the backend keep its default classification.
  return map[key] ?? null;
}

export function isFavorite(p: Project): boolean {
  if (typeof p.is_favorite === "boolean") return p.is_favorite;
  // local fallback
  try {
    return localStorage.getItem(`skept:project:fav:${p.id}`) === "1";
  } catch {
    return false;
  }
}

export function isArchived(p: Project): boolean {
  if (typeof p.is_archived === "boolean") return p.is_archived;
  try {
    return localStorage.getItem(`skept:project:arch:${p.id}`) === "1";
  } catch {
    return false;
  }
}

export function setLocalFlag(id: number, key: "fav" | "arch", value: boolean) {
  try {
    localStorage.setItem(`skept:project:${key}:${id}`, value ? "1" : "0");
  } catch {
    // ignore
  }
}

export function relativeTime(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  const diff = Date.now() - d.getTime();
  const sec = Math.round(diff / 1000);
  if (sec < 60) return "just now";
  const min = Math.round(sec / 60);
  if (min < 60) return `${min}m ago`;
  const hr = Math.round(min / 60);
  if (hr < 24) return `${hr}h ago`;
  const day = Math.round(hr / 24);
  if (day < 30) return `${day}d ago`;
  const mon = Math.round(day / 30);
  if (mon < 12) return `${mon}mo ago`;
  const yr = Math.round(mon / 12);
  return `${yr}y ago`;
}

export function apiBase(): string {
  return process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
}

export async function fetchProjectThumbnail(projectId: number): Promise<string | null> {
  if (typeof window === "undefined") return null;
  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  try {
    const res = await fetch(`${apiBase()}/projects/${projectId}/thumbnail`, {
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

export async function fetchArtifactBlob(artifactId: number): Promise<string | null> {
  if (typeof window === "undefined") return null;
  const token = getToken();
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  try {
    const res = await fetch(`${apiBase()}/artifacts/${artifactId}/download`, {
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

export function isImageContentType(ct?: string | null): boolean {
  return !!ct && ct.toLowerCase().startsWith("image/");
}

export function deriveLanguageHint(name?: string | null): string | null {
  if (!name) return null;
  const m = name.toLowerCase().match(/\.([a-z0-9]+)$/);
  if (!m) return null;
  const ext = m[1];
  const map: Record<string, string> = {
    ts: "TypeScript",
    tsx: "TypeScript",
    js: "JavaScript",
    jsx: "JavaScript",
    py: "Python",
    go: "Go",
    rs: "Rust",
    java: "Java",
    rb: "Ruby",
    cpp: "C++",
    c: "C",
    cs: "C#",
    php: "PHP",
    swift: "Swift",
    kt: "Kotlin",
  };
  return map[ext] || null;
}

export function mergeProject(p: Project, patch: Partial<Project>): Project {
  return { ...p, ...patch };
}