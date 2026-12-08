# MVP Status

Definition of done reference: ARCHITECTURE.md ��22 (test contract + routes).

## Done
- [x] Backend FastAPI app with routers
- [x] JWT auth + RBAC + tenant scoping
- [x] Projects CRUD
- [x] Conversations/messages
- [x] Providers/models CRUD
- [x] Executions create/cancel/SSE
- [x] Admin entitlements/limits/health
- [x] Frontend routes: /chat, /projects, /executions/[id], /models, /admin, /settings
- [x] Frontend components and dark theme
- [x] Docs and Docker files

## Verified this session (orchestrator smoke, 2026-12-07)
- [x] `pytest backend/tests -q`: 18 passed, 1 skipped (real-provider test, no key)
- [x] 31 tables, `init_db` + `seed.py` (admin@example.com) working
- [x] `/healthz` ok on live uvicorn; admin login + provider create/list, secret redacted
- [x] BASIC user SINGLE execution -> 201 with routing explanation; AUTO -> 403 (entitlement enforced)
- [ ] NOT live-verified: worker end-to-end run to COMPLETED, SSE stream, real provider inference (no keys), `npm run build` (agent-reported pass, tsc exit 0)

## Incomplete / partial
- [ ] Task DAG/agents not exposed via API; execution detail shows events only
- [ ] Benchmark rankings UI is placeholder (no backend list endpoint)
- [ ] Routing policies admin UI is placeholder
- [ ] Usage tracker/quota enforcement partially stubbed
- [ ] Worker recovery and parallel scheduling depend on backend implementation
- [ ] No automated frontend tests
- [ ] Frontend auth guard is client-side only; token in localStorage

Marked incomplete items remain incomplete.
## Cost & Performance Intelligence (frontend, 2026-12-08)
- [x] frontend/lib/costApi.ts (efficiency/detailed/monthly fetchers + types)
- [x] frontend/components/efficiency/EfficiencyReport.tsx (collapsible, collapsed by default)
- [x] frontend/components/efficiency/DetailedComparison.tsx (methodology, assumptions, sources, confidence, quality caveat, subscription impact)
- [x] frontend/components/efficiency/EvidenceBadge.tsx
- [x] frontend/components/efficiency/MonthlyReport.tsx (stats + SVG donut, empty state, demo tag)
- [x] frontend/app/reports/monthly/page.tsx (new route)
- [x] frontend/app/executions/[id]/page.tsx (embeds EfficiencyReport below detail)
- [x] Sidebar link to /reports/monthly
- [x] COST_METHODOLOGY.md (public methodology)
- [ ] Backend efficiency/monthly endpoints not present in this checkout; frontend targets contract paths

## Phase 2 - Frontend validation & cookie auth (2026-12-08)
- [x] `npm run build` passes (exit 0); `npx tsc --noEmit` clean (exit 0)
- [x] `npm test` green (vitest, 8 tests: auth guard redirect x2, evidence badges, UNKNOWN rendering, execution cancel, monthly empty state x2, plus evidence badge levels)
- [x] Frontend auth migrated to cookie-aware transport: `fetch` uses `credentials: "include"`; Bearer token from localStorage still attached when present (fallback)
- [x] CSRF double-submit: reads `csrf_token` cookie and sends `X-CSRF-Token` on POST/PUT/PATCH/DELETE
- [x] Session expiry (401) clears stale token and redirects to `/login`
- [x] SSE streams (`/executions/{id}/events`) use `credentials: "include"` with Bearer fallback
- [ ] Live backend validation: NOT performed (localhost:8000 unreachable at validation time; no servers started). Backend auth contract inspected from source; frontend changes follow documented cookie/CSRF names.
- [ ] Real browser manual checklist: UNVERIFIED-manual (see below). No Playwright/browser e2e was run.

### Manual browser checklist (UNVERIFIED-manual)
1. Login with valid credentials; confirm HttpOnly `access_token`/`refresh_token` cookies set and `csrf_token` readable.
2. Create a project and start an execution from /chat; confirm SSE stream renders events.
3. Open /executions/{id}; click Cancel; confirm status becomes CANCELLED and button calls API.
4. Trigger an error state (invalid provider / budget) and confirm error message renders.
5. Complete an execution and confirm EfficiencyReport expands and shows evidence badges (including UNKNOWN where applicable).
6. Log out and confirm redirect to /login; expired session (401) redirects to /login.

### Responsive / mobile breakpoint coverage
- /chat: no responsive breakpoint classes found; layout uses fixed `w-60` / `w-64` sidebars and `h-[calc(100vh-3rem)]`; recommend `flex-col md:flex-row` + collapsible sidebars for mobile.
- /executions/[id]: no responsive breakpoint classes on page shell; EfficiencyReport uses `grid-cols-1 md:grid-cols-2` and DetailedComparison is fluid; recommend stacking header actions on small screens.
- No redesign performed; classes reported as-is.
