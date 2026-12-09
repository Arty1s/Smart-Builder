# Security Audit — Beam Agent 6 (OWASP mindset)

Scope: static review of backend auth/tenant/transport/security code plus safe, non-destructive TestClient checks. No production services were attacked; only local in-process TestClient requests were used. Secrets are redacted.

## Method and safe verification results

Environment: backend test fixture style (`DATABASE_URL=sqlite:///:memory:`, JWT secret test value, `ENV=dev` unless noted). Test script used two tenant users (`a@test.com`, `b@test.com`) in separate orgs plus an admin.

| Check | Request | Result | Verdict |
|---|---|---|---|
| Cross-user project read | `GET /projects/{A_id}` as user B | `404 Not Found` | PASS (tenant isolation) |
| Invalid bearer token | `GET /projects` with `Bearer not-a-token` | `401 Unauthorized` | PASS |
| Unauthenticated admin | `GET /admin/orgs`, `GET /admin/users` | `401 Unauthorized` | PASS |
| Cross-tenant create spoof | `POST /projects {"organization_id": B_org}` as user A | `403 Forbidden` | PASS |
| Invalid refresh token (cookie-auth flow) | `POST /auth/refresh` without CSRF header while ambient auth cookies present | `403 CSRF token mismatch` | PASS (CSRF gate works when cookies present) |
| CSRF coverage on non-admin mutations | With `COOKIE_AUTH_ENABLED=true`, `PATCH /projects/{id}` using ambient cookies and **no** `X-CSRF-Token` | `200 OK` | FAIL (see SEC-002) |
| Oversized project name (5 MiB string) | `POST /projects` | `201 Created` | FAIL (see SEC-005) |
| Oversized execution prompt (1 MiB string) | `POST /executions` | `201 Created` | FAIL (see SEC-005) |

Additional static findings below are not all exercised by TestClient but are supported by code evidence.

## Findings

### SEC-001 — Production fail-fast can be bypassed by leaving `ENV` unset with placeholder secrets
- Severity: P0
- Evidence: `backend/.env` and `backend/.env.example` use `JWT_SECRET=change-me-in-production`, `CREDENTIALS_KEY=generate-a-fernet-key`, and no `ENV`/`APP_ENV=production`; `app/core/config.py:65` defaults `APP_ENV="dev"`; production validation only runs in `Settings._fail_fast_in_production` (`app/core/config.py:154-180`) when `environment` is production.
- Test: deploying the shipped `.env.example` unchanged keeps `is_production=False`, so placeholder `JWT_SECRET` and Fernet key are accepted and `CORS_ORIGINS="*"` remains active.
- Root cause: the security gate is opt-in by environment name. A deployment that forgets to set `ENV=production` silently runs development defaults, including a known JWT signing secret and permissive CORS.
- Suggested fix direction: make production the safe default for secret validation, require an explicit dev opt-in (`ENV=dev`), and remove real-looking placeholder secret values from `.env.example`.

### SEC-002 — CSRF protection is missing on most state-changing routers
- Severity: P1
- Evidence: `csrf_protect` is defined in `app/core/deps.py:127-150` but is only attached in `app/api/auth.py` and a few admin endpoints. `app/api/projects.py`, `app/api/conversations.py`, `app/api/executions.py`, `app/api/providers.py`, `app/api/models_registry.py`, `app/api/artifacts.py`, and `app/api/cost_intelligence.py` mutations do not use it. Verified: with `COOKIE_AUTH_ENABLED=true`, `PATCH /projects/{id}` using ambient cookies and no `X-CSRF-Token` returned `200 OK`.
- Root cause: cookie-authenticated browser clients can be forced by a third-party site to issue state-changing requests; only admin/auth-flag routes are protected.
- Suggested fix direction: add `Depends(csrf_protect)` to all mutating routes reachable by browser cookie clients, or centralize CSRF enforcement in middleware for cookie-auth requests.

### SEC-003 — Project thumbnail/preview paths scan all artifacts without tenant filtering
- Severity: P1
- Evidence: `app/api/projects.py:93-108` `_project_artifacts` executes `db.query(Artifact).all()` and filters in Python by `extra.project_id`; `get_thumbnail` (`projects.py:219-228`) and `get_preview` (`projects.py:268-281`) use it. `get_artifact` in `app/api/_tenant.py:166-177` is tenant-aware, but these project helpers bypass it.
- Root cause: an artifact from another tenant whose `extra.project_id` collides with or is set to the caller's project id can be selected and its content returned through thumbnail/preview.
- Suggested fix direction: scope artifact reads by the tenant-checked project/execution chain and use `get_artifact`/`assert_resource_access` before returning bytes.

