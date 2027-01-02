/**
 * Pages anyone can open without signing in. The app shell, the auth provider
 * and the API client's redirect-to-login all use this one list, so a new public
 * page only has to be added here.
 */
const PUBLIC_PREFIXES = [
  "/pricing",
  "/faq",
  "/login",
  "/forgot-password",
  "/reset-password",
  "/verify-email",
  "/about",
  "/contact",
  "/guide",
  "/blog",
  "/newsletter",
  "/legal",
  "/terms",
  "/privacy",
  "/cookies",
  // Shared pages and project invites.
  "/s",
  "/join",
];

export function isPublicRoute(pathname: string | null | undefined): boolean {
  const p = pathname || "/";
  return p === "/" || PUBLIC_PREFIXES.some((x) => p === x || p.startsWith(`${x}/`));
}
