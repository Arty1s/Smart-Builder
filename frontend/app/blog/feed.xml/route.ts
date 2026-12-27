import { getArticles } from "@/lib/blog";
import { siteUrl } from "@/lib/siteUrl";

export const dynamic = "force-dynamic";

const ENTITIES: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&apos;" };
const xml = (s: string) => s.replace(/[&<>"']/g, (c) => ENTITIES[c]);

export async function GET() {
  const site = siteUrl();
  const items = (await getArticles())
    .slice(0, 50)
    .map(
      (a) =>
        `<item><title>${xml(a.title)}</title><link>${site}/blog/${a.slug}</link><guid>${site}/blog/${a.slug}</guid>` +
        `<pubDate>${new Date(a.published_at).toUTCString()}</pubDate><description>${xml(a.summary)}</description></item>`,
    )
    .join("");
  const feed =
    `<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>Skept blog</title><link>${site}/blog</link>` +
    `<description>News from the Skept team, and what changed in each update.</description>${items}</channel></rss>`;
  return new Response(feed, { headers: { "Content-Type": "application/rss+xml; charset=utf-8" } });
}
