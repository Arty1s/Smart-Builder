import { api, apiFetch } from "./api";

export type SocialPlatform = {
  key: string;
  label: string;
  max_chars: number;
  max_images: number;
  media_required: boolean;
  allow_images: boolean;
  allow_video: boolean;
  needs_title: boolean;
  page_hint: string;
  login_hint: string;
};

export type SocialAccount = {
  id: number;
  platform: string;
  name: string;
  page_url: string | null;
  status: "logged_out" | "connected" | "needs_login";
  publish_mode: "auto" | "review";
  session_saved_at: string | null;
  last_published_at: string | null;
};

export type LivePurpose = "login" | "test" | "finish" | "publish";

export type LiveState = {
  account_id: number;
  account_name: string;
  platform: string;
  purpose: LivePurpose;
  delivery_id: number | null;
  note: string;
  interactive: boolean;
  logged_in: boolean;
  url: string;
  width: number;
  height: number;
};

export type SocialHubData = {
  platforms: SocialPlatform[];
  accounts: SocialAccount[];
  paused: boolean;
  browser: { online: boolean; session: LiveState | null };
};

export type SocialMedia = { id: string; kind: "image" | "video"; name?: string; size?: number };

export type DeliveryStatus = "pending" | "running" | "waiting" | "published" | "unconfirmed" | "failed";

export type SocialDelivery = {
  id: number;
  account_id: number;
  body_override: string | null;
  status: DeliveryStatus;
  detail: string | null;
  external_url: string | null;
  attempts: number;
  finished_at: string | null;
  submitted: boolean;
};

export type SocialPost = {
  id: number;
  title: string | null;
  body: string;
  link: string | null;
  media: SocialMedia[];
  status: "draft" | "scheduled" | "done" | "cancelled";
  scheduled_at: string | null;
  created_at: string | null;
  deliveries: SocialDelivery[];
};

export type SocialPostInput = {
  title: string | null;
  body: string;
  link: string | null;
  media: string[];
  targets: Array<{ account_id: number; body: string | null }>;
  action: "draft" | "schedule" | "publish";
  scheduled_at: string | null;
};

const BASE = "/admin/social";
const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export const social = {
  hub: () => api.get<SocialHubData>(BASE),
  posts: () => api.get<SocialPost[]>(`${BASE}/posts`),
  setPaused: (paused: boolean) => api.put(`${BASE}/settings`, { paused }),

  createAccount: (a: { platform: string; name: string; page_url: string | null; publish_mode: string }) =>
    api.post<SocialAccount>(`${BASE}/accounts`, a),
  updateAccount: (id: number, a: Partial<Pick<SocialAccount, "name" | "page_url" | "publish_mode">>) =>
    api.patch<SocialAccount>(`${BASE}/accounts/${id}`, a),
  logoutAccount: (id: number) => api.post<SocialAccount>(`${BASE}/accounts/${id}/logout`),
  deleteAccount: (id: number) => api.delete(`${BASE}/accounts/${id}`),

  savePost: (id: number | null, p: SocialPostInput) =>
    id ? api.put<SocialPost>(`${BASE}/posts/${id}`, p) : api.post<SocialPost>(`${BASE}/posts`, p),
  cancelPost: (id: number) => api.post<SocialPost>(`${BASE}/posts/${id}/cancel`),
  deletePost: (id: number) => api.delete(`${BASE}/posts/${id}`),
  retry: (deliveryId: number) => api.post<SocialPost>(`${BASE}/deliveries/${deliveryId}/retry`),
  resolve: (deliveryId: number, outcome: "published" | "not_published") =>
    api.post<SocialPost>(`${BASE}/deliveries/${deliveryId}/resolve`, { outcome }),

  upload: (file: File) =>
    apiFetch<SocialMedia>(`${BASE}/media?name=${encodeURIComponent(file.name)}`, {
      method: "POST",
      body: file,
      headers: { "Content-Type": "application/octet-stream" },
    }),
  mediaUrl: (id: string) => `${API_BASE}${BASE}/media/${id}`,
  screenshotUrl: (deliveryId: number) => `${API_BASE}${BASE}/deliveries/${deliveryId}/screenshot`,

  openSession: (s: { purpose: "login" | "test" | "finish"; account_id?: number; delivery_id?: number }) =>
    api.post<{ session: LiveState }>(`${BASE}/session`, s),
  closeSession: () => api.delete(`${BASE}/session`),
  /** One-use address for the live view; the ticket in it lasts a minute. */
  liveUrl: async () => {
    const { ticket } = await api.post<{ ticket: string }>(`${BASE}/live-ticket`);
    const url = new URL(`${API_BASE}${BASE}/live`, window.location.origin);
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
    url.searchParams.set("ticket", ticket);
    return url.toString();
  },
};

/** Same rules as the server's check_content, so problems show while writing. */
export function contentProblems(p: SocialPlatform, text: string, title: string, media: SocialMedia[]): string[] {
  const out: string[] = [];
  const images = media.filter((m) => m.kind === "image").length;
  const videos = media.length - images;
  // The server counts characters, not UTF-16 units.
  const length = Array.from(text).length;
  if (!text.trim() && !media.length) out.push("needs some text or media");
  if (length > p.max_chars) out.push(`${length - p.max_chars} characters over the limit`);
  if (videos && images) out.push("use images or one video, not both");
  if (videos > 1) out.push("only one video per post");
  if (p.media_required && !media.length) out.push(p.allow_images ? "needs an image or video" : "needs a video");
  if (images && !p.allow_images) out.push("only takes video");
  else if (images > p.max_images) out.push(`takes at most ${p.max_images} image${p.max_images === 1 ? "" : "s"}`);
  if (p.needs_title && !title.trim()) out.push("needs a title");
  return out;
}

const NEEDS_YOU: DeliveryStatus[] = ["waiting", "failed", "unconfirmed"];

export function needsYou(post: SocialPost): boolean {
  return post.deliveries.some((d) => NEEDS_YOU.includes(d.status));
}

export function when(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Value for <input type="datetime-local"> in the viewer's own time zone. */
export function toLocalInput(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

export function errorText(e: unknown): string {
  const raw = e instanceof Error ? e.message : "Something went wrong";
  try {
    const detail = JSON.parse(raw)?.detail;
    if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg).replace(/^Value error, /, "");
  } catch {
    // already plain text
  }
  return raw;
}
