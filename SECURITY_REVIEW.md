# Security Review (MVP integration pass)

Scope: backend API wiring, authentication coverage, credential handling, SSRF guard,
audit logging. Method: static inspection of `backend/app/*`, automated route
introspection (`app.routes` dependency graph), and the end-to-end `TestClient`
flow in `backend/tests/test_integration_e2e.py`.

## 1. Authentication on API routes — PASS (with naming caveat)

All 8 routers are registered in `backend/app/main.py` (health, auth, projects,
conversations, providers, models, executions, admin). Introspection of every
registered APIRoute shows a JWT dependency chain (`get_current_user` or
`require_admin`, which itself depends on `get_current_user`) on **every** route
except the intentional public ones:

| Public route | Purpose |
|---|---|
| `GET /healthz` | liveness (returns `{"status":"ok"}`) |
| `GET /readyz` | DB readiness probe (no secrets in response) |
| `POST /auth/register` | registration |
| `POST /auth/login` | token issuance |
| `GET /` , `/docs` , `/openapi.json` | root/info + generated docs |

_Naming caveat:_ this implementation mounts routers at the root (`/projects`,
`/executions`, …), **not** under an `/api/*` prefix. The verification above was
therefore performed against all non-public application routes; there is no
separate `/api/*` route family in the current app.

Details: `get_current_user` (`backend/app/core/deps.py`) uses
`HTTPBearer(auto_error=False)`, returns 401 for a missing/invalid token, decodes
via `python-jose` (signature + `exp` enforced), and reloads the user from the DB
on every request. Role/tenant are taken from the live DB row, not trusted from
JWT claims — stale `admin`/`org` claims cannot grant privileges after demotion.
Unauthenticated requests to all 7 protected route families return 401/403 in
the e2e test.

## 2. Provider secrets in responses — PASS

- `ProviderRead` (`backend/app/schemas/provider.py`) has no `api_key` field; the
  request schemas are write-only for `api_key`.
- `POST/PATCH /providers` encrypts keys with Fernet before persisting to
  `provider_credentials.encrypted_blob`; no plaintext key is stored.
- `ProviderRead._redact_extra` applies recursive `redact_dict` to `extra`, so
  sensitive-looking nested keys (e.g. `api_key`) are returned as `"***"`.
- Grep over `backend/app/api/*` found no response model or handler returning
  `ProviderCredential` or any credential field; no logger/print statement in
  the API layer logs request payloads or credentials.
- E2E assertions: the submitted secret appears in neither the create, list nor
  detail response, is `"***"` inside `extra`, and is absent from the DB blob.
- Cosmetic: `redact_dict` is imported but unused in `backend/app/api/providers.py`;
  redaction actually happens in the schema validator. No functional impact.

## 3. SSRF guard — PASS

`backend/app/services/tools_registry.py`:
- Only `http`/`https` schemes accepted; missing host, `localhost`, `.local` and
  single-label hostnames rejected (`validate_url`, lines 418–432).
- Explicit `BLOCKED_NETWORKS` includes `127.0.0.0/8`, `10.0.0.0/8`,
  `172.16.0.0/12`, `192.168.0.0/16`, `169.254.0.0/16` plus extra IPv4/IPv6
  ranges (lines 41–59).
- DNS is resolved with `getaddrinfo` and **every** resolved address is checked
  against the blocklist (`_ip_blocked` also covers loopback, link-local,
  multicast, reserved, unspecified and IPv4-mapped IPv6), lines 399–449.
- Redirects are followed manually with re-validation on each hop (max 5) and a
  10s timeout; fetched content is tagged `untrusted` with an injection warning.

## 4. Audit logging — GAP (documented, not wired)

`AuditLog` exists as a model/table (`backend/app/models.py`, line 734) with
`organization_id`, `user_id`, `action`, `resource_type`, `resource_id`, `details`,
`ip_address`, but a repo-wide grep found **no code that writes an `AuditLog`
row** and no FastAPI middleware/hook invoking it. Security-relevant mutations
(login, registration, provider credential changes, entitlement changes,
cancellation) are therefore not recorded. Recommended follow-up (out of scope
for this integration pass): add an audit-writing dependency/middleware owned by
Beam-API, hashing/redacting `details` via `redact_dict`.

## 5. Additional findings (not changed — scope: minimal integration fixes)

| Severity | Finding | Location |
|---|---|---|
| High | `POST /auth/register` accepts `organization_id`; any user can self-register into an existing tenant by ID (no invite proof). | `api/auth.py:36-40`, `schemas/auth.py:10` |
| High | `POST /projects` and `POST /providers` use `payload.organization_id` verbatim without checking it belongs to the caller; cross-tenant resource creation is possible. Similar unvalidated `organization_id` on `PUT /admin/entitlements` and `/admin/limits`. | `api/projects.py:38`, `api/providers.py:37`, `api/admin.py:52,91` |
| Medium | `POST /conversations` and `POST /executions` accept `project_id` without verifying ownership/tenant of that project. | `api/conversations.py:36`, `api/executions.py:147` |
| Low | `PATCH /projects/{id}/workspaces/{wid}` falls back to an unscoped workspace lookup if tenant-scoped lookup returns nothing. | `api/projects.py:104-107` |
| Low | Default `CORS_ORIGINS="*"` with `allow_credentials=True`; tighten for production. Default `JWT_SECRET` and `CREDENTIALS_KEY` must be overridden in deployment. | `core/config.py:16,20,24`, `main.py:72-79` |

Note: read/list/update/delete paths do apply `apply_tenant_scope`; the e2e test
confirms user B gets no visibility of user A's project, provider or execution
(404 for direct IDs, empty list for collections).

## Verification artifacts

- `python -m compileall backend/app` — success (no syntax/import errors).
- `python -m pytest backend/tests -q` — 18 passed, 1 skipped (includes the new
  `backend/tests/test_integration_e2e.py`).
- Real-provider inference tests (`backend/tests/test_real_inference.py`) remain
  skipped unless `OPENCODE_API_KEY` is configured; the e2e flow uses MockProvider.
- Frontend type check (report-only, not part of the backend security scope):
  local TypeScript compiler `--noEmit` completed with exit code 0.
