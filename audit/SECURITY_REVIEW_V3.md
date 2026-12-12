# Security Review V3 — Phase 2 Adaptive Surface (Beam)

**Scope:** new Phase 2 surface only: `semantic_classifier` / `analysis_model`, `adaptive_controller`, `budget_guard`, onboarding sync, `benchmark_arms` CLI, `estimation`.  
**Method:** static audit + automated probes in `backend/tests/test_security_v3.py`.  
**Result:** probe suite `19 passed, 3 xfailed (strict)`; full regression `779 passed, 7 skipped, 6 xfailed`.  
**Policy:** no production code modified by this audit; defects recorded as xfail-strict with IDs below.

## Severity ranking

| ID | Severity | Area | Status |
|---|---|---|---|
| SEC3-001 | High | Semantic classifier cache (cross-tenant) | Open |
| SEC3-002 | High | Onboarding sync (secret leakage in errors) | Open |
| SEC3-003 | Medium | Estimation (non-finite cost from crafted tokens) | Open |
| SEC3-004 | Medium | Analysis model (unknown output price / cost under-report) | Open |
| SEC3-005 | Medium | Analysis model (no pre-call budget check when prices missing) | Open |
| SEC3-006 | Medium | Budget guard (user ledger not org-scoped) | Open |
| SEC3-007 | Low | Semantic classifier (complexity "changed" flag without value change) | Open |
| SEC3-008 | Low | Budget guard (`_money` accepts NaN as 0) | Open |

Verified (no defect): prompt-injection caps in `merge_semantic_override`; adaptive caps and completed-task immutability; budget atomicity/isolation/idempotency under 20 threads × 2 orgs; onboarding SSRF guard + secret redaction in `ProviderRead`; CLI missing-key exit 2 and no key leakage.

---

## Findings

### SEC3-001 (High) — Cross-tenant semantic-cache sharing
- **File:** `backend/app/api/executions.py:656` (`context = dict(analysis)`) and `backend/app/services/semantic_classifier.py:118` (`_cache_key`).
- **Repro:** two organizations submit the same prompt; `classify()` is called with a context that contains no tenant identifier, so `_cache_key` is identical and the second request receives the first org's cached `Classification` (including `cost_usd`/profile).
- **Probe:** `test_executions_classify_context_includes_tenant` (xfail strict).
- **Status:** Open.
- **Recommended fix:** add `org_id`/`user_id`/`execution_id` to the context passed to `classify()` in `executions.py`; optionally make `_cache_key` require a tenant field or namespace the in-process cache by tenant. Do not cache across tenants even when profiles look identical.

### SEC3-002 (High) — Onboarding sync leaks raw exception text
- **File:** `backend/app/api/onboarding.py:457` (`errors.append(f"provider {pid}: {type(exc).__name__}: {exc}")`), returned in the sync response.
- **Repro:** a discovery backend raises an exception whose message contains a secret or internal URL; the full message is returned to the admin caller in `errors[]`.
- **Probe:** `test_onboarding_sync_error_sanitization_strict` (xfail strict).
- **Status:** Open.
- **Recommended fix:** replace raw `{exc}` with a generic, allow-listed message (e.g. "discovery failed"); log the full exception server-side through the redacting logger; never echo provider/transport error text to clients.

### SEC3-003 (Medium) — Non-finite `expected_cost` from crafted token counts
- **File:** `backend/app/services/estimation.py:552` (`expected_cost = round(pre_retry * retry, 6)`), with `input_tokens`/`output_tokens` derived from `context_tokens_estimate`/`expected_output_tokens`.
- **Repro:** a crafted profile with `context_tokens_estimate=1e308` produces `inf` (not `None`), which can propagate into budgeting/UI as a non-finite number.
- **Probe:** `test_estimation_huge_tokens_not_inf` (xfail strict).
- **Status:** Open.
- **Recommended fix:** validate finiteness of computed cost; on overflow return `None` (unknown) or clamp to a documented max; reuse `_number`/finite checks already present for observed values.

