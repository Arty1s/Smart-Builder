# Backend Audit — Beam Agent 1

## Run results

- `python -m compileall app` (backend/): **PASS** (no errors).
- `python -m pytest tests -q` (backend/): **228 passed, 7 skipped, 234 warnings** in 66.63s.
- `alembic upgrade head` on temp sqlite (`DATABASE_URL=sqlite:///.../alembic_test.db`, CWD backend/alembic): **PASS**, head = `0005_project_gallery`, **38 tables** (37 app tables + `alembic_version`).

## Findings

### BE-001 — Frontend dashboard treats SSE stream as JSON (contract mismatch)
- Severity: P1
- Component: executions API + frontend dashboard
- Evidence: `backend/app/api/executions.py:771` `stream_events` returns `EventSourceResponse`; `frontend/app/dashboard/page.tsx:88` calls `api.get<any[]>(`/executions/${ex.id}/events`)` expecting a JSON array.
- Root cause: no JSON event-list endpoint exists; `apiFetch` will fail to parse the SSE stream, so latency/verification stats never load (swallowed by `catch {}`).

### BE-002 — N+1 routing-explanation queries in execution list
- Severity: P2
- Component: `app/api/executions.py`
- Evidence: `list_executions` (lines ~660-690) calls `_routing_explanation(db, e)` per row; `_routing_explanation` (178-186) runs a `RoutingDecision` query per execution.
- Root cause: no eager/batch fetch; O(n) queries scale poorly.

### BE-003 — N+1 provider lookup in model registry list
- Severity: P2
- Component: `app/api/models_registry.py`
- Evidence: `list_models` (14-34) queries `Provider` inside the per-model loop.
- Root cause: missing join/prefetch.

### BE-004 — Unbounded full-table scan of artifacts for project views
- Severity: P2
- Component: `app/api/projects.py`
- Evidence: `_project_artifacts` (93-108) runs `db.query(Artifact).all()` and filters in Python; `_resolve_thumbnail_artifact` (111-130) calls it.
- Root cause: no indexed/filtered query by execution/org; O(total artifacts) per request and cross-tenant scan even if filtered.

### BE-005 — Quota/entitlement enforcement swallows unexpected errors
- Severity: P1
- Component: `app/api/executions.py`
- Evidence: `_check_quota` (100-124) catches all exceptions except `HTTPException` from usage service; `_enforce_entitlement` (74-98) catches broad `Exception`.
- Root cause: failures in quota/entitlement services are silently ignored, potentially allowing execution creation without quota/entitlement checks.

### BE-006 — Benchmark run accepts client-supplied organization_id without tenant assertion
- Severity: P2
- Component: `app/api/benchmarks.py`
- Evidence: `run_benchmarks` (94-101) sets `org_id = payload.organization_id` with no `assert_org_access`.
- Root cause: admin can target arbitrary org; even admin-scoped, no membership verification.

### BE-007 — CSRF protection missing on most mutating routers
- Severity: P2
- Component: core deps / routers
- Evidence: `csrf_protect` exists (`app/core/deps.py:127`) but only auth/admin-flags/admin-entitlements/admin-limits/benchmarks-trigger use it; projects, conversations, executions, providers, models, artifacts, cost-intelligence mutations do not.
- Root cause: cookie-auth browser clients are not uniformly protected against CSRF on state-changing routes.

### BE-008 — No pagination on list endpoints
- Severity: P2
- Component: API routers
- Evidence: `list_projects`, `list_conversations`, `list_executions`, `list_providers`, `list_models`, `list_artifacts`, admin lists (except audit-events) return `.all()` with no limit/offset.
- Root cause: unbounded result sets; only audit-events supports pagination.

### BE-009 — Register TOCTOU on empty-organization join
- Severity: P2
- Component: `app/api/auth.py`
- Evidence: `register` (108-116) checks `member_count` then creates user/membership in separate statements without locking.
- Root cause: concurrent registrations can both observe 0 members and join the same tenant.

### BE-010 — Circular FK between organizations/users; SQLite FK enforcement off by default
- Severity: P2
- Component: `app/models.py` / DB layer
- Evidence: `Organization.owner_id` FK to `users.id` (108-110) and `User.organization_id` FK to `organizations.id` (125-127); conftest warning "Can't sort tables for DROP; unresolvable foreign key dependency"; `_make_engine` does not enable `PRAGMA foreign_keys`.
- Root cause: cyclic dependency + no FK enforcement risks orphan rows.

### BE-011 — Migration chain uses create_all, hiding drift; env metadata omits refresh_tokens
- Severity: P2
- Component: alembic
- Evidence: `0001_initial.py:30-32` and `0002_cost_intelligence.py:30-32` call `Base.metadata.create_all`; `alembic/env.py:17-20` imports only `backend.app.models.Base` (not `refresh_store`), so autogenerate metadata excludes `refresh_tokens`.
- Root cause: migrations are not truly incremental; schema drift can go unnoticed.

