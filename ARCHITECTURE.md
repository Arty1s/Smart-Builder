# Intelligent AI Orchestration Platform — Architecture Contracts (Phase 0)

## Stack (MVP)
- Backend: Python 3.11+ (3.12 preferred), FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic, SQLite (dev) / PostgreSQL (prod via Docker), Redis (optional, in-memory fallback), RQ/Celery-style in-process worker for MVP (background thread + DB polling) to avoid infra friction. Docker Compose provided.
- Frontend: Next.js 14 + TypeScript + Tailwind (minimal dark theme), SSE for execution updates.
- Auth: JWT (python-jose) + bcrypt. RBAC: admin / member. Tenant isolation via organization_id scoping on every query.

## Module boundaries (backend/app/*)
- core/: config.py, security.py (jwt, password, encryption fernet), deps.py (get_db, get_current_user, require_admin), logging.py
- models/: all SQLAlchemy models (single file models.py for MVP to avoid circular imports; subagents must NOT split without approval)
- schemas/: pydantic contracts (single contracts.py re-exporting per-domain schemas)
- api/: routers — auth.py, projects.py, conversations.py, providers.py, models_registry.py, executions.py, admin.py, health.py
- services/:
  - analyzer.py — TaskAnalyzer.analyze(prompt, context) -> TaskAnalysis
  - planner.py — ExecutionPlanner.plan(analysis) -> TaskGraph (DAG, no cycles)
  - router.py — ModelRouter.route(analysis, tasks, policy, budget) -> RoutingDecision
  - providers/gateway.py — ProviderGateway (OpenAI-compatible POST /chat/completions, /models GET), MockProvider for tests, OpenCodeAdapter
  - registry.py — ModelRegistry CRUD + verification status
  - discovery.py — ModelDiscovery (provider /models + manual)
  - benchmarks.py — BenchmarkEngine (deterministic suites, budget-capped)
  - orchestration.py — AgentOrchestrator (modes A/B/C), scheduler (topological sort, parallel via asyncio), worker runner
  - tools_registry.py — ToolRegistry (web_search stub, web_fetch w/ SSRF guard, file_read/write scoped to workspace, code_exec sandboxed subprocess w/ timeout, test_exec pytest, artifact_create)
  - validation.py — QualityValidator
  - usage.py — UsageTracker (pre-reserve + reconcile), quota checks
  - billing.py — Entitlements (basic/pro/ultra -> allowed modes)
- workers/: runner.py (polls executions in QUEUED, runs orchestration, writes execution_events, supports cancel + recovery on restart)
- db.py — engine/session factory (SQLite dev file ./data/app.db, Postgres via DATABASE_URL)

## Key enums (MUST match exactly)
ExecutionStatus: CREATED, ANALYZING, AWAITING_CLARIFICATION, PLANNING, ROUTING, QUEUED, RUNNING, VALIDATING, COMPLETED, FAILED, CANCELLED, AWAITING_APPROVAL
ExecutionMode: SINGLE, SAME_MODEL_MULTI, MULTI_MODEL_MULTI, AUTO
OptimizationProfile: ECONOMY, BALANCED, QUALITY, SPEED
EntitlementTier: BASIC (SINGLE only), PRO (SINGLE + SAME_MODEL_MULTI), ULTRA (all)

## Routing principle (deterministic, no AI call)
1. Hard filters: enabled, provider enabled+healthy, capabilities superset, context_window >= needed, tool support if needed, entitlement allows mode, budget fits estimate, rate-limit ok.
2. Rank: quality_threshold filter per profile, then score = w_quality*bench(category) + w_reliability*success_rate - w_cost*cost_per_task - w_lat*latency. ECONOMY: cheapest meeting threshold. QUALITY: best bench. SPEED: lowest latency. BALANCED: weighted.
3. Persist RoutingDecision with candidates + rationale + estimated cost. Expose human-readable explanation.

## Execution lifecycle
POST /executions -> CREATED -> ANALYZING -> (AWAITING_CLARIFICATION | PLANNING) -> ROUTING -> QUEUED -> RUNNING -> VALIDATING -> COMPLETED/FAILED. Cancel allowed from QUEUED/RUNNING. Worker is idempotent (job token), checkpoints tasks to DB, recovers INTERRUPTED on startup -> requeue.

## Provider gateway contract
class ProviderAdapter:
  async def list_models() -> list[ProviderModel]
  async def chat(request: ChatRequest) -> ChatResponse  # must record usage tokens
  async def health_check() -> bool
- OpenAICompatibleAdapter(base_url, api_key, timeout, ...) implements it via /chat/completions + /models.
- OpenCodeAdapter = OpenAICompatibleAdapter with base_url default https://api.opencode.example (configurable via OPENCODE_BASE_URL) — never hardcode model names.
- MockProvider returns deterministic canned responses, flagged is_mock=true. Never present mock as real.
- Credentials stored encrypted (Fernet, CREDENTIALS_KEY) in provider_credentials, never returned to frontend, never logged.

## Tool SSRF guard
- web_fetch only allows http/https, blocks 127.0.0.0/8, 10/8, 172.16/12, 192.168/16, 169.254/16, .local, resolves DNS and re-checks. Timeout 10s. Content treated as untrusted.

## Usage tracking
- Every chat/tool/agent run writes usage_records (input/output/cached tokens, cost estimate from model_pricing). Pre-execution reserve quota_reservations, reconcile on completion. Enforce per-user/org/provider limits (429 on exceed).

## Frontend routes
/chat, /projects, /executions/[id], /models, /admin, /settings — all functional, SSE at GET /executions/{id}/events.

## Test contract
- pytest, mock provider default in tests. Must cover: provider registration, discovery, routing filters, entitlement/budget enforcement, all 3 modes, parallel scheduling, DAG cycle detection, cancellation, provider failure fallback, validation, tenant isolation, credential redaction, artifact persistence, worker recovery.

## File ownership (exclusive, no overlaps)
- Beam-DB: backend/app/models.py, backend/alembic/*, backend/seed.py, docker-compose.yml, .env.example
- HY4-Providers: backend/app/services/providers/*, backend/app/services/registry.py, backend/app/services/discovery.py, backend/app/services/benchmarks.py
- HY4-Intelligence: backend/app/services/analyzer.py, backend/app/services/planner.py, backend/app/services/router.py, backend/app/services/validation.py
- HY4-Execution: backend/app/services/orchestration.py, backend/app/services/tools_registry.py, backend/workers/runner.py, backend/app/services/usage.py, backend/app/services/billing.py
- Beam-API: backend/app/core/*, backend/app/db.py, backend/app/schemas/*, backend/app/api/*, backend/app/main.py, backend/requirements.txt, backend/tests/*
- Beam-Frontend: frontend/* (all), plus docs *.md at root
