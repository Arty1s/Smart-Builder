# Security (MVP)

- Auth: JWT (python-jose) + bcrypt password hashing.
- RBAC: admin vs member; `require_admin` on mutating provider/model/admin endpoints.
- Tenant isolation: every query scoped by `organization_id` via `apply_tenant_scope`.
- Credentials: provider API keys encrypted at rest with Fernet (`CREDENTIALS_KEY`); never returned or logged; redacted in responses.
- SSRF: web_fetch allows only http/https, blocks private ranges and `.local`, re-resolves DNS.
- Sandbox: code_exec runs in subprocess with timeout; workspace-scoped file access.
- Rate limiting: per-user execution quota stub (429 on exceed).

## Not production-ready
- SQLite default; use Postgres in production.
- In-process worker; no durable queue/retry guarantees.
- CORS defaults permissive; tighten origins.
- No refresh tokens; JWT long-lived.
- Frontend stores JWT in localStorage (XSS risk).
- Mock provider must not be presented as real.
## Cookie transport & CSRF (Phase 2)
- Backend may issue HttpOnly cookies for access/refresh tokens (`access_token`, `refresh_token`) plus a readable double-submit `csrf_token` cookie; Bearer tokens remain valid for tests/workers.
- Frontend uses `credentials: "include"` on all fetches and attaches `X-CSRF-Token` (from `csrf_token` cookie) on POST/PUT/PATCH/DELETE; Bearer token from localStorage is still attached when present as fallback.
- State-changing cookie-auth endpoints require CSRF match; Bearer clients are exempt.
- Session expiry: a 401 response clears the stale localStorage token and redirects to `/login`.
- Production: cookies are Secure/SameSite per backend config; frontend must be served from an allowed CORS origin. Tokens in localStorage remain an XSS risk; prefer cookie transport in production.
