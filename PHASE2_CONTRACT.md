# Phase 2 — Security Hardening & Real Execution Validation — Contracts

Do not rebuild. Narrow ownership; only the coordinator edits backend/app/main.py.

## Ownership (exclusive)
- HY4-Sec: backend/app/core/* (config, security, deps), backend/app/api/auth.py, backend/app/api/admin.py, backend/.env.example (additions)
- Beam-Tenant: backend/app/api/projects.py, conversations.py, providers.py, models_registry.py, executions.py, cost_intelligence.py (ownership checks ONLY), backend/tests/test_tenant_isolation2.py (new; keep existing tests green)
- Beam-Audit: backend/app/services/audit.py + backend/app/services/audit_middleware.py (new), backend/tests/test_audit.py (new). NO router edits: expose log_event(db, ...) + setup hook; coordinator wires main.py.
- HY4-Provider: backend/app/services/providers/*, backend/tests/test_real_inference.py (budget-capped, skips without OPENCODE_API_KEY), docs/PROVIDER_TERMS.md (new root doc: terms verification status)
- HY4-Isolation (wave 2): backend/app/services/tools_registry.py, backend/app/services/sandbox/* (new), backend/tests/test_sandbox_escape.py (new)
- HY4-Lifecycle (wave 2, builds on wave 1): backend/app/services/orchestration.py, backend/workers/runner.py (+ app/workers mirror), backend/app/api/executions.py (lifecycle behavior ONLY: claim/SSE/cancel/recovery), backend/tests/test_lifecycle_e2e.py (new, all 4 modes via MockProvider)
- Beam-Bench (wave 2): backend/app/services/benchmarks.py, backend/app/services/discovery.py (touch only if needed), backend/app/api/benchmarks.py (NEW router; coordinator registers), backend/tests/test_benchmarks_async.py (new)
- Beam-FrontInfra (wave 2): frontend/*, Dockerfile/compose docs, root *.md status updates (docs only)

## Binding decisions
1. Auth: HY4-Sec implements refresh-token rotation (opaque refresh tokens, hashed at rest, single-use, reuse detection) + optional HttpOnly cookie transport with CSRF (double-submit) while KEEPING Bearer support for tests/workers. Frontend migrates to cookies in wave 2; Bearer remains valid.
2. Tenant rule: every query scoped by organization membership resolved SERVER-side from JWT (user's orgs), never from client-supplied org_id. Direct-ID access must verify ownership chain: execution->project->org, message->conversation->project->org, provider/model->org, file->workspace->project->org. Admin reads still org-scoped unless superadmin flag (document; default deny).
3. Secrets: no defaults for JWT_SECRET/CREDENTIALS_KEY in prod (fail fast on startup if placeholder); gen script `backend/gen_secrets.py` (Beam-Tenant? no — HY4-Sec owns). Redact in logs (existing redact + extend). CORS allowlist from env, default deny (localhost dev only).
4. Rate limiting: in-memory sliding window per user+route in deps (HY4-Sec), 429 with Retry-After; configurable via env.
5. Sandbox (wave 2): subprocess under restricted token/dir jail (Windows: Job Objects + restricted DACL workspace; document Linux parity via containers in compose worker profile), no network (BLOCK proxy env + firewall note), timeouts, 1MB output cap, symlink-escape resolution check, cleanup tempdir always. Public code_exec stays DISABLED by default (feature flag CODE_EXEC_ENABLED=false) until escape tests pass — HY4-Isolation flips only with proof.
6. Lifecycle (wave 2): TestClient + real Worker.run_once against sqlite; all 4 modes to COMPLETED; cancel mid-run; kill-simulation recovery; provider timeout via MockProvider latency knob; budget exhaustion mid-run; partial agent failure; idempotency (same job_token twice = one billing).
7. Real provider: env OPENCODE_BASE_URL/OPENCODE_API_KEY only; NEVER log key; test script caps ≤$0.50 and ≤3 calls; record available models + capabilities; CLI-vs-API identifier distinction documented. No keys in env here -> implement + mark BLOCKED with exact blocker.
8. Audit: log auth, provider/credential changes (no secrets), membership, execution create/cancel, admin + entitlement changes, auth failures. Async-safe (never break request on audit failure).
9. Benchmarks: async job table reuse (benchmark_runs), versioned suite id, budget cap, measured-only results, methodology doc link.

## Completion evidence required from each agent
- Commands run + test counts + files changed. No "verified" claims without a passing test or observed output.
