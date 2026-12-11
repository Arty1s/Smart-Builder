# Observability

## What is traced
- Request correlation IDs (X-Request-ID / X-Correlation-ID) propagate through
  `app.core.correlation` contextvars.
- Spans recorded via `app.core.tracing.span(kind, name)` and `traced` /
  `traced_chat` helpers. Each span stores name, kind, started timestamp,
  duration_ms, status, correlation id, and redacted attrs.
- Provider latency and failures are aggregated from spans whose attrs include a
  `provider` field (`/metrics/providers`).

## Where exported
- In-memory ring buffer (max 2000) accessible via `tracing.snapshot()`.
- JSON export: `GET /metrics/traces?limit=200`.
- Aggregates: `GET /metrics` (counters, gauges, ratelimit/storage health,
  traces_count) and `GET /metrics/providers`.

## Correlation id usage
- Middleware assigns or propagates `X-Request-ID`. Use `get_request_id()` from
  `app.core.correlation` or the tracing module's correlation lookup. Spans
  automatically capture the current correlation id.

## Redaction policy
- Attribute keys matching secret patterns (secret, token, password, api_key,
  authorization, cookie, credential, private_key) are removed before storage.
- Request/response bodies, prompts, and tokens are never logged at INFO.
- Logs are filtered by `install_log_redaction`.

## Adding spans
```python
from app.core.tracing import span, traced_chat

with span("db", "query_users", table="users"):
    ...

with traced_chat(model="gpt-4", provider="openai") as s:
    result = provider.chat(...)
    s.attrs["tokens"] = result.tokens
    s.attrs["cost_usd"] = result.cost
```

## Alerting integration points
- Set `ALERT_WEBHOOK_URL` to forward alerts (consumer wiring TBD).
- Ops endpoints can be scraped by Prometheus/Grafana; webhook dispatch is an
  integration point for external alerting.

## Known limits
- Ring buffer is process-local and in-memory (max 2000 spans); restarts lose
  data. Not a durable audit log.
- No persistent trace storage or distributed tracing backend yet.