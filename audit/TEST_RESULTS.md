# Test Results
Date: 2026-12-10. All commands run by coordinator unless noted.

## Backend — `cd backend && python -m pytest tests -q`
- **252 passed, 7 skipped** (final, after all fixes). Baseline at audit start: 228 passed.
- Skips (all key-gated, expected): 7 `test_real_inference` live tests (no OPENCODE_API_KEY).
- Focused suites: test_security_fixes 11 passed; test_flow_fixes 13 passed; test_budget_race + test_finance 17 passed; test_lifecycle_e2e 13 passed; test_projects_gallery 9 passed; test_strategy_admin 4 passed.
- During audit: 18 failures + 3 errors appeared after fix waves (CSRF middleware vs shared-cookie TestClient; fail-fast secret validation). Root-caused, fixed (login/register CSRF exemption; cookie-clearing in one test; new backend/.env dev flag file), re-run green.
- `python -m compileall app` clean. Alembic `upgrade head` on scratch sqlite: head `0005_project_gallery`, 38 tables. Live dev DB healed to 0005 in place (data preserved).

## Frontend — `cd frontend`
- `npx tsc --noEmit`: clean (exit 0).
- `npm test -- --run`: **25 passed, 17 files** (was 21/16; +settings gaps fix, +ui-polish).
- `npm run build`: exit 0 (production build, all routes).
- Mid-audit: 1 failure (settings-gaps expectation vs renamed copy) — test updated to assert new honest copy. Dev-server transient compile of a mid-write Sidebar was caught and resolved by clearing `.next` (disk file was always clean).

## Live API verification (running server, admin@example.com)
- Cookie-only auth: login → HttpOnly cookies set → `/auth/me` 200 with cookies alone, 401 anonymous. No Bearer used anywhere.
- CSRF: cookie-auth POST without header → 403; with `X-CSRF-Token` → 201/204 (projects, PATCH, DELETE all methods).
- Strategy: `MAX_QUALITY` → 201; `MANUAL` unknown model → 400 "not a known registered model"; MANUAL unmet-capability → 400 with reasons.
- Type validation: `PATCH /projects {type: bogus}` → 400.
- Monthly: only COMPLETED counted (queued excluded by test).
- Events: `/executions/{id}/events/list` → 200 JSON; SSE stream intact.
- Pagination params accepted; artifact download decodes base64 thumbnails; thumbnail/preview 404 honest when absent.
- `/metrics`, `/readyz`, `/health`, `/healthz` → 200.

## Not tested (blocked / deferred)
- Real provider inference (no OPENCODE_API_KEY) — 7 tests skip with BLOCKER reason.
- Docker builds, Postgres, Redis live (daemon unavailable in this environment).
- Browser E2E with screenshots (headless; routes verified 200 via HTTP, DOM verified via tests + source).
- Backup/restore scripts (exist, untested — no test added).
- Load/concurrency beyond budget-race threads; mobile physical devices.
