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
  session_saved_at: string | null;
  last_published_at: string | null;
};

export type LivePurpose = "login" | "finish";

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
  browser: { online: boolean; session: LiveState | null };
};

export type SocialMedia = { id: string; kind: "image" | "video"; name?: string; size?: number };

export type DeliveryStatus = "pending" | "published" | "skipped";

export type SocialDelivery = {
  id: number;
  account_id: number;
  body_override: string | null;
  status: DeliveryStatus;
  finished_at: string | null;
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

export type DueItem = { id: number; text: string; scheduled_at: string | null };
export type Due = { posts: DueItem[]; newsletters: DueItem[] };

export type SocialPostInput = {
  title: string | null;
  body: string;
  link: string | null;
  media: string[];
  targets: Array<{ account_id: number; body: string | null }>;
  action: "draft" | "schedule" | "now";
  scheduled_at: string | null;
};

const BASE = "/admin/social";
const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export const social = {
  hub: () => api.get<SocialHubData>(BASE),
  posts: () => api.get<SocialPost[]>(`${BASE}/posts`),
  due: () => api.get<Due>(`${BASE}/due`),

  createAccount: (a: { platform: string; name: string; page_url: string | null }) =>
    api.post<SocialAccount>(`${BASE}/accounts`, a),
  updateAccount: (id: number, a: Partial<Pick<SocialAccount, "name" | "page_url">>) =>
    api.patch<SocialAccount>(`${BASE}/accounts/${id}`, a),
  logoutAccount: (id: number) => api.post<SocialAccount>(`${BASE}/accounts/${id}/logout`),
  deleteAccount: (id: number) => api.delete(`${BASE}/accounts/${id}`),

  savePost: (id: number | null, p: SocialPostInput) =>
    id ? api.put<SocialPost>(`${BASE}/posts/${id}`, p) : api.post<SocialPost>(`${BASE}/posts`, p),
  movePost: (id: number, at: Date) => api.post<SocialPost>(`${BASE}/posts/${id}/move`, { scheduled_at: at.toISOString() }),
  unschedulePost: (id: number) => api.post<SocialPost>(`${BASE}/posts/${id}/unschedule`),
  deletePost: (id: number) => api.delete(`${BASE}/posts/${id}`),
  resolve: (deliveryId: number, outcome: DeliveryStatus) =>
    api.post<SocialPost>(`${BASE}/deliveries/${deliveryId}/resolve`, { outcome }),

  upload: (file: File) =>
    apiFetch<SocialMedia>(`${BASE}/media?name=${encodeURIComponent(file.name)}`, {
      method: "POST",
      body: file,
      headers: { "Content-Type": "application/octet-stream" },
    }),
  mediaUrl: (id: string) => `${API_BASE}${BASE}/media/${id}`,
  downloadUrl: (id: string) => `${API_BASE}${BASE}/media/${id}?download=true`,

  openSession: (s: { purpose: LivePurpose; account_id?: number; delivery_id?: number }) =>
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

/** Its time has passed and someone still has to post it. */
export function isDue(post: SocialPost): boolean {
  return (
    post.status === "scheduled" &&
    !!post.scheduled_at &&
    new Date(post.scheduled_at).getTime() <= Date.now() &&
    post.deliveries.some((d) => d.status === "pending")
  );
}

/** Where a person posts this by hand, with the text filled in where the site allows it. */
export function postingUrl(account: SocialAccount, text: string): string {
  const page = account.page_url?.replace(/\/+$/, "");
  switch (account.platform) {
    case "linkedin":
      return page && /\/company\/[^/?]+$/.test(page)
        ? `${page}/admin/page-posts/published/?share=true`
        : "https://www.linkedin.com/feed/?shareActive=true";
    case "x":
      return `https://x.com/intent/post?text=${encodeURIComponent(text)}`;
    case "facebook":
      return page || "https://www.facebook.com/";
    case "tiktok":
      return "https://www.tiktok.com/tiktokstudio/upload";
    case "pinterest":
      return "https://www.pinterest.com/pin-creation-tool/";
    default:
      return page || `https://www.${account.platform}.com/`;
  }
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

/** Calendar days between today and `d`, in the viewer's time zone. */
export function daysFromToday(d: Date): number {
  const day = (x: Date) => Date.UTC(x.getFullYear(), x.getMonth(), x.getDate());
  return Math.round((day(d) - day(new Date())) / 86_400_000);
}

/** The same time of day, `days` later. Works on the calendar, so clock changes don't shift the hour. */
export function addDays(d: Date, days: number): Date {
  const out = new Date(d);
  out.setDate(out.getDate() + days);
  return out;
}

export function inDays(days: number): string {
  return days === 0 ? "Today" : days === 1 ? "Tomorrow" : days > 0 ? `In ${days} days` : `${-days} days ago`;
}

/** Nobody has marked any of it posted or skipped, so it can still be changed. */
export function canChange(post: SocialPost): boolean {
  return post.status !== "done" && post.deliveries.every((d) => d.status === "pending");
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