### BE-012 — Refresh token table has no ORM model (metadata-only)
- Severity: P3
- Component: `app/core/refresh_store.py`
- Evidence: table registered directly on `Base.metadata` (60-83) with no corresponding model in `app/models.py`.
- Root cause: works via create_all, but ORM-level tooling/autogenerate cannot see it.

### BE-013 — Usage dedup uses `task_id IS :tid` (NULL semantics)
- Severity: P2
- Component: `app/workers/runner.py`
- Evidence: `SqlAlchemyUsageBridge.add_record` (804-813) dedups with `task_id IS :tid`; when tid is None, `IS NULL` may not match as intended and can skip/allow duplicates.
- Root cause: fragile idempotency predicate; billing double-count risk.

### BE-014 — create_execution commits before enqueue with rollback/re-commit
- Severity: P2
- Component: `app/api/executions.py`
- Evidence: `create_execution` commits at 603-605, then `_enqueue_execution` (628-632); on failure it calls `db.rollback()` (634/640) then re-commits (656).
- Root cause: partial lifecycle state and inconsistent commit boundaries.

### BE-015 — Unvalidated dict payload in conversation move
- Severity: P3
- Component: `app/api/conversations.py`
- Evidence: `move_conversation` (121-145) accepts `payload: dict | None` and manually coerces fields.
- Root cause: bypasses Pydantic validation and OpenAPI schema.

### BE-016 — Thumbnail download returns base64 text, not decoded bytes
- Severity: P3
- Component: `app/api/projects.py`
- Evidence: `get_thumbnail` (218-228) calls `_artifact_bytes` (71-90), but `download_artifact` (frontend) fetches `/artifacts/{id}/download` which returns raw base64 string encoded as UTF-8 (`app/api/artifacts.py:82-101`).
- Root cause: content stored base64 but not consistently decoded on download.

### BE-017 — JWT carries org/admin claims with long expiry
- Severity: P2
- Component: `app/core/security.py` / auth
- Evidence: `create_access_token` (46-54) embeds `org`/`admin` from `_token_payload` (auth.py:57-58); `ACCESS_TOKEN_EXPIRE_MINUTES` default 1440.
- Root cause: stale privileges persist up to 24h after org/role changes.

### BE-018 — Dev CORS wildcard with credentials
- Severity: P2
- Component: `app/main.py` / config
- Evidence: `main.py:72-80` sets `allow_credentials=True` with origins from `CORS_ORIGINS` default `"*"` (config.py:79).
- Root cause: browsers reject wildcard origins with credentials; cookie-auth dev flows fail.

### BE-019 — Multi-org users: monthly report uses only primary org
- Severity: P3
- Component: `app/api/cost_intelligence.py`
- Evidence: `monthly_report` (496-577) uses `primary_org_id(db, user)` and filters `Execution.organization_id == org_id`.
- Root cause: users in multiple orgs only see one org's monthly data.

### BE-020 — Efficiency report schema drops frontend-expected fields
- Severity: P3
- Component: `app/schemas/cost_intelligence.py`
- Evidence: `EfficiencyReportRead` (172-186) has `extra="forbid"` and no `routing_explanation`/`is_demo`, while frontend `EfficiencyReport` expects them.
- Root cause: backend never returns these fields; minor contract drift.

### BE-021 — Audit-event details redaction key-matching broad
- Severity: P3
- Component: `app/services/audit.py`
- Evidence: `_is_sensitive_key` (49-54) drops any key containing substring `"key"`, which can over-redact benign fields (e.g. `keyboard`), but not a security issue.
- Root cause: substring-based redaction.

## What is genuinely solid

- Auth hardening: hashed refresh tokens, single-use rotation with reuse detection, CSRF double-submit, cookie transport, production fail-fast config validation.
- Tenant isolation primitives (`_tenant.py`, `deps.py`) are consistently used in most routers; cross-tenant access returns 404.
- Worker CAS claiming and token-guarded writes provide idempotency for execution lifecycle.
- Alembic upgrade to head succeeds on a fresh SQLite DB; all 38 tables created.
- Test suite: 228 passed, 7 skipped; compileall clean.
- Audit logging redacts sensitive keys and log redaction masks tokens/cookies.

## What is mocked

- Executions route to `MockProvider`/`mock-echo` by default when no verified models exist; routing explanation explicitly flags mock fallback.
- Benchmark trigger and some admin endpoints are stubs returning queued/None when services unavailable.
- Thumbnail refresh returns a queued job id without actual rendering unless playwright/chromium present.

## What is broken / risky

- Dashboard latency stats never load due to SSE-vs-JSON mismatch (BE-001).
- Quota/entitlement failures can be silently bypassed (BE-005).
- Multi-org/multi-tenant edge cases (single primary org scoping, benchmark org spoofing, register race) need hardening.
- Performance risks: N+1 queries and full-table scans (BE-002/003/004/008).
- Migration chain is not truly incremental and autogenerate metadata omits refresh_tokens (BE-011/012).
