import { api } from "./api";

export type Article = {
  id: number;
  kind: "post" | "update";
  slug: string;
  title: string;
  summary: string;
  body: string;
  cover: string | null;
  status: "draft" | "published";
  /** Can be in the future: the article goes live then. */
  published_at: string | null;
  created_at: string | null;
};

export type ArticleInput = Pick<Article, "kind" | "title" | "slug" | "summary" | "body" | "cover"> & {
  action: "draft" | "publish";
  publish_at: string | null;
};

export type ShippedUpdate = { number: number; title: string; details: string; shipped_at: string; used: boolean };

export type Newsletter = {
  id: number;
  subject: string;
  preview: string;
  body: string;
  status: "draft" | "scheduled" | "sending" | "stopped" | "sent";
  scheduled_at: string | null;
  sent_at: string | null;
  created_at: string | null;
  sent_count: number;
};

export type NewsletterInput = Pick<Newsletter, "subject" | "preview" | "body"> & {
  action: "draft" | "schedule";
  scheduled_at: string | null;
};

export type NewsletterData = {
  email_ready: boolean;
  /** `unasked`: pending people who have not been sent a confirmation email yet. */
  subscribers: { subscribed: number; pending: number; unasked: number };
  newsletters: Newsletter[];
};

export type Subscriber = { id: number; email: string; status: "pending" | "subscribed" | "unsubscribed"; created_at: string | null };

export type Channel = "newsletter" | "social";
export type Drafts = { article?: number; newsletter?: number; social?: number };

const BASE = "/admin/content";

export const content = {
  articles: () => api.get<Article[]>(`${BASE}/articles`),
  saveArticle: (id: number | null, a: ArticleInput) =>
    id ? api.put<Article>(`${BASE}/articles/${id}`, a) : api.post<Article>(`${BASE}/articles`, a),
  deleteArticle: (id: number) => api.delete(`${BASE}/articles/${id}`),
  shareArticle: (id: number, channels: Channel[]) => api.post<Drafts>(`${BASE}/articles/${id}/share`, { channels }),

  updates: () => api.get<ShippedUpdate[]>(`${BASE}/updates`),
  syncUpdates: () => api.post<{ new: number }>(`${BASE}/updates/sync`),
  draftUpdates: (numbers: number[], title: string, channels: Channel[]) =>
    api.post<Drafts>(`${BASE}/updates/draft`, { numbers, title, channels }),

  newsletters: () => api.get<NewsletterData>(`${BASE}/newsletters`),
  saveNewsletter: (id: number | null, n: NewsletterInput) =>
    id ? api.put<Newsletter>(`${BASE}/newsletters/${id}`, n) : api.post<Newsletter>(`${BASE}/newsletters`, n),
  deleteNewsletter: (id: number) => api.delete(`${BASE}/newsletters/${id}`),
  testNewsletter: (id: number) => api.post<{ sent_to: string }>(`${BASE}/newsletters/${id}/test`),
  sendNewsletter: (id: number) => api.post<Newsletter>(`${BASE}/newsletters/${id}/send`),
  subscribers: () => api.get<Subscriber[]>(`${BASE}/subscribers`),
  deleteSubscriber: (id: number) => api.delete(`${BASE}/subscribers/${id}`),
  askSubscribers: () => api.post<{ asked: number }>(`${BASE}/subscribers/ask`),
};

export function isLive(a: Article): boolean {
  return a.status === "published" && !!a.published_at && new Date(a.published_at).getTime() <= Date.now();
}
