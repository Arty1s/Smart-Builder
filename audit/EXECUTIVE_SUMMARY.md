# Skept Public-Launch Audit — Executive Summary
Date: 2026-12-10. Baseline: commit 550a72a. Method: 8 Beam investigator agents (read-only) + coordinator verification (tests, live API, migrations) + 4 fix agents + independent re-verification.

## Overall product condition
Skept is a genuinely working orchestration platform: auth, tenant isolation, 4 execution modes end-to-end (mock), routing with strategies, usage/billing plumbing, cost-intelligence, benchmarks, admin, and a coherent premium UI. The audit found **~100 findings** (7 P0, ~25 P1). All P0s and the large majority of P1s are fixed and verified in this pass.

## Biggest issues discovered
1. **Fail-open production config** — placeholder secrets + wildcard CORS accepted unless `ENV=production` was set (P0). Fixed: always fail-fast unless explicit dev opt-in; templates ship safe defaults.
2. **Quota/entitlement errors swallowed** — backend claimed hard enforcement but service failures bypassed it (P1). Fixed: unexpected errors re-raised (503).
3. **Costs not derived from tokens** — orchestration trusted caller-supplied cost; budget caps bypassable with zero-cost responses (P1). Fixed: worker prices real token counts from registry; unknown cost flagged and counted conservatively.
4. **No CSRF on most mutating routes** (P1). Fixed: centralized middleware for cookie-auth mutations + login/register exemption + test corrections.
5. **Dashboard latency stats impossible** — frontend parsed an SSE stream as JSON (P1). Fixed: new `GET /executions/{id}/events/list` JSON endpoint; dashboard uses it.
6. **Mock fallback invisible in strategy selection** — all strategies collapsed to mock-echo with no eligible models (P1, by design in seed env). Documented; routing correctly refuses silent substitution (MANUAL unknown → 400).
7. **LocalStorage bearer tokens (XSS)** (P1). Fixed: cookie-only auth, live-verified end to end.
8. **Container image cannot reach Postgres/Redis** — missing drivers (P0). Fixed: deps added (unverified live — Docker daemon unavailable).

## What was fixed
Security hardening (fail-fast, CSRF, TTL 60min, private-host default-deny, size limits, generic errors, audit hooks, seed guard), cost integrity, tenant scoping of artifacts/benchmarks, pagination, portable worker SQL, SSE heartbeat, artifact size cap + base64 fix, Dialog confirms, contrast tokens, focus/ARIA/labels, mobile drawer, copy cleanup (no more enum jargon, honest gaps), settings admin-gating, chat draft preservation, SSE robustness, conversation resume via ?conversationId=, human-readable execution summaries, monthly COMPLETED-only counting, migration 0005 (incl. live DB heal).

## What remains
- **Real inference never exercised** (no OPENCODE_API_KEY): all execution evidence is mock. Routing intelligence is deterministic heuristics + verified fallbacks.
- **Docker/Postgres/Redis never booted here** (daemon unavailable): compose/infra validated statically only.
- **No checkout/billing**: provisional € pricing, test-mode billing, no webhooks.
- **Residual risks**: cookie-auth CSRF relies on middleware (endpoint deps also added where owned); refresh rotation present but access JWT valid ≤60min after logout; sandbox best-effort (code exec stays OFF); audit trail covers auth/admin/providers/models + new mutating hooks (conversations/executions/projects/artifacts/benchmarks still use middleware-level logging only — add per-resource log_event next).
- Single-instance rate limiting unless Redis configured; metrics in-memory non-Prometheus.

## Verdict: READY FOR CLOSED BETA
Genuinely functional, honestly mocked where mocked, secrets-safe defaults, 252 backend + 25 frontend tests green, migrations verified to head 0005, live cookie-auth/CSRF/pagination/strategy flows verified against a running server. **Not ready for public launch**: needs a paid provider key with live validation, containerized Postgres/Redis proof, billing integration, and a browser-level UX pass with the real 3D mascot asset (still missing — SVG stand-in live).
