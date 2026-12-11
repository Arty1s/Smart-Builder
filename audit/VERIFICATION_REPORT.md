# Wave-1 Verification Report

Independent verification (Team6). No production code modified. Tests/probes in `backend/tests/test_arch_verification.py`.

## Commands run

- `cd backend && python -m pytest -q` (full suite) -> `389 passed, 7 skipped, 4 xfailed, 399 warnings` in 172.42s.
- `cd backend/alembic && DATABASE_URL=sqlite:///.../scratch.db alembic -c alembic.ini upgrade 0005_project_gallery` -> exit 0.
- `... alembic ... upgrade head` -> exit 0.
- `... alembic ... downgrade 0005_project_gallery` -> exit 0.
- `cd backend && python tests/test_arch_verification.py` via pytest -> `24 passed, 4 xfailed`.
- Ad-hoc probes for body limit (chunked), context injection case variants, storage traversal.

## Probe results

| Probe | Result | Evidence |
|---|---|---|
| Tenancy: org B reads org A memory docs/chunks/search/context-preview | PASS | `test_tenancy_memory_cross_org_404` (all 404) |
| Tenancy: org B downloads A artifact /download and /url | PASS | `test_tenancy_artifact_download_url_cross_org` (404) |
| Tenancy: API key A with org B cookie present (key wins) | PASS | `test_tenancy_api_key_wins_over_cookie` (200, A org) |
| Tenancy: cross-org execution via v1 ids | PASS | `test_tenancy_cross_org_execution_via_v1` (404 both directions) |
| Tenancy: artifact with no execution_id (thumbnail-style) | **FAIL** (open defect) | `test_tenancy_artifact_no_execution_cross_org` xfail; direct GET returns 200 |
| Context injection exact breakout | PASS | `test_context_injection_escapes_breakout`; output `<\/untrusted_document>...` |
| Body limit oversized JSON 2MB+ | PASS | `test_body_limit_oversized_json_413` (413) |
| Body limit chunked without Content-Length | **FAIL** (open defect) | `test_body_limit_chunked_without_content_length_413` xfail; returns 422 |
| Body limit multipart >12MB rejected | PASS | `test_body_limit_multipart_over_12mb_413` (413) |
| API keys secret not in GET | PASS | `test_apikeys_secret_not_returned_and_hash_absent` |
| API keys hash never serialized | PASS | same |
| API keys revoked -> 401 immediately | PASS | `test_apikeys_revoked_key_401` |
| API keys rotate invalidates old | PASS | `test_apikeys_rotate_invalidates_old` |
| API keys cannot access /admin/* | PASS | `test_apikeys_cannot_access_admin` (401) |
| API keys scope read cannot execute | PASS | `test_apikeys_scope_read_cannot_execute` (403) |
| Billing webhook invalid signature | PASS | `test_billing_webhook_invalid_signature_400` (400) |
| Billing webhook tampered payload | PASS | `test_billing_webhook_tampered_payload_400` (400) |
| Billing webhook replay idempotent | PASS | `test_billing_webhook_replay_idempotent` (duplicate=true) |
| Billing disabled no live state change | PASS | `test_billing_disabled_no_live_state_change` (test_mode=true) |
| Billing downgrade cannot keep ultra modes | PASS | `test_billing_downgrade_cannot_keep_ultra_modes` |
| Billing webhook invoice.paid | **FAIL** (open defect) | `test_billing_webhook_invoice_paid_created_at` xfail; NOT NULL created_at |
| Storage traversal keys | PASS | `test_storage_traversal_rejected` |
| Storage integrity mismatch | PASS | `test_storage_integrity_mismatch` |
| Storage tenant prefix enforcement | **FAIL** (open defect) | `test_storage_tenant_prefix_enforced` xfail; `validate_key("random/...")` accepted |
| Traces secret attrs redacted | PASS | `test_traces_secret_attrs_redacted` |
| Traces no prompt bodies stored | PASS | `test_traces_no_prompt_bodies_in_v1_execution` |
| Traces ring bounded | PASS | `test_traces_ring_bounded` (<=2000) |
| Orchestration handoff truncation marker | PASS | `test_orchestration_handoff_truncation_marker` |
| Orchestration partial artifacts on failure | PASS | `test_orchestration_partial_artifacts_on_failure` |
| Migrations 0005->head upgrade | PASS | alembic upgrade exit 0 |
| Migrations head->0005 downgrade | PASS | alembic downgrade exit 0 |

## Open defects (ranked)

### P1 — Cross-tenant artifact read when `execution_id is None`
- File: `backend/app/api/_tenant.py`, `get_artifact` (line 164). When `art.execution_id is None`, no org check is performed, so any authenticated user can GET/download artifacts without an execution (e.g. thumbnails).
- Repro: create `Artifact(execution_id=None, extra={"content":"secret"})`; login as user in another org; `GET /artifacts/{id}` returns 200 with content.
- Test: `test_tenancy_artifact_no_execution_cross_org` (xfail strict).

### P2 — Chunked request without Content-Length is not capped at 413
- File: `backend/app/core/body_limit.py`, line 131. Middleware truncates the stream but the downstream handler has already started its 422 response, so the final `if exceeded and not response_started` branch never sends 413.
- Repro: send 2MB+ body with `Transfer-Encoding: chunked` (no Content-Length) to `/projects`; returns 422 instead of 413.
- Test: `test_body_limit_chunked_without_content_length_413` (xfail strict).

### P2 — Webhook `invoice.paid` inserts `Invoice` without required `created_at`
- File: `backend/app/api/webhooks.py`, line 154. `Invoice(organization_id=org_id)` omits `created_at`, which is NOT NULL in the model/migration; flush raises `NOT NULL constraint failed: invoices.created_at`, rolling back the whole webhook transaction.
- Repro: POST `/webhooks/billing` with valid signature and `{"type":"invoice.paid","organization_id":<id>}`; endpoint 500s instead of 200.
- Test: `test_billing_webhook_invoice_paid_created_at` (xfail strict).

### P3 — Storage `validate_key` does not enforce tenant prefix `org-{id}/`
- File: `backend/app/services/storage.py`, line 25. Only traversal/absolute checks exist; arbitrary keys like `random/key/without/org/prefix` are accepted.
- Repro: `storage_svc.validate_key("random/key/without/org/prefix")` returns without error.
- Test: `test_storage_tenant_prefix_enforced` (xfail strict).

## Verdict

Wave-1 claims mostly hold for the tested surfaces: tenancy isolation works for memory and v1 execution access, context injection escaping works, body limit works for declared-size and multipart, API key security properties hold, billing webhooks are signature-protected and idempotent, storage integrity checks work, tracing redacts secrets and is bounded, and migrations upgrade/downgrade cleanly. However, four real defects remain (one P1 cross-tenant leak on execution-less artifacts, two P2 functional failures, one P3 missing tenant-prefix enforcement), so the wave-1 "complete" claim is not fully accurate until those are fixed. All four are documented above with exact file:line and failing tests.