# External API v1 & security lifecycle

Base URL: `http://localhost:8000`. All examples use `curl`.

## 1. Authentication

External clients authenticate **only** with an API key sent in the `X-API-Key`
header. Cookies and `Authorization: Bearer` are ignored on `/api/v1/*` and
cannot be used to reach those endpoints.

```bash
curl -H "X-API-Key: sk_live_REPLACE_WITH_YOUR_SECRET" \
  http://localhost:8000/api/v1/executions
```

Keys are created from a logged-in dashboard session (cookie or Bearer):

```bash
# Login (session) — returns access_token and sets HttpOnly cookies
TOKEN=$(curl -s -X POST http://localhost:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"me@example.com","password":"correct-password"}' | jq -r .access_token)

# Create a key. The `secret` is returned ONCE; store it in your secret manager.
curl -s -X POST http://localhost:8000/keys \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"production","scopes":["read","execute"]}'
# {"id":1,"name":"production","key_prefix":"sk_live_ab12","scopes":[...],
#  "is_active":true,...,"secret":"sk_live_<43 chars>"}

# List keys (metadata only — never a hash or secret)
curl -s http://localhost:8000/keys -H "Authorization: Bearer $TOKEN"

# Rotate (old secret stops working immediately; new secret returned once)
curl -s -X POST http://localhost:8000/keys/1/rotate -H "Authorization: Bearer $TOKEN"

# Revoke
curl -s -X DELETE http://localhost:8000/keys/1 -H "Authorization: Bearer $TOKEN"
```

Cookie clients must also send the double-submit `X-CSRF-Token` header (value of
the readable `csrf_token` cookie) on all mutating requests.

### Secret handling

* Secrets are `sk_live_` + 43 URL-safe characters. Only a SHA-256 digest and the
  first 12 characters (`key_prefix`) are stored at rest.
* There is no endpoint that can retrieve a lost secret. Rotate instead.
* `GET /keys` returns `id`, `name`, `key_prefix`, `scopes`, `is_active`,
  `last_used_at`, `created_at`, `revoked_at` — never `key_hash` or `secret`.

### Scopes

| Scope | Allows |
| --- | --- |
| `read` | `GET /executions`, `GET /executions/{id}`, SSE events, artifact list/download |
| `execute` | `POST /executions`, `POST /executions/{id}/cancel` |

Default scopes are `["read", "execute"]`. A missing scope yields `403`.
All resources are scoped to the organization encoded in the key; clients
cannot supply an `organization_id` on external endpoints. No admin, worker,
provider, model or billing endpoints are exposed under `/api/v1`.

### Rate limits

The shared in-memory/Redis limiter applies per key prefix (`apikey:<prefix>`),
default 120 requests/minute. On excess: `429` with `Retry-After` (seconds).
Counter state is process-local unless Redis is configured.

## 2. Executions

```bash
KEY='sk_live_...'
AUTH="X-API-Key: $KEY"

# Create (asynchronous lifecycle; response is a CREATED/QUEUED snapshot)
curl -s -X POST http://localhost:8000/api/v1/executions \
  -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"prompt":"Summarize the Q3 report","mode":"SINGLE","strategy":"balanced","budget":0.50}'

# Get one
curl -s http://localhost:8000/api/v1/executions/42 -H "$AUTH"

# List (own organization only, paginated)
curl -s 'http://localhost:8000/api/v1/executions?limit=20&offset=0' -H "$AUTH"
# {"items":[...],"limit":20,"offset":0,"total":7}

# Cancel (only when not already COMPLETED/FAILED/CANCELLED)
curl -s -X POST http://localhost:8000/api/v1/executions/42/cancel -H "$AUTH"
# {"id":42,"status":"CANCELLED","cancelled":true}

# Artifacts of one execution
curl -s http://localhost:8000/api/v1/executions/42/artifacts -H "$AUTH"

# Download an artifact (opaque filename to avoid header injection)
curl -s -o report.txt \
  http://localhost:8000/api/v1/artifacts/17/download -H "$AUTH"
```

### SSE event stream

`GET /api/v1/executions/{id}/events` uses `text/event-stream`. It replays
stored events, then polls the event table until the execution reaches a
terminal state. Optional query parameters: `poll_interval_ms` (50–5000,
default 500) and `max_idle` (1–600, default 300).

