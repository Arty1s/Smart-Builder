# Security Review V4 — Just-Built Surface

**Auditor:** Beam (independent security audit)
**Scope:** OAuth, password reset/email verification, mailer, project files, feedback API, worker heartbeat/system_load.
**Method:** Static review of uncommitted changes + automated probes (`backend/tests/test_security_v4.py`).
**Result:** Probe suite `16 passed, 6 xfailed`. Full regression `912 passed, 7 skipped, 34 xfailed, 0 failed`.

## Severity summary

| Severity | Count |
|----------|-------|
| High     | 0     |
| Medium   | 5     |
| Low      | 9     |

No critical/high exploitable defects were confirmed; all medium findings are defense gaps or missing tenant checks, not direct RCE/data-exfil in the default configuration. Several are mitigated by the framework (Starlette header encoding) or by provider-side verification.

## Findings

### V4-001 — OAuth PKCE verifier not enforced at token exchange (Medium)
- **File:** `backend/app/api/auth.py:648-658`, `backend/app/services/oauth.py:140-180`
- **Issue:** `oauth_callback` reads the PKCE verifier from a cookie but, if it is missing, calls `exchange_code(..., code_verifier=None)`, which simply omits `code_verifier` from the token request. A provider that does not strictly enforce PKCE would accept the exchange, defeating PKCE. The verifier must be mandatory when a challenge was issued.
- **Repro:** `test_oauth_callback_requires_pkce_verifier` (xfail).
- **Recommended fix:** Require a non-empty verifier cookie before exchange; on missing/empty verifier, redirect to the failure URL. Pass `code_verifier` as a required argument.

### V4-003 — Project-file extension allowlist bypassed via content-type (Medium)
- **File:** `backend/app/api/projects.py:420-432`, `backend/app/services/project_files.py:180-195`
- **Issue:** For an extension not in `ALLOWED_EXTENSIONS`, the upload is still accepted when `is_text_like(content_type, ext)` is true. An attacker can upload `bad.exe` with `Content-Type: text/plain` and pass the allowlist. `is_text_like` also matches overly broad substrings (`"json"`, `"text"`, etc.).
- **Repro:** `test_project_file_extension_allowlist_bypass` (xfail).
- **Recommended fix:** Enforce the extension allowlist independently of content-type; validate content-type against a fixed allowlist; sniff magic bytes for known binary types.

### V4-004 — Stored XSS via content-type on download (Medium)
- **File:** `backend/app/api/projects.py:525-531`
- **Issue:** Download serves the user-supplied `content_type` verbatim as `media_type` with only `attachment` disposition. Browsers may still render `text/html`/`image/svg+xml` payloads if the response is opened directly; no `X-Content-Type-Options: nosniff` is set.
- **Repro:** `test_project_file_stored_content_type_xss` (xfail).
- **Recommended fix:** Sanitize/allowlist `content_type` at upload against a fixed set; always set `X-Content-Type-Options: nosniff` on download; force `application/octet-stream` for unknown types.

### V4-005 — Feedback stats endpoint leaks cross-tenant data (Medium)
- **File:** `backend/app/api/feedback.py:156-161`
- **Issue:** `GET /feedback/models/{model_id}/stats` calls `satisfaction_stats(db, model_id)` with no authentication of model ownership or tenant scoping. Any authenticated user can read aggregate satisfaction stats for any model id, including models belonging to other tenants.
- **Repro:** `test_feedback_stats_cross_tenant_leakage` (xfail).
- **Recommended fix:** Resolve the model via `get_model` (tenant-scoped) and 404 if inaccessible; scope `satisfaction_stats` to the caller's org or to models they can access.

### V4-006 — Worker heartbeat table grows unbounded (Medium)
- **File:** `backend/app/services/system_load.py:206-214`
- **Issue:** `record_heartbeat` inserts a new row on every beat; nothing prunes stale rows or deduplicates per worker. Over time the table grows without bound and distinct `worker_id` values inflate `workers_alive_count`.
- **Repro:** `test_worker_heartbeat_same_worker_creates_duplicate_rows` (xfail).
- **Recommended fix:** Upsert by `worker_id` (update `beat_at` in place) or prune rows older than the retention window; cap distinct worker ids.