### SEC3-004 (Medium) — Analysis model may be chosen without usable output price
- **File:** `backend/app/services/analysis_model.py:110-118` (`_cheapest_priced_model_name` filters only `input_cost_per_1m.is_not(None)`).
- **Repro:** the selected model has an input price but no output price; `estimate_analysis_cost_usd` returns `None` (pre-check skipped) and post-call cost defaults to `0.0` because `_price` is incomplete, under-reporting spend.
- **Status:** Open.
- **Recommended fix:** require both `input_cost_per_1m` and `output_cost_per_1m` non-null in `_cheapest_priced_model_name`; otherwise treat as no usable model.

### SEC3-005 (Medium) — No pre-call budget enforcement when prices are missing
- **File:** `backend/app/services/analysis_model.py:170-190` (`AnalysisClassifier.__call__` skips `estimate_analysis_cost_usd` when prices are `None`).
- **Repro:** with unknown pricing, a very large prompt is still sent to the model; reported cost defaults to `0.0` if the transport omits usage.
- **Status:** Open.
- **Recommended fix:** when pricing is unknown, do not invoke the model (return `{}`) under a hard budget, matching `require_estimated_cost` semantics; otherwise cap input size and require explicit usage reporting.

### SEC3-006 (Medium) — User-level budget ledger is not org-scoped
- **File:** `backend/app/services/budget_guard.py:140-148` (`_scope_pairs` builds `("user", str(user_id))` without an org qualifier).
- **Repro:** the same numeric `user_id` in two organizations shares one user ledger, so spend in org A counts against org B's user budget.
- **Status:** Open.
- **Recommended fix:** key user ledgers by `(org_id, user_id)` (e.g. scope_id `f"{org_id}:{user_id}"`) or add an org dimension to `budget_ledgers`; keep org ledger strictly isolated (already verified).

### SEC3-007 (Low) — Complexity "changed" flag without value change
- **File:** `backend/app/services/semantic_classifier.py:150-154` (`merge_semantic_override`).
- **Repro:** base complexity 5 with a suggested complexity >5 sets `changed=True` but leaves complexity at 5, flipping `classification_source` to `hybrid` without a routing change.
- **Status:** Open.
- **Recommended fix:** only set `changed=True` when `data["complexity"]` actually increases.

### SEC3-008 (Low) — `_money` converts NaN to 0
- **File:** `backend/app/services/budget_guard.py:186-195` (`_money` returns `0.0` for non-finite input).
- **Repro:** a NaN amount becomes `0.0`, bypassing the `amount < 0` check and creating a zero-cost reservation.
- **Status:** Open.
- **Recommended fix:** raise `ValueError` (or return `None`) for non-finite amounts in `reserve`/`set_budget`, consistent with `_to_float`.

## Verified (no defect found)

- **Prompt injection caps:** `merge_semantic_override` allows capabilities only as a superset, complexity +1 max, retains primary domain, flags only False→True. Probe `test_classify_injection_cannot_change_routing_critical_fields_beyond_caps` passes.
- **Adaptive caps:** `max_replans`, `max_added_tasks`, completed-task immutability (`apply_revision` raises on terminal mutation), cycle rejection. Probes pass; concurrent reassessment did not lose revisions under test.
- **Budget atomicity/isolation:** 20 threads across two orgs, 4 reservations per org, no overspend, org isolation, reconcile idempotency. Probes pass.
- **Onboarding SSRF:** `validate_base_url` rejects embedded credentials and private hosts when `ALLOW_PRIVATE_PROVIDERS=False` (default); `ProviderRead` redacts `extra`.
- **CLI:** `--real` without key exits 2; mock run never prints a fake key.
- **Cache tenant hashing:** `_cache_key` includes the full context; distinct tenants with distinct context hash differently. Caller must supply tenant (see SEC3-001).

## Recommended next actions
1. Fix SEC3-001 and SEC3-002 before any multi-tenant or production deployment.
2. Fix SEC3-003/004/005 to keep cost accounting honest.
3. Re-run `backend/tests/test_security_v3.py` after fixes; the 3 strict xfail probes should become XPASS-failures and be removed once green.
4. Keep `audit/SECURITY_REVIEW_V3.md` updated with fixed IDs.
PY
echo done