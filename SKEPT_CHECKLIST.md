# SKEPT Engineering Checklist (persistent — update as work completes)

## Wave 1 (complete 2026-12-08)
- [x] R1 Routing: historical performance blend (env weights), org policies, MANUAL passthrough, model-assisted hook (default off, additive-only)
- [x] P1 Providers: Anthropic + Gemini + OpenAI-first-party adapters, circuit breaker + health, PROVIDER_TERMS refreshed (CUF not permitted w/o approval)
- [x] O1 Ops: correlation IDs, /metrics + /readyz, Redis-backed rate limit (memory fallback), backup/restore scripts, DEPLOYMENT/OPERATIONS/LAUNCH_CHECKLIST docs
- [x] F1 Finance: atomic reservations, idempotency keys, alerts, hard caps, BILLING_ENABLED=false test mode, margin simulator (worst case -20.01 EUR flagged unvalidated)

## Wave 2 (complete 2026-12-08)
- [x] Q1 Quality: VERIFIED/PARTIALLY/UNVERIFIED/FAILED ladder, judge hook (default off), disagreement detection, escalation economics (25 tests)
- [x] U1 UX: streaming+reconnect, cancel/retry/regenerate, markdown/code, routing transparency panel, artifact download; fakes removed; attachments upload = documented gap (no backend endpoint)
- [x] A1 Admin: audit-events, benchmark-results, flags, org usage, orgs/users/routing-policies reads; dashboard route; server-side authz
- [x] B1 Benchmarks: 14 categories x 3 difficulties (42 cases), held-out 70/30 split, strategy comparison (auto/quality/efficiency vs tiers), schedule config
- [x] Coordinator glue: /metrics + /readyz + correlation middleware wired; strategy/manual_model API passthrough (MANUAL unknown -> 400, never silent mock); admin org/user/policy lists

## Verification gates (coordinator)
- [x] Full backend suite green after each wave (219 passed, 7 key-gated skips)
- [x] Frontend build + vitest green (build exit 0, 13 tests)
- [x] Migration upgrade-head on scratch DB (38 tables, head 0003_refresh_tokens)
- [ ] Docker daemon (cannot start service — needs elevation; SKIPPED per owner) → containerized smoke, Postgres/Redis live: BLOCKED
- [x] Commit + push per wave
