# MVP Status

Definition of done reference: ARCHITECTURE.md §22 (test contract + routes).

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
