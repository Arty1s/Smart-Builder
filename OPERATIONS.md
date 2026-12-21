# Operations Guide

## Health & readiness
- `GET /healthz` — liveness.
- `GET /readyz` — readiness (DB + optional Redis). Returns 200/503.
- `GET /metrics` — in-memory counters/gauges and `ratelimit_backend`.

## Correlation IDs
- Every response includes `X-Request-ID` (propagated from inbound header or generated).
- Request IDs are available to logs via the `request_id` log field. Bodies and tokens are never logged (redaction in `app.core.logging_config`).

## Rate limiting
- Sliding window per user+route. Redis-backed when available; otherwise in-memory fallback with a single warning log and `ratelimit_backend=memory`.
- 429 responses include `Retry-After`.

## Backup & restore
- SQLite: `python backend/scripts/backup.py --output-dir ./backups`
- PostgreSQL: uses `pg_dump`/`pg_restore`.
- Restore: `python backend/scripts/restore.py --input <file> --i-am-sure`
- In production both refuse without `--i-am-sure` (restore also requires it). Backup requires a backup dir.

## Troubleshooting
- DB connection errors: check `DATABASE_URL`, run migrations.
- Redis unavailable: service continues with in-memory limiter; check `ratelimit_backend`.
- Rate limit false positives: raise `RATE_LIMIT_PER_MIN` or reset via restart.
- Missing provider keys: real inference tests skip; set `OPENCODE_API_KEY`.

## Log redaction
- Authorization, Set-Cookie, token/password/api_key assignments and JWTs are masked by the redacting log record factory. Never log request bodies or credentials.
## Platform analytics (owner dashboard)
- Page: `/admin/analytics` (sidebar "Analytics", admins only). API: `/admin/analytics/overview`, `/admin/analytics/users`, `/admin/analytics/costs`.
- Shows users (total, new, active, by plan), runs and failures, model usage spend per day/model/user, OpenCode usage, revenue (paid invoices) and net.
- Model usage spend is `usage_records.cost_estimate`, i.e. tokens at the model's list price. Usage on mock providers is left out unless "Include test providers" is ticked.
- OpenCode usage = usage on providers with `kind = "opencode"` (or an opencode.ai base URL).
- OpenCode has no billing API, so what we actually pay (Go/Go Plus plans, Zen top-ups, hosting, domain) is entered under **Operating costs**. Recurring costs are prorated by day across the selected range. Give an OpenCode plan its monthly usage allowance (USD) to see how much of it this month's metered usage has used.
- `PLATFORM_ADMIN_EMAILS` (comma-separated) restricts the page to those admins; empty means every `is_admin` user. `ANALYTICS_EUR_USD_RATE` converts EUR revenue for the net figure.