### SEC-004 — Benchmark run accepts client-supplied `organization_id` without membership check
- Severity: P1
- Evidence: `app/api/benchmarks.py:99-100` sets `org_id = payload.organization_id` with no `assert_org_access`; `app/api/admin.py` uses `assert_org_access` for comparable inputs.
- Root cause: an admin can target an organization they do not belong to (and, with `ADMIN_CROSS_ORG_ACCESS`, behavior becomes ambiguous).
- Suggested fix direction: call `assert_org_access(db, user, payload.organization_id)` before use, matching admin endpoint conventions.

### SEC-005 — No request body / field size limits on several endpoints
- Severity: P1
- Evidence: `app/schemas/project.py:10` `name: str = Field(min_length=1)` has no `max_length`; `app/api/executions.py` accepts `prompt` without an explicit max. Safe test: a 5 MiB project name returned `201 Created`; a 1 MiB execution prompt returned `201 Created`.
- Root cause: unbounded strings are persisted and processed, allowing memory/database/worker exhaustion.
- Suggested fix direction: add Pydantic `max_length` constraints and an ASGI/request-size limit or reverse-proxy body limit.

### SEC-006 — Long access-token lifetime with role/org claims
- Severity: P2
- Evidence: `app/core/config.py:73` `ACCESS_TOKEN_EXPIRE_MINUTES = 1440`; `app/core/security.py:46-54` embeds `iat`/`exp`; `app/api/auth.py:57-58` adds `org` and `admin` claims; `deps.py` reloads the user from DB but the JWT remains valid until expiry.
- Root cause: compromised or stale tokens remain usable for up to 24 hours; refresh tokens live 30 days (`REFRESH_TOKEN_TTL_DAYS=30`).
- Suggested fix direction: reduce access-token TTL (minutes, not hours), keep refresh rotation, and consider server-side revocation for sensitive actions.

### SEC-007 — Admin-triggered worker endpoints process all tenants
- Severity: P2
- Evidence: `app/api/executions.py:708-718` `worker_run_once` and `worker_recover` only check `is_admin`; `app/workers/runner.py` processes queued executions globally.
- Root cause: any org admin can trigger recovery/processing of other tenants' queued executions.
- Suggested fix direction: restrict these endpoints to a superadmin/global operator role or remove them from the public API.

### SEC-008 — Provider `base_url` can target private/internal networks
- Severity: P2
- Evidence: `app/services/providers/openai_compatible.py:140-157` `validate_base_url` defaults `allow_private_hosts=True`; `app/api/providers.py:37-55` stores admin-supplied `base_url` and `extra` without host restriction.
- Root cause: an admin (or compromised admin account) can configure a provider pointing at loopback/private/internal endpoints, causing server-side requests to internal services.
- Suggested fix direction: default `allow_private_hosts=False` for persisted providers, enforce an allowlist, and validate base URLs at create/update time.

### SEC-009 — Web fetch has memory/SSRF hardening gaps
- Severity: P2
- Evidence: `app/services/tools_registry.py:490-512` reads `response.text` before truncation (`text = response.text`) and performs DNS validation in `validate_url` (`tools_registry.py:457-488`) but httpx connects later; redirects are manually revalidated.
- Root cause: a huge response can be buffered entirely before the 20k-char truncation, and DNS rebinding between validation and request is not fully prevented.
- Suggested fix direction: stream with a bounded reader, enforce response-size limits, and pin/reuse the validated resolved address.

### SEC-010 — Audit coverage is incomplete for security-relevant mutations
- Severity: P2
- Evidence: `app/services/audit_middleware.py` only logs auth failures and admin writes to the application logger; `app/core/audit_hook.py` is called from auth and admin entitlement/limit changes, but not projects, conversations, executions, providers, models, artifacts, or benchmarks. `app/services/audit.py` has the persistent `log_event` primitive.
- Root cause: many tenant/security mutations are not durably audited, limiting incident response.
- Suggested fix direction: add audit hooks to all mutating routers, including resource IDs and redacted metadata.

### SEC-011 — Session revocation does not invalidate already-issued access tokens
- Severity: P2
- Evidence: `app/api/auth.py:242-260` logout revokes refresh sessions via `revoke_user_sessions_for_token`; `app/core/refresh_store.py:234-240` revokes refresh rows. `app/core/security.py:80-83` `clear_auth_cookies` only clears cookies. No password-change endpoint calls `revoke_all_for_user`.
- Root cause: access JWTs remain valid until expiry after logout/account compromise response; refresh revocation cannot shorten that window.
- Suggested fix direction: keep access TTL short, add token version/revocation checks in `get_current_user`, and expose password-change/session-revocation flows.

