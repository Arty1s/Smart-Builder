# Security Audit
Method: OWASP-minded static review + safe TestClient checks (Agent 6) + fixes + live re-verification. No secrets in this report. No destructive testing performed.

## Verified controls (with evidence)
- Tenant isolation: cross-user reads → 404; spoofed org_id → 403; invalid token → 401; unauthenticated admin routes → 401 (TestClient, Agent 6).
- Cookie auth + CSRF: login/register exempt; all other cookie-auth mutations require double-submit header (live: 403 without, 201/204 with, all methods).
- Refresh rotation: single-use, reuse revokes family, hash at rest (13 hardening tests).
- Credential storage: Fernet-encrypted provider secrets; redaction in logs/responses (tests assert).
- Fail-fast config: placeholder secrets rejected always unless explicit dev opt-in; production requires allowlist CORS + CSRF.
- Private-network SSRF default-deny for provider base URLs; webfetch SSRF blocklist + bounded 2MB streaming (DNS pinning best-effort).
- Input limits on key fields; generic register message (no enumeration); generic error surfaces.
- Audit: auth/entitlement/provider/model mutations persisted; admin reads available.

## Residual risks (accepted or needs decision)
1. Worker admin endpoints are global to any org admin (SEC-007) — needs superadmin role decision.
2. Access JWTs valid up to 60 min post-logout; no password-change/session-inventory endpoints (SEC-011).
3. Rate limits in-memory unless Redis configured; reset on restart (SEC-017).
4. Audit trail incomplete for conversation/execution/project/artifact/benchmark mutations (middleware logs only) (SEC-010 partial).
5. Code exec best-effort sandbox; public use stays OFF (CODE_EXEC_ENABLED=false).
6. Prompt-injection envelope inconsistent across tool outputs (SEC-016).
7. No global request body cap — enforce at reverse proxy (SEC-005 partial).
8. Dependencies unpinned (no lockfile); supply-chain risk on fresh installs.
9. An external local process probes `GET /health` + `GET /v1/models` ~1/s (not our code; `/v1/models` correctly 404s; `/health` alias answers 200).

## Not audited here
Penetration testing, dependency CVE scan with network DB, secret scanning of git history, production TLS/headers (infra-dependent).
