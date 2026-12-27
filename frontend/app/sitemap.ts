import type { MetadataRoute } from "next";
import { getArticles } from "@/lib/blog";
import { siteUrl } from "@/lib/siteUrl";

export const dynamic = "force-dynamic";

const PAGES = ["", "/pricing", "/about", "/contact", "/guide", "/faq", "/blog", "/newsletter", "/legal", "/privacy", "/cookies", "/terms"];

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const site = siteUrl();
  // The rest of the sitemap still matters when the API is down.
  const articles = await getArticles().catch(() => []);
  return [
    ...PAGES.map((p) => ({ url: `${site}${p}` })),
    ...articles.map((a) => ({ url: `${site}/blog/${a.slug}`, lastModified: a.updated_at })),
  ];
}