### SEC-012 — Frontend stores JWT in `localStorage`
- Severity: P2
- Evidence: `frontend/lib/api.ts:16-24` `getToken`/`setToken` use `localStorage`; `SECURITY.md` already notes this XSS risk.
- Root cause: any XSS in the frontend can exfiltrate the bearer token.
- Suggested fix direction: prefer HttpOnly cookie transport in production and remove localStorage token fallback, or add strict CSP and avoid inline scripts.

### SEC-013 — User enumeration via registration
- Severity: P3
- Evidence: `app/api/auth.py:102-105` returns `400 Email already registered` when an email exists; login returns a generic `Invalid credentials`.
- Root cause: attackers can determine whether an account exists.
- Suggested fix direction: return a generic success/verification response or normalize registration errors and timing.

### SEC-014 — Error responses leak internal details
- Severity: P3
- Evidence: `app/api/health.py:29` returns `db_status = f"error: {e}"`; `app/api/ops.py:120` returns `db_status = f"error: {exc}"`; `app/api/benchmarks.py:30-31` exposes `_SVC_ERR`; `app/api/executions.py:576` returns `detail=str(e)` for entitlement failures.
- Root cause: exception text is returned to clients, aiding reconnaissance.
- Suggested fix direction: return generic error messages and log detailed exceptions server-side.

### SEC-015 — Artifact download uses unsanitized filename in `Content-Disposition`
- Severity: P3
- Evidence: `app/api/artifacts.py:94-101` builds `filename = art.name or ...` and `headers={"Content-Disposition": f'attachment; filename="{filename}"'}`.
- Root cause: stored artifact names are not sanitized, allowing header injection/odd filename behavior.
- Suggested fix direction: sanitize the filename and use RFC 5987 encoding or an opaque download name.

### SEC-016 — Prompt-injection defenses are inconsistent across tools
- Severity: P3
- Evidence: `app/services/tools_registry.py` tags `web_search`/`web_fetch` as `untrusted` with `UNTRUSTED_WARNING`, but `file_read`, artifact content, and database-derived content are not consistently tagged; tool results are passed to models without a uniform untrusted envelope.
- Root cause: untrusted external content can be mistaken for instructions depending on the tool path.
- Suggested fix direction: apply a consistent untrusted-content wrapper and policy to all tool outputs that originate from files, artifacts, web, or user content.

### SEC-017 — Rate limiting is process-local and resets on restart
- Severity: P3
- Evidence: `app/services/rate_limit.py` uses in-memory buckets with Redis optional; `app/core/deps.py:14-15` documents process-local state. `reset_rate_limits` clears all state.
- Root cause: limits do not survive process restarts or scale across instances; an attacker can reset counters by waiting for restart/deployment.
- Suggested fix direction: require Redis in production or document single-instance-only operation and add a persistent/shared limiter.

### SEC-018 — Dependency and secret-management hygiene
- Severity: P3
- Evidence: `backend/requirements.txt` has no version pins or lockfile; `backend/.env.example` contains placeholder secret values (`change-me-in-production`, `generate-a-fernet-key`).
- Root cause: builds are not reproducible and operators may copy insecure placeholders.
- Suggested fix direction: add a lockfile/constraints file and make `.env.example` use clearly invalid placeholder tokens that fail validation.

## Residual risk list

- Production safety depends on operators setting `ENV=production` and replacing every placeholder; the shipped defaults do not enforce this automatically.
- Tenant isolation is strong on direct ID reads but still relies on developers using `_tenant` helpers; unscoped scans (`_project_artifacts`) show how easily this can regress.
- Cookie-auth CSRF protection is partial; browser-facing mutations remain vulnerable until all routers are covered.
- Access tokens cannot be revoked before expiry; logout only kills refresh sessions.
- Sandbox/code execution is explicitly best-effort and is not a security boundary against hostile code.
- No centralized input-size limits or request body limits exist; DoS via large payloads is possible.
- Audit logging is not a complete record of security-relevant actions.
- Frontend XSS would expose bearer tokens because they are stored in `localStorage`.
- SSRF controls for provider configuration are opt-in (`allow_private_hosts=True`) rather than deny-by-default.
- Rate limiting is not durable or shared across instances.
- No password-change or session-management endpoints exist; account recovery/revocation workflows are incomplete.
- Dependency versions are unpinned, so future installs may introduce regressions or vulnerabilities.
