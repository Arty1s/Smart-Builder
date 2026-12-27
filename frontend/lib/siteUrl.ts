import { headers } from "next/headers";

/**
 * Public origin of the request being served, e.g. "https://example.com". Read
 * at request time because one image is deployed on any domain. Anything that
 * isn't a plain host name falls back to localhost.
 */
export function siteUrl(): string {
  const h = headers();
  const host = (h.get("host") || "").toLowerCase();
  if (!/^[a-z0-9.-]+(:\d+)?$/.test(host)) return "http://localhost:3000";
  const local = /^(localhost|127\.|0\.0\.0\.0)/.test(host);
  return `${h.get("x-forwarded-proto")?.split(",")[0].trim() === "http" || local ? "http" : "https"}://${host}`;
}
