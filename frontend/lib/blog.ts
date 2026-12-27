/** The public blog, read on the server so search engines and link previews get the text. */

export type ArticleCard = {
  kind: "post" | "update";
  slug: string;
  title: string;
  summary: string;
  cover: string | null;
  published_at: string;
  updated_at: string;
};
export type PublicArticle = ArticleCard & { body: string };

/** Where the web server reaches the API; browsers use NEXT_PUBLIC_API_URL instead. */
const INTERNAL_API = process.env.API_INTERNAL_URL || "http://localhost:8000";
const BROWSER_API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export const PUBLIC_MEDIA = `${BROWSER_API}/public/media/`;

async function read<T>(path: string): Promise<T | null> {
  const res = await fetch(`${INTERNAL_API}${path}`, { cache: "no-store", signal: AbortSignal.timeout(8000) });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`The blog API answered ${res.status}`);
  return (await res.json()) as T;
}

export const getArticles = async () => (await read<ArticleCard[]>("/public/blog")) ?? [];
export const getArticle = (slug: string) => read<PublicArticle>(`/public/blog/${encodeURIComponent(slug)}`);

export function articleDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
}

/** Absolute address of a cover, for link previews. */
export function coverUrl(site: string, cover: string): string {
  return new URL(`${PUBLIC_MEDIA}${cover}`, site).toString();
}