### V4-007 — OAuth linking can verify unverified local accounts (Medium, design risk)
- **File:** `backend/app/services/oauth.py:634-645`
- **Issue:** When a provider reports a verified email matching an existing local user, `find_or_create_user` links the accounts and sets `is_verified=True`, even if the local account was never verified. An attacker who can obtain a provider account whose email the provider marks verified for a victim address can take over the local account without password re-authentication.
- **Repro:** manual review.
- **Recommended fix:** Only auto-link when the local account is already verified or has no password; otherwise require password re-authentication or a verified-email challenge before linking.

### V4-008 — `/system-load` endpoint is unauthenticated (Low)
- **File:** `backend/app/api/ops.py:238-291`
- **Issue:** The endpoint exposes model ids, in-flight/queued counts, and worker counts without authentication.
- **Repro:** `test_system_load_requires_auth` (xfail).
- **Recommended fix:** Require authentication (or restrict to admin) for operational metrics.

### V4-009 — Context builder sanitizer misses opening/case variants (Low)
- **File:** `backend/app/services/context_builder.py:17-25`
- **Issue:** `sanitize_untrusted` only neutralizes the exact lowercase closing tag `</untrusted_document`. Opening tags and alternate casing (`</UNTRUSTED_DOCUMENT`) are not escaped, which could confuse a model's parsing of the wrapper.
- **Repro:** manual.
- **Recommended fix:** Escape all `<`/`>` in untrusted content or strip tags; apply case-insensitive replacement.

### V4-010 — Size caps load whole request body (Low)
- **File:** `backend/app/api/projects.py:412` (and thumbnail upload)
- **Issue:** `await file.read()` buffers the entire upload before the size check, enabling memory exhaustion up to the body-limit middleware threshold.
- **Repro:** manual.
- **Recommended fix:** Stream with a running byte counter and abort early at the cap.

### V4-011 — Unsafe Content-Disposition construction (Low, mitigated)
- **File:** `backend/app/api/projects.py:531`, `backend/app/services/project_files.py:135-148`
- **Issue:** The download builds `Content-Disposition: attachment; filename="{name}"` from the raw stored name, and `validate_name` permits quotes/newlines. Starlette currently percent-encodes the value, preventing injection, but the construction is fragile.
- **Repro:** `test_project_file_content_disposition_injection` (passing; framework mitigates).
- **Recommended fix:** Use RFC 5987 `filename*=UTF-8''...` encoding or sanitize the name in the header; reject quotes/newlines in `validate_name`.

### V4-012 — Dev reset token in response (Low)
- **File:** `backend/app/api/auth.py:252-258` (`/request-password-reset`) and `:700-735`
- **Issue:** The legacy `/auth/request-password-reset` returns `dev_token` when `ALLOW_DEV_DEFAULTS` is true. If that flag is accidentally enabled in production, reset tokens leak in responses.
- **Repro:** manual.
- **Recommended fix:** Gate dev_token behind an explicit `DEV_EXPOSE_TOKENS` flag, never `ALLOW_DEV_DEFAULTS`.

### V4-013 — Heartbeat distinct worker_id cardinality (Low)
- **File:** `backend/app/services/system_load.py:224-236`
- **Issue:** `workers_alive_count` counts distinct `worker_id` strings with no validation; a compromised worker process could inflate the count.
- **Repro:** manual.
- **Recommended fix:** Validate worker_id format and dedupe.

### V4-014 — Broad content-type token matching (Low)
- **File:** `backend/app/services/project_files.py:168-185`
- **Issue:** `is_text_like` treats any content-type containing substrings like `json`/`text` as text-like, widening the upload surface.
- **Repro:** manual.
- **Recommended fix:** Match exact MIME types only.

## Items reviewed and found sound

- OAuth state uses `hmac.compare_digest` (timing-safe); state cookie is HttpOnly/SameSite=Lax/Secure-in-prod.
- Password-reset tokens are `secrets.token_urlsafe(32)`, SHA-256 hashed at rest, single-use, expiring, with session/refresh revocation on confirm.
- Reset request endpoints return identical responses (no enumeration); rate-limited per IP.
- Mailer uses `EmailMessage`, which rejects CRLF header injection; credentials are not logged; token appears only in the email body.
- Project files enforce tenant isolation on list/get/download/delete/update via `get_project` + `_project_file_row` org check.
- Feedback submission resolves execution via tenant-scoped `get_execution`; rating bounds enforced by pydantic.
- Context builder wraps retrieved memory in `<untrusted_document>` and strips control chars.

## Probe / regression counts

- `backend/tests/test_security_v4.py`: **16 passed, 6 xfailed**.
- Full suite: **912 passed, 7 skipped, 34 xfailed, 0 failed**.