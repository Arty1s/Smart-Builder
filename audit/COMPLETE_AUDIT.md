# Complete Audit — findings, fixes, verification
Source reports: `audit/findings/01-backend.md`, `02-frontend.md`, `03-uidesign.md`, `04-ux-copy.md`, `05-orchestration.md`, `06-security.md`, `07-performance.md`, `08-strategy.md` (Beam investigators, read-only).
Fixes: 4 Beam fix agents + coordinator integration. Verification: full suites + live API checks (see TEST_RESULTS.md).

Status key: FIXED (verified) · PARTIAL (residual noted) · DEFERRED (needs decision/infra) · DOCUMENTED (by design, recorded).

## Backend / API / DB (BE)
| ID | Sev | Status | Evidence / resolution |
|---|---|---|---|
| BE-001 events SSE-as-JSON | P1 | FIXED | `GET /executions/{id}/events/list` JSON added; dashboard uses it; live 200. SSE stream untouched. |
| BE-002 routing-explanation N+1 | P2 | FIXED | Batched IN query. |
| BE-003 provider lookup N+1 | P2 | FIXED | Prefetch/join. |
| BE-004 unscoped artifact scan | P2 | FIXED | Tenant-scoped by execution chain; thumbnail resolution uses tenant helpers. |
| BE-005 quota/entitlement swallow | P1 | FIXED | Unexpected errors → 503; denials map 402/403. Covered by tests. |
| BE-006 benchmark org spoof | P2 | FIXED | `assert_org_access` on payload org. |
| BE-007 CSRF gaps | P2 | FIXED via middleware | Central `csrf_middleware` covers all cookie-auth mutations; login/register exempt (credential endpoints). Endpoint deps retained where present. |
| BE-008 no pagination | P2 | FIXED | limit/offset (default 100, max 500), bare lists preserved. |
| BE-009 register TOCTOU | P2 | FIXED | IntegrityError → generic 400 (no enumeration). |
| BE-010 FK pragma off | P2 | FIXED | `PRAGMA foreign_keys=ON` for sqlite. |
| BE-011 migration drift (create_all) | P2 | PARTIAL | New revisions incremental; 0001/0002 still create_all. Do not regenerate history without backup. |
| BE-012 refresh table no ORM model | P3 | DOCUMENTED | Works; autogenerate blind spot recorded. |
| BE-013 usage dedup NULL | P2 | FIXED | Portable IS NULL branch. |
| BE-014 commit boundaries | P2 | DOCUMENTED | Create-then-enqueue with rollback is intentional (201 snapshot + async advance); covered by lifecycle tests. |
| BE-015 move payload unvalidated | P3 | FIXED | Pydantic `ConversationMove`. |
| BE-016 base64 download | P3 | FIXED | `encoding` flag honored; binary sniff for image/*; text untouched; opaque filenames. |
| BE-017 long JWT claims | P2 | FIXED | Access TTL 1440→60min. |
| BE-018 CORS wildcard+creds | P2 | FIXED (prod) | Fail-fast rejects `*` in production; dev wildcard retained for localhost:3000↔8000. |
| BE-019 single-org monthly | P3 | FIXED | Optional tenant-asserted `organization_id`. |
| BE-020 efficiency schema drift | P3 | FIXED | Extra ignore + routing/is_demo fields. |
| BE-021 over-redaction | P3 | DOCUMENTED | Harmless; substring match kept (safety > precision). |

## Orchestration / routing (AI)
| ID | Sev | Status |
|---|---|---|
| AI-001 cost not from tokens | P1 | FIXED — worker prices real tokens via registry; unknown cost flagged, counted conservatively. |
| AI-002 strategies collapse w/o eligible models | P1 | DOCUMENTED — honest fallback; needs real models to differ. MANUAL unknown → 400 (verified live). |
| AI-003 neutral defaults look measured | P2 | FIXED — `is_assumption` flags in breakdowns. |
| AI-004 usage rows lack provenance | P2 | FIXED — model id + is_mock persisted. |
| AI-005 budget bypass on zero cost | P2 | FIXED — unknown cost counted conservatively toward cap. |
| AI-006 same-model escalation loop | P2 | FIXED — skip identical model; `skipped_same`. |
| AI-007 optimistic VERIFIED | P3 | DOCUMENTED — shape-only validation; open-ended capped at PARTIALLY. |
| AI-008 MANUAL strict | — | CORRECT AS-IS — no substitution, explicit 400s. |

## Security (SEC)
| ID | Sev | Status |
|---|---|---|
| SEC-001 fail-open prod config | P0 | FIXED — always fail-fast unless ALLOW_DEV_DEFAULTS; templates ship safe values. Local dev uses gitignored `backend/.env`. |
| SEC-002 CSRF gaps | P1 | FIXED — middleware + login/register test corrections. Live-verified (403 without header, 201/204 with). |
| SEC-003 artifact cross-tenant | P1 | FIXED — tenant-scoped resolution. |
| SEC-004 benchmark org | P1 | FIXED. |
| SEC-005 no size limits | P1 | FIXED — max_length on key fields (prompt 20k, names, urls). No global body cap — PARTIAL (reverse-proxy limit recommended). |
| SEC-006 long tokens | P2 | FIXED — 60min access TTL. |
| SEC-007 worker endpoints global | P2 | DEFERRED — needs product decision (superadmin role vs remove). Any org admin can trigger global worker run. Documented risk. |
| SEC-008 private provider URLs | P2 | FIXED — default deny; `ALLOW_PRIVATE_HOSTS` opt-in. |
| SEC-009 webfetch buffering/rebind | P2 | PARTIAL — bounded streaming + Content-Length cap done; DNS pinning still best-effort. |
| SEC-010 audit gaps | P2 | PARTIAL — providers/models/entitlements/limits covered; conversations/executions/projects/artifacts/benchmarks rely on middleware request logging only. |
| SEC-011 no session revocation | P2 | DOCUMENTED — logout revokes refresh; 60min access TTL bounds exposure; no password-change endpoint (needs decision). |
| SEC-012 localStorage JWT | P2 | FIXED — cookie-only auth; live-verified login→me→create→cancel with zero Bearer use. |
| SEC-013 user enumeration | P3 | FIXED — generic message. |
| SEC-014 error detail leaks | P3 | FIXED — generic surfaces, server logs kept. |
| SEC-015 filename injection | P3 | FIXED — opaque names. |
| SEC-016 prompt-injection envelope | P3 | DEFERRED — web tools tagged untrusted; file/artifact/DB content not uniformly wrapped. Needs policy decision. |
| SEC-017 non-durable limits | P3 | DOCUMENTED — memory fallback logged; Redis optional. |
| SEC-018 unpinned deps/placeholder secrets | P3 | FIXED — redis+psycopg2 added; templates use invalid-by-default secrets. No lockfile — DOCUMENTED. |

## Frontend (FE)
All 24 FE items FIXED except: FE-002 PARTIAL (server org-scoped; project tab shows org artifacts — acceptable, labeled), FE-012 FIXED (loading + error reset), FE-016 FIXED (admin-gated fetches/saves), FE-007 FIXED (ThemeProvider hook).
FE-003 attachments removed (no backend endpoint — honest). FE-006 cookie-only live-verified.

## UX (UX) — all FIXED except UX-011 (global "/" shortcut steals focus — DEFERRED P3, needs input-scope design).
## UI (UI) — all FIXED except UI-011 accepted as spec-compliant (rounded-2xl = 16px cards per spec; composer rounded-3xl = 24px per spec), UI-012 PARTIAL (desktop min sizes; touch 44px not guaranteed on dense icon buttons), UI-013 FIXED (mobile drawer added by coordinator), UI-014 FIXED (Shell deleted; projects EmptyState unified).
## Strategy/copy (ST) — all FIXED except ST-004 (needs billing decision), ST-008/ST-010 (need real models to substantiate; documented blocker).
## Perf/infra (PF) — FIXED: 001,002,003,004,005,007,009,010,012,015. DOCUMENTED: 008,013,014. DEFERRED: 006 (bundle splitting), 011 (backup test).
