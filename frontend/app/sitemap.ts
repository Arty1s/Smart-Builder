import type { MetadataRoute } from "next";
import { siteUrl } from "@/lib/siteUrl";

export const dynamic = "force-dynamic";

const PAGES = ["", "/pricing", "/about", "/contact", "/guide", "/faq", "/legal", "/privacy", "/cookies", "/terms"];

export default function sitemap(): MetadataRoute.Sitemap {
  const site = siteUrl();
  return PAGES.map((p) => ({ url: `${site}${p}` }));
}
