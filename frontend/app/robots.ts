import type { MetadataRoute } from "next";
import { siteUrl } from "@/lib/siteUrl";

export const dynamic = "force-dynamic";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      disallow: ["/chat", "/projects", "/dashboard", "/executions", "/models", "/reports", "/settings", "/admin", "/forgot-password", "/reset-password"],
    },
    sitemap: `${siteUrl()}/sitemap.xml`,
  };
}
