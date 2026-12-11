# Architecture Completion — Integration Contract (2026-12-10)

Target: the AI Orchestration Platform diagram. No mock-as-real. Unknowns stay unknown.

## Verified model IDs (use these, no substitutes)
- Muse Spark 1.3 → `opencode-go/muse-spark-1.3-contributor`
- HY4 Flash → `opencode-go/hy4-flash`
- Beam → `opencode-go/beam-contributor`

## Migration chain (each team writes ONLY its own revision file)
- 0005_project_gallery (exists)
- Team1 → `0006_context_memory.py` (down_revision 0005_project_gallery)
- Team3 → `0007_api_keys_sessions.py` (down_revision 0006_context_memory)
- Team5 → `0008_billing_lifecycle.py` (down_revision 0007_api_keys_sessions)
Rules: idempotent guards (`_has_table/_has_column`), no create_all, sqlite-safe (batch_alter_table for FK), never touch prior revisions.

## New module map (exclusive ownership)
- Team1 Muse: `backend/app/services/context_builder.py`, `embeddings.py`, `retrieval.py`, `backend/app/api/context.py`, `backend/tests/test_context_memory.py`, `MIGRATION 0006`
- Team2 HY4: `backend/app/services/orchestration.py`, `planner.py`, `validation.py`, `evaluator.py`, `backend/tests/test_agent_handoff.py`, `backend/tests/test_validation_depth.py`
- Team3 HY4: `backend/app/services/api_keys.py`, `backend/app/api/v1.py`, `backend/app/api/keys.py`, `backend/app/api/auth.py`, `backend/app/core/body_limit.py`, `backend/app/schemas/auth.py`, `backend/tests/test_external_api.py`, `backend/tests/test_auth_lifecycle.py`, `MIGRATION 0007`, `docs/EXTERNAL_API.md`
- Team4 Beam: `backend/app/services/storage.py`, `backend/app/core/tracing.py`, `backend/app/api/ops.py`, `backend/app/api/artifacts.py` (storage delegation only), `backend/tests/test_storage_tracing.py`, `.github/workflows/ci.yml`, `backend/scripts/loadtest.py`, `OBSERVABILITY.md`, `Dockerfile` storage env
- Team5 Beam: `backend/app/services/billing.py`, `backend/app/api/billing.py`, `backend/app/api/webhooks.py`, `backend/tests/test_billing_lifecycle.py`, `MIGRATION 0008`, `billing/` none else
- Team6 Beam (verify): read-only + `audit/VERIFICATION_REPORT.md` only

## Shared contracts (do not change unilaterally)
- Context: `ContextBuilder.build(db, *, user, task, budget_tokens, project_id=None, conversation_id=None) -> ContextBundle{text, segments[], tokens_used, excluded[]}`; embeddings deterministic float32 list[512] (hash-based, versioned "hashv1") — no external calls; retrieval filters by org_id+project_id at SQL level.
- Storage: `StorageBackend` protocol: `put(key, data, content_type)->meta`, `get(key)->bytes`, `signed_url(key, ttl)->str`, `delete(key)`, `health()->dict`. Default `LocalStorage` (files under STORAGE_PATH); `S3Storage` when S3_* env present (boto3). Tenant prefix `org-{id}/`.
- Tracing: `traced(name, **attrs)` context manager + `span(kind, name, status, duration_ms, attrs)` rows; JSON export at `/metrics/traces`; correlation id from contextvar.
- API keys: `sk_live_<32>` secret shown once, SHA-256 at rest, scopes list, prefix for display; auth via `X-API-Key`; `/api/v1/...` only, never admin/worker.
- Billing: test mode default; `POST /billing/checkout` (test receipt), `POST /billing/webhook` (HMAC SHA-256 signature via BILLING_WEBHOOK_SECRET, idempotent by event id), `GET /billing/subscription`, `POST /billing/cancel`, plan change with proration NOT implemented (state transitions only).
- Orchestration handoff: each agent task input includes `upstream_outputs` (dict task_name→output text truncated to budget) and `shared_artifacts` list; validator receives upstream for cross-check; conditional tasks `when` field evaluated against upstream status.

## Global rules
- Preserve existing 252 backend / 25 frontend tests green. Add tests for each deliverable.
- No secrets in code/logs/artifacts. Never log prompts at INFO.
- No fake data. If a provider/renderer is absent: honest error/state.
- Do not edit `backend/app/main.py` — coordinator wires routers.
- Python 3.11, sync SQLAlchemy unless already async in file.