```bash
curl -N 'http://localhost:8000/api/v1/executions/42/events?poll_interval_ms=200&max_idle=30' \
  -H "$AUTH"
```

Wire format (one or more `field: value` lines, blank line between events):

```
event: connected
data: {"execution_id":42}

event: ROUTE_DECISION
data: {"id":91,"execution_id":42,"event_type":"ROUTE_DECISION","payload":{"model_id":"mock-echo"},"sequence":4}

event: done
data: {"status":"COMPLETED"}
```

Idle periods emit `: heartbeat` comments. A stalled stream ends with an
`event: done` carrying `{"status":"TIMEOUT"}`.

## 3. Verification & recovery (session-based, public)

Registration creates a 24-hour `verify_email` token and returns it as
`verification_token` **only** when `ALLOW_DEV_DEFAULTS=true`. Verification is
optional — login works before verification. Production deployments deliver the
token through their own email pipeline.

```bash
curl -s -X POST http://localhost:8000/auth/verify-email \
  -H 'Content-Type: application/json' -d '{"token":"<verify token>"}'
# {"status":"ok","verified":true}

curl -s http://localhost:8000/auth/me -H "Authorization: Bearer $TOKEN"
# ... "is_verified": true ...
```

Password reset never reveals whether an account exists: both known and unknown
emails get the same `200`:

```bash
curl -s -X POST http://localhost:8000/auth/request-password-reset \
  -H 'Content-Type: application/json' -d '{"email":"me@example.com"}'
# {"status":"ok","message":"If the account exists, a reset link has been sent","dev_token":null}
# In dev (ALLOW_DEV_DEFAULTS=true) `dev_token` carries the token for local testing.
# Only "password reset requested" is logged — never the token, link or email.

curl -s -X POST http://localhost:8000/auth/reset-password \
  -H 'Content-Type: application/json' \
  -d '{"token":"<reset token>","new_password":"new-strong-password"}'
# {"status":"ok","revoked_refresh":2,"revoked_sessions":2}
```

Reset tokens are 1-hour, SHA-256 hashed at rest and single-use. A successful
reset revokes all refresh-token sessions and all tracked browser sessions.
Access JWTs are stateless and remain valid only until their short expiry.

## 4. Session management

```bash
# List current user's live sessions
curl -s http://localhost:8000/auth/sessions -H "Authorization: Bearer $TOKEN"

# Revoke one session row
curl -s -X DELETE http://localhost:8000/auth/sessions/3 -H "Authorization: Bearer $TOKEN"

# Revoke every session and refresh token for this user
curl -s -X POST http://localhost:8000/auth/sessions/revoke-all -H "Authorization: Bearer $TOKEN"

# Logout also clears cookies and revokes refresh + tracked sessions
curl -s -X POST http://localhost:8000/auth/logout \
  -H "X-CSRF-Token: <csrf cookie>" -b cookies.txt
```

## 5. Request size limits

An ASGI middleware rejects bodies larger than `MAX_REQUEST_BYTES` (default
2 MiB) **before** JSON parsing with:

```json
{"detail":"Request body too large","max_bytes":2097152}
```

Multipart upload paths (`/artifacts`, `/projects/{id}/thumbnail`) allow
`UPLOAD_MAX_REQUEST_BYTES` (default 12 MiB). The coordinator wires this via
`setup_body_limit(app)` from `app.core.body_limit`.

## 6. Error codes

| Status | Meaning |
| --- | --- |
| `400` | Invalid, expired or reused verification/reset token |
| `401` | Missing/invalid/revoked API key, or unauthenticated session call |
| `403` | Missing API-key scope, no organization, or CSRF mismatch |
| `404` | Execution/artifact not found **or belonging to another organization** (deliberately indistinguishable) |
| `413` | Request body exceeds the configured limit |
| `429` | Rate limit exceeded (`Retry-After` header present) |
| `503` | Required internal service (e.g. entitlement) unavailable |

Cross-tenant reads are always `404`, never `403`, so resource existence is not
leaked. Error bodies use FastAPI's `{"detail": ...}` shape.
