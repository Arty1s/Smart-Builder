import { guideMarkdown } from "@/lib/guide";
import { siteUrl } from "@/lib/siteUrl";

export const dynamic = "force-dynamic";

export function GET() {
  return new Response(guideMarkdown(siteUrl()), { headers: { "Content-Type": "text/markdown; charset=utf-8" } });
}
