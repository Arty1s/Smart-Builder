# Performance & Infra Audit (Agent 7)

Scope: docker-compose, Dockerfiles, requirements, frontend bundle, backend lifespan/worker, rate limiter, ops endpoints, migrations, backup/restore, env templates, SSE, unbounded queries. Docker daemon unavailable in this environment, so container builds/runs were not executed; findings are from static inspection plus local tests/build artifacts.

## Measurements

- Backend tests: `python -m pytest --durations=10 -q` -> 228 passed, 7 skipped, 234 warnings in 66.75s. Slowest: `tests/test_benchmarks_async.py::test_suite_version_recorded` 7.86s; next `test_tenant_isolation2_cross_org_and_spoofing` 1.45s; `test_login_throttle_returns_429_with_retry_after` 1.34s.
- Frontend build (existing `frontend/build.log`): First Load JS per route: `/chat` 449 kB (route 362 kB); `/executions/[id]` 96.7 kB; `/login` 99 kB; most others 91-96 kB; shared by all 87.2 kB.
- Redis module not installed in this environment; psycopg2 not installed. `redis` and `psycopg2-binary` are absent from `backend/requirements.txt`.

## Findings

### PF-001 — Production backend image cannot talk to Postgres/Redis (P0)
- Evidence: `backend/requirements.txt` lists neither `redis` nor `psycopg2`/`psycopg2-binary`; `backend/Dockerfile` runs `pip install -r requirements.txt` only; `docker-compose.yml` sets `DATABASE_URL=postgresql+psycopg2://...` and `REDIS_URL=redis://redis:6379/0`.
- Root cause: dependency manifest is incomplete for the documented production stack, so the containerized API/worker will fail at import/connection time.

### PF-002 — Root env template omits ENV and security vars (P0)
- Evidence: root `.env.example` has only DB/Redis/JWT/CREDENTIALS/OPENCODE/STORAGE/LOG_LEVEL; backend/.env.example documents ENV, CORS, rate limits, cookie/CSRF, tenant flags. `app/core/config.py` fail-fast only when `is_production` (ENV/APP_ENV production).
- Root cause: a deployer following the root template can run with dev defaults (placeholder secrets, wildcard CORS) even in production because ENV is never set to production.

### PF-003 — Worker SQL uses non-portable `IS :param` predicates (P1)
- Evidence: `backend/app/workers/runner.py` lines ~374/807/845: `job_token IS :token`, `task_id IS :tid`.
- Root cause: `IS` comparison to a bound parameter is SQLite-tolerant but not standard Postgres SQL; worker claim/usage de-dup paths are untested against Postgres.

### PF-004 — Unbounded list queries (P1)
- Evidence: `backend/app/api/conversations.py` `list_conversations` returns `.all()` with no limit/offset; `projects.py` `list_projects` `.all()`; `artifacts.py` `list_artifacts` `.all()`; `list_messages` `.all()`.
- Root cause: no pagination, so memory and latency grow with data size.

### PF-005 — N+1 / full-table artifact scan (P1)
- Evidence: `backend/app/api/projects.py` `_project_artifacts` calls `db.query(Artifact).all()` then filters in Python; `_resolve_thumbnail_artifact` loops candidates.
- Root cause: no DB-level filter/join on execution_id/project_id; O(total artifacts) per project read.

### PF-006 — Heavy frontend bundle on /chat (P2)
- Evidence: build.log First Load JS `/chat` 449 kB (route 362 kB); dependencies include react-markdown, remark-gfm, highlight.js.
- Root cause: large markdown/highlight stack shipped in main route bundle without lazy/dynamic import.

### PF-007 — SSE drops on idle / no keep-alive (P2)
- Evidence: `backend/app/api/executions.py` `stream_events`: polls every `poll_interval_ms`, breaks after `max_idle` (default 60) idle polls (~30s at 500ms), no heartbeat event.
- Root cause: proxies/load balancers may close idle SSE connections; clients receive TIMEOUT even if execution still running.

### PF-008 — Rate limiter degrades to per-process memory (P2)
- Evidence: `backend/app/services/rate_limit.py` `_try_redis` caches availability for process lifetime; falls back to `_memory_buckets` when Redis missing/unreachable; `get_backend()` reports memory.
- Root cause: in multi-instance or Redis-down scenarios limits are not shared and reset on restart; cached "unavailable" is not retried.

### PF-009 — Migration docs/paths mismatch (P2)
- Evidence: `alembic.ini` lives in `backend/alembic/` and says run from `backend/alembic`; DEPLOYMENT.md says `alembic upgrade head` from backend; `migrate.py` uses create_all not Alembic.
- Root cause: operators following docs hit "No script_location"; two competing migration stories.

### PF-010 — Artifact storage has no size cap (P2)
- Evidence: `backend/app/services/workers/runner.py` `add_artifact` stores full `content` in `extra` JSON with `size_bytes` only; no max; `artifacts.py` returns content verbatim.
- Root cause: unbounded payload can bloat DB and responses.

### PF-011 — Backup/restore untested and doc gaps (P3)
- Evidence: `backend/scripts/backup.py`/`restore.py` exist; OPERATIONS.md documents commands; no tests in `backend/tests`; production backup requires `--i-am-sure` but docs' SQLite command omits it.
- Root cause: restore path and prod gating not verified in CI.

### PF-012 — Demo seed uses weak credentials and no prod guard (P3)
- Evidence: `backend/seed.py` creates `admin@example.com` / `admin123`; no ENV check before seeding.
- Root cause: manual seed can introduce known credentials into production if run.

### PF-013 — Unused WORKER_RECOVERY setting (P3)
- Evidence: `app/core/config.py` defines `WORKER_RECOVERY=True`; no references besides config.
- Root cause: dead config; lifespan always runs recovery hook regardless.

### PF-014 — In-memory metrics only (P3)
- Evidence: `backend/app/api/ops.py` stores counters in process-local dict; `/metrics` not Prometheus format.
- Root cause: metrics reset on restart and are not scrape-friendly.

### PF-015 — Duplicate frontend dependency (P3)
- Evidence: `frontend/package.json` lists `"lucide-react"` twice.
- Root cause: manifest hygiene; npm install warns but resolves.

## Prod-ready vs blocks launch

Prod-ready (with single instance + careful ops): health/readiness endpoints (`/healthz`, `/readyz` with DB+optional Redis), fail-fast production config validation, cookie/CSRF controls, rate limiting with Redis fallback, worker crash recovery via requeue, backup/restore scripts, Alembic migrations (when run from correct dir), frontend production build.

Blocks launch: PF-001 (missing DB/Redis drivers in image) and PF-002 (root env template can silently run dev mode in prod). Also strongly recommend fixing PF-003 before using Postgres worker, PF-004/PF-005 for any real data volume, and PF-007/PF-009 for operational reliability.
