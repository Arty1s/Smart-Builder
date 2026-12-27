import { llmsTxt } from "@/lib/guide";
import { siteUrl } from "@/lib/siteUrl";

export const dynamic = "force-dynamic";

export function GET() {
  return new Response(llmsTxt(siteUrl()), { headers: { "Content-Type": "text/plain; charset=utf-8" } });
}
