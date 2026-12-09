# Production Readiness Checklist
Legend: PASS · PARTIAL · FAIL · NOT TESTED.

| Area | Status | Notes |
|---|---|---|
| Functionality (core journeys) | PASS | Register→project→chat→strategy→result→artifacts→history verified live + tests. |
| UI (visual system) | PASS | Tokens match spec; contrast fixed (dark button/accent text); no screenshots possible headless — owner review pending. |
| UX (3 personas) | PARTIAL | Good/acceptable per UX_AUDIT; onboarding thin; no browser E2E. |
| Accessibility | PARTIAL | Focus trap, labels, ARIA tabs, drawer, rings; no screen-reader/browser run; "/" shortcut + touch targets residual. |
| Backend reliability | PASS | 252 tests; idempotent worker; recovery hook; FK pragma; portable SQL. |
| AI orchestration | PARTIAL | 4 modes + cancel/timeout/budget/retry verified (mock). Real inference NOT TESTED (no key). |
| Security | PARTIAL | Hardening verified (see SECURITY_AUDIT); residual list acknowledged. |
| Performance | PARTIAL | N+1/pagination fixed; bundle heavy (/chat 449kB); no load test. |
| Database | PASS | Alembic to 0005 verified scratch + live; seed guards in place. |
| Billing | FAIL (by design) | Test mode only; no provider, no webhooks, provisional prices. Launch blocker. |
| Infrastructure | PARTIAL | Compose/docs/scripts exist; Docker/Postgres/Redis NOT TESTED (daemon unavailable). |
| Monitoring | PARTIAL | /metrics, /readyz, structured logs; in-memory metrics, no alerting. |
| Error recovery | PASS | Cancel/retry/recovery tested; 404-as-empty; generic errors server-side. |
| Documentation | PASS | Architecture, deployment, ops, methodology, security notes current. |

## Launch gates (all must clear before public launch)
1. OPENCODE_API_KEY (or equivalent) + live inference validation on staging.
2. Docker Compose boot with Postgres + Redis; worker + web healthy.
3. Billing provider integration in test mode → approval → provisional prices confirmed or revised.
4. Superadmin/worker-endpoint decision + password/session management decision.
5. Real 3D mascot PNG dropped at frontend/public/skept-owl.png.
6. Browser-level UX + accessibility pass (screenshots, screen reader, mobile devices).
7. Backup/restore drill against non-production data.
8. Security sign-off on residual risks (SECURITY_AUDIT.md).
