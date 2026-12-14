# XFAIL Accounting — every expected failure in the backend suite

**Role:** independent auditor (test-only conversions; no production code changed).
**Scope:** every `@pytest.mark.xfail` marker under `backend/tests/`, classified as

- **(a) GENUINE DEFECT** — production behaviour is wrong; marker left intact for the coordinator.
- **(b) LEGITIMATE CONTEXTUAL DIFFERENCE** — the compared APIs/calls legitimately receive
  different inputs or have different contracts (context named precisely); converted to a
  passing invariant test pinning the exact documented behaviour of both contexts.
- **(c) STALE PREMISE** — the reason's claim about current behaviour is false (behaviour
  already fixed/changed); marker removed and assertions corrected to current correct behaviour.

## 1. Enumeration and reconciliation (33 = 33)

`grep mark.xfail backend/tests` at audit start (before conversions): **33 markers**.

| File | Markers before | Passed before* | Markers after | Passed after |
|---|---|---|---|---|
| `test_routing_consistency_probe.py` | 13 | 24 | 6 | 31 |
| `test_final_reverification.py` | 9 | 45 | 3 | 51 |
| `test_routing_reverification.py` | 0 | 28 | 0 | 28 |
| `test_workspace_verification.py` | 9 | 31 | 5 | 35 |
| `test_arch_verification.py` (not in editable scope) | 2 | 26 | 2 | 26 |
| **Total (5 probe files)** | **33** | **154** | **16** | **171** |

\* Before-counts measured by running the 5 files together at audit start:
`154 passed, 33 xfailed`. After-counts measured per file after conversions
(touched 4 files together: `145 passed, 14 xfailed`; arch re-run separately:
`26 passed, 2 xfailed`, untouched). 17 tests moved xfail → passed; no test was
deleted. The full-suite figure reported to this audit (1109 passed / 33 xfailed)
matches the marker total exactly — i.e. **every xfail in the suite lives in these
5 files** (`test_security_v3.py`/`test_security_v4.py` contain 0 markers today;
their 3 + 6 xfails from `SECURITY_REVIEW_V3/V4` have since been fixed/unmarked).

**Delta vs the previously reported 24.** The "24" was never a suite total:
`audit/FINAL_REVERIFICATION.md:15,25` reported `test_final_reverification` **alone**
at 30 passed / 24 xfailed at that suite's creation. Decomposition of 24 → 33:

```
24  test_final_reverification xfails at creation (FINAL_REVERIFICATION.md)
−15 fixed since (unmarked as regressions; file now has 9 markers)
+13 test_routing_consistency_probe markers (15 at FINAL_REVERIFICATION time, −2 since)
+ 9 test_workspace_verification markers (18 standalone at WORKSPACE_VERIFICATION.md:342, −9 since)
+ 2 test_arch_verification markers (4 at VERIFICATION_REPORT.md:11, −2 since)
+ 0 test_routing_reverification (0 by design: still-open defects are pinned as
    passing characterisations there, test_routing_reverification.py:8-12)
= 33
```

Cross-check: FINAL_REVERIFICATION's combined routing run (final 24 + consistency 15
= 39) → today 9 + 13 = 22 (−17 fixed/unmarked in the routing probes).

## 2. Summary by class

| Class | Markers | Consistency (13) | Final (9) | Workspace (9) | Arch (2) | Action taken |
|---|---|---|---|---|---|---|
| (a) Genuine defect | **16** | 6 | 3 | 5 | 2 | Left `xfail(strict=True)` intact |
| (b) Legitimate contextual difference | **8** | 2 | 6 | 0 | 0 | Converted to passing invariant tests |
| (c) Stale premise | **9** | 5 | 0 | 4 | 0 | Unmarked; assertions corrected to current behaviour |
| **Total** | **33** | 13 | 9 | 9 | 2 | 17 converted, 16 remain xfail |

Distinct genuine defects behind the 16 (a) markers: 6 routing (RU-08/MANUAL-rank,
RU-09-MANUAL-residual, RU-11, RU-18-endpoint, RU-19-residual, RU-23), 3 workspace
(WV-B3, WV-B0/R1 `t1`-selection residual, WV-E1-files residual), 2 arch.

## 3. Genuine defects (a) — prominent list for the coordinator

Markers left intact, in `test_routing_consistency_probe.py` (6), `test_final_reverification.py` (3),
`test_workspace_verification.py` (5), `test_arch_verification.py` (2):

1. **RU-08 MANUAL inexpressible in `rank()`** (consistency `test_ru08_manual_semantics_agree_on_user_pick`,
   final `test_manual_rank_cannot_honour_pick`): `rank()` has no `manual_model_id` parameter and
   MANUAL aliases to BALANCED (`ranking.py:92-95,513-528`); the router honours the pick via
   `decide_manual` (`canonical_routing.py:1160`). The alias comment documents a workaround, not a
   contract: the rankings endpoint already needed an ND-8 mitigation (no fake pick without
   `?model_id=`, `intelligence.py:475-476,550`). Recommended fix: add `manual_model_id` to `rank()`.
2. **RU-09 MANUAL-load residual** (consistency `test_ru09_load_handling_agrees`): the MAX_QUALITY
   conjunct is **fixed** (both pick `idleweak` under saturated load — measured); the MANUAL conjunct
   still diverges for reason 1 (`rank` top `idleweak` vs route honours saturated pick `bestbusy`).
3. **RU-11 model-health adapter loss** (consistency `test_ru11_model_unhealthy_rejected_by_both`,
   final `test_ru11_model_health_candidate_side`): canonical evidence supports `healthy`
   (`canonical_routing.py:462-464,625-626`) and the profile adapter populates it
   (`canonical_routing.py:394`), but router `_normalize_candidate` emits no top-level `healthy`
   key — only `provider_healthy` (`router.py:548-551`; measured: raw `healthy=False` →
   normalized `healthy=None, provider_healthy=True`). A producer setting model-level
   unhealthy is silently kept by the router. (`test_routing_reverification.py:896-901` pins the
   same divergence as a passing characterisation.)
4. **RU-18 rankings-endpoint strategy resolution** (consistency `test_ru18_rankings_endpoint_resolves_strategy`):
   the endpoint forwards `?policy=` (default `BALANCED`) directly to `rank()` and as the router
   dry-run strategy, never calling `policy.resolve_strategy` (`intelligence.py:417,463,510`;
   measured token check). Org policy is shadowed by the query default.
5. **RU-19 dispatch-builder domain-benchmark residual** (consistency
   `test_ru19_routing_candidates_do_not_fabricate_evidence`): the fabrication conjuncts are
   **fixed** (`or 0.7`/`or 500` gone, genuine `0.0` preserved — `executions.py:506-540`), but
   `extra['benchmark']` domain dict still never reaches dispatch candidates (only scalar
   `bench_score`; measured `"benchmark" not in _routing_candidates source`). Carrying it as
   `benchmarks` is the remaining fix.
6. **RU-23 no-evidence score inflation** (consistency `test_ru23_no_evidence_model_not_inflated`,
   final `test_ru23_no_evidence_still_inflated`): **conversion condition tested and refuted** —
   see §5. Single no-evidence candidate scores 0.88 BALANCED (availability-only renormalised
   base 1.0 − capped 0.12 penalty) and survives MAX_EFFICIENCY via kept-best fallback
   (`canonical_routing.py:1124-1128`); two-candidate probes show measured peers do **not**
   outrank it in BALANCED. Left xfail as a genuine calibration defect.
7. **WV-B3 planner capability vocabulary** (workspace `test_b_planner_capability_vocab_accepted_by_router`):
   planner emits `validation`/`summarization` outside the analyzer's known capabilities;
   `--runxfail` shows `ValidationError: unknown capability: 'validation'` from
   `router.py:1183`. Genuine.
8. **WV-B0/R1 `t1` selection/persistence residual** (workspace
   `test_b_worker_multi_capability_assignment`, `test_b_worker_multi_dominant_model_assignment`,
   `test_f_multi_worker_reroutes_excluding_failed`): partially fixed — `--runxfail` shows
   `t2`/`t3` now assign/reroute correctly (`t2/t3 = wv-dom-model`; `t2`: primary→secondary),
   but task `t1` still records `model_id=None` and `assigned_model_id=None` in all three tests.
   Genuine residual, common cause.
9. **WV-E1 project-files reflection residual** (workspace `test_e_existing_artifact_updated_and_files_reflect`):
   partially fixed — the updated-or-lineage conjunct now passes under `--runxfail`; failure is
   at the files-list assert: `project_files` still does not reflect the new version. Genuine residual.
10. **Arch: chunked-body 413** (`test_arch_verification.py:214` — chunked body without
    `Content-Length` returns 422, not 413) and **arch: storage tenant prefix**
    (`test_arch_verification.py:408` — `validate_key` does not enforce `org-{id}/`).
    Genuine; file outside this audit's editable scope, untouched.

## 4. Full table (all 33)

Line refs are production files. "Converted" = marker removed, test now passes (17).

### test_routing_consistency_probe.py (13)

| # | Test | Class | Evidence | Action |
|---|---|---|---|---|
| 1 | `test_ru01_balanced_top1_agrees` | (c) STALE | Both pick `c`, not `a` (measured; canonical BALANCED formula). Equivalence holds — cf. final `test_ru01_agreement_now_holds_but_winner_is_c_not_a`. | Unmarked; winner corrected `a`→`c`. |
| 2 | `test_ru08_manual_semantics_agree_on_user_pick` | (a) GENUINE | `rank()` MANUAL=BALANCED alias, no manual param (`ranking.py:92-95`); router honours pick. | **Left xfail.** Fix: `manual_model_id` param on `rank()`. |
| 3 | `test_ru09_load_handling_agrees` | (a) GENUINE (residual) | MAX_QUALITY now agrees (`idleweak` both, measured); MANUAL still diverges (rank `idleweak` vs route `bestbusy`). | **Left xfail** (MANUAL conjunct). |
| 4 | `test_ru11_model_unhealthy_rejected_by_both` | (a) GENUINE | Router normaliser drops top-level `healthy` (`router.py:542-575`); canonical supports it (`canonical_routing.py:462-464`). | **Left xfail.** Fix: emit `healthy` in `_normalize_candidate`. |
| 5 | `test_ru15_over_budget_token_basis_agrees` → `..._contexts` | (b) CONTEXTUAL | Profile style hard-codes assumed 2000/800 (`canonical_routing.py:730-734`, `eligibility.py:29-30`); router style uses actual `needed_tokens` (`router.py:749-750`). Aligned 2000/800: both keep (measured). | Converted to invariant (below). |
| 6 | `test_ru26_eligibility_only_and_router_only_filters` → `test_ru26_caller_contexts_streaming_vs_tier` | (b) CONTEXTUAL | `filter_eligible` exposes `need_streaming` (`eligibility.py:56`); analyzer/`TaskAnalysis` has no streaming field (grep: 0 hits) and router ctx never sets it. Tier gating is router-style only (`canonical_routing.py:715`); `filter_eligible` has no `user_tier`. Measured: streaming keeps router-side; tier keeps eligibility-side. | Converted to invariant. |
| 7 | `test_ru18_rankings_endpoint_resolves_strategy` | (a) GENUINE | Endpoint src: no `resolve_strategy` (measured tokens); `?policy=` default `BALANCED` forwarded (`intelligence.py:417,463,510`). | **Left xfail.** |
| 8 | `test_ru27_rankings_endpoint_filters_and_passes_history` | (c) STALE | Harms fixed functionally: `rank()` canonical eligibility demotes deprecated (`ranking.py:548-583`); endpoint passes `quality_history` + `enrich_profiles` (`intelligence.py:440-464`). Literal `filter_eligible` absent but irrelevant. | Unmarked; asserts functional demotion + history wiring. |
| 9 | `test_ru18_dispatch_passes_session_org_and_history` | (c) STALE | `_route` now applies resolution (`executions.py:613-622`) and passes `db_session`/`organization_id` (`:629-647`); `observed_stats` superseded by session HistoryStore (functional proof in reverification suite). | Unmarked; asserts applied-resolution tokens. |
| 10 | `test_ru19_routing_candidates_do_not_fabricate_evidence` | (a) GENUINE (residual) | Fabrication fixed (`executions.py:506-540`; measured tokens absent); `extra['benchmark']` still not carried (measured). | **Left xfail** (benchmark conjunct). |
| 11 | `test_ru20_receipt_labels_assumed_evidence` | (c) STALE | Unknown pricing under budget now hard-rejected (single mystery raises `ValueError`; priced peer wins at $0.01); receipt carries `is_assumption` (measured). | Unmarked; asserts rejection + labelling. |
| 12 | `test_ru22_single_weight_knob` | (c) STALE | Canonical scorer reads BOTH namespaces (`canonical_routing.py:196-217,865`); measured `ROUTER_W_BENCH=0.9` and `ROUTER_W_QUALITY=0.9` each set canonical `quality=0.9`. Legacy getters stay disjoint (pinned). | Unmarked; asserts canonical consolidation + legacy getter defaults. |
| 13 | `test_ru23_no_evidence_model_not_inflated` | (a) GENUINE | See §5 probe: mystery 0.9167–1.0 outranks measured bench-0.9 peer in BALANCED. | **Left xfail.** |

### test_final_reverification.py (9)

| # | Test | Class | Evidence | Action |
|---|---|---|---|---|
| 14 | `test_profile_threshold_context_divergence` → `..._context_invariant` | (b) CONTEXTUAL | `route()` threshold = caller `PROFILE_THRESHOLDS` (`router.py:172-177`, ECONOMY=0.50); `rank()` has no profile param, fixed <0.60 demote (`ranking.py:513-528,578-580`). Aligned BALANCED profile: both `slow90` (measured). | Converted to invariant. |
| 15 | `test_all_below_threshold_rank_returns_route_raises` | (b) CONTEXTUAL | Ordering vs selection contracts: `rank()` returns eligible+demoted-ineligible list (`ranking.py:615-623`) for the rankings endpoint (`intelligence.py:536-555`); `route()` raises `ValueError` with no eligible model. Measured tops pinned per policy. | Converted to invariant (name kept). |
| 16 | `test_manual_rank_cannot_honour_pick` | (a) GENUINE | Same defect as #2 (duplicate marker in this suite). | **Left xfail.** |
| 17 | `test_ru23_no_evidence_still_inflated` | (a) GENUINE | Same defect as #13; kept-best fallback `canonical_routing.py:1124-1128`, assumptions string measured. | **Left xfail.** |
| 18 | `test_manual_known_overbudget_bypass_ambiguous` → `..._bypass_scope` | (b) CONTEXTUAL | Bypass explicitly scoped: unknown-pricing/saturation/quality-floor only (`canonical_routing.py:744-750,1152`); known cost > budget still rejected (`:761-765`, measured `ManualModelRejected: cost $0.003536 exceeds budget $0.001000`). Unknown-pricing contrast selected (measured; also pinned by passing `test_manual_router_bypasses_threshold_and_unknown_pricing`). | Converted to invariant. |
| 19 | `test_budget_token_basis_endpoint_defaults` | (b) CONTEXTUAL | Profile est (assumed 2000/800) $0.036 > $0.0355 → `filter_eligible` rejects edge (measured reason string); `rank()` token args feed scoring only, not profile eligibility (`ranking.py:548-553,568-569`). Router actual 2000/768 est $0.03536 → edge kept, peer selected on score (measured). | Converted to invariant (eligibility observables, not top-1). |
| 20 | `test_ru11_model_health_candidate_side` | (a) GENUINE | Same defect as #4 (duplicate marker). | **Left xfail.** |
| 21 | `test_ru15_token_basis` | (b) CONTEXTUAL | Same invariant as #5, final-suite copy. | Converted to invariant. |
| 22 | `test_ru26_feature_asymmetry` | (b) CONTEXTUAL | Same invariant as #6, final-suite copy (+ tier side added). | Converted to invariant. |

### test_workspace_verification.py (9)

| # | Test | Class | Evidence | Action |
|---|---|---|---|---|
| 23 | `test_a_default_worker_chat_fn_respects_lock` | (c) STALE | WV-A1 fixed: lock enforced at direct-adapter boundary (`runner.py:1085-1097`); `--runxfail`: `ModelLockViolation: locked to 'locked-m', got 'evil-model'` at `runner.py:1095`, adapter never called. | Unmarked; expects violation + empty calls + locked-model success. |
| 24 | `test_a_semantic_gate_same_manual_also_skips` | (c) STALE | WV-A3 fixed: skip keys only on `SAME_MODEL_MULTI` (`executions.py:867-871`). Old body failed at create (400: `manual_model="mock-echo"` not registered in clean DB) before the spy assert. | Unmarked; seeds registered manual model, asserts spy=0 + `semantic_skipped_lock`. |
| 25 | `test_b_engine_domain_benchmark_runner_shaped_candidates` | (c) STALE | WV-B1 fixed at conversion: domain-first bench pick (`runner.py:1731-1747`). Old fixture hardcoded the pre-fix scalar shape. Fixed-shape fixtures route correctly both categories (measured). | Unmarked; fixtures = fixed conversion output per category. |
| 26 | `test_b_planner_capability_vocab_accepted_by_router` | (a) GENUINE | `--runxfail`: `ValidationError: unknown capability: 'validation'` (`router.py:1183`). | **Left xfail.** |
| 27 | `test_b_worker_multi_capability_assignment` | (a) GENUINE (residual) | `--runxfail` line 573: `assigned["t1"] is None` (expected `wv-reason-model`); downstream tasks assign. | **Left xfail.** |
| 28 | `test_b_worker_multi_dominant_model_assignment` | (a) GENUINE (residual) | `--runxfail`: `{'t1': None, 't2': 'wv-dom-model', 't3': 'wv-dom-model'}` — t1 residual only. | **Left xfail.** |
| 29 | `test_e_existing_artifact_updated_and_files_reflect` | (a) GENUINE (residual) | `--runxfail` fails at line 843 (files list); updated-or-lineage conjunct (842) now passes. | **Left xfail** (files conjunct). |
| 30 | `test_f_multi_worker_reroutes_excluding_failed` | (a) GENUINE (residual) | `--runxfail` calls: `t1` model `None`; `t2`/`t3` primary→secondary failover works. | **Left xfail** (t1 conjunct). |
| 31 | `test_receipt_single_assigned_model_persisted` | (c) STALE | WV-R1 core fixed: persistence asserts (rows non-null, names `{"mock-echo"}`) passed under `--runxfail`. Remaining failure was payload representation: `agent:task_started` carries DB int id `1`, not the name. | Unmarked; payload asserted via id→name resolution. |

### test_arch_verification.py (2, untouched — outside editable scope)

| # | Test | Class | Evidence | Action |
|---|---|---|---|---|
| 32 | `test_body_limit_chunked_without_content_length_413` | (a) GENUINE | Chunked body returns 422, not 413 (companion Content-Length test passes). | **Left xfail** (not editable here). |
| 33 | `test_storage_tenant_prefix_enforced` | (a) GENUINE | `validate_key` accepts keys without `org-{id}/` prefix (traversal companion passes). | **Left xfail** (not editable here). |

`test_routing_reverification.py` has **0 markers before and after** (by design, its
header: still-open defects pinned as passing characterisations). Its pins corroborate
#4/#6/#13/#15-class readings (RU-11 candidate-side, RU-15 assumed-vs-actual basis,
RU-26 streaming, RU-22 legacy getters, RU-23 single-candidate 0.88, endpoint RU-18).
No edit was needed there; the file was re-run unchanged (28 passed).

## 5. RU-23 two-candidate probe (conversion condition — refuted)

Task condition for converting RU-23: justify 0.88 as intended calibration,
specifically that *measured peers outrank the no-evidence model*. Probe
(`rank()` BALANCED, mystery = no benchmark/pricing/history):

| Scenario | Mystery | Measured peer | Winner |
|---|---|---|---|
| Alone | 0.88 | — | mystery (survives MAX_EFFICIENCY too, kept-best fallback) |
| Pair, peer bench 0.9, no history arg | **0.9167** | 0.8524 | **mystery** |
| Pair, peer bench 0.9 + full history (n=30, conf 1.0) | **1.0** | 0.9389 | **mystery** |
| Pair, peer bench 0.5 (history) | 0.88 | 0.7389 | **mystery** |
| Pair MAX_EFFICIENCY, peer bench 0.9 | filtered (quality None→0 < floor 0.55; qualified non-empty) | selected | peer |

Mechanism: canonical scoring renormalises over *present* components only
(`canonical_routing.py:1027-1035`) and caps the uncertainty penalty at 0.12
(missing-ratio 5/6 → penalty −0.12 alone), so availability-only evidence
renormalises to a near-perfect base. In BALANCED the mystery model therefore
outranks genuinely measured peers — the calibration is **not** defensible as
single-candidate-only behaviour. **RU-23 stays (a) genuine in both suites.**
(The router side is penalised correctly: route() picks the measured peer.)

MANUAL-in-`rank()` was classified the same way (§3.1): documented alias, but the
endpoint already needed a workaround mitigation, so the API gap is genuine;
coordinator fix = `manual_model_id` parameter.

## 6. Conversion inventory (17 tests, no assertion weakened)

Every conversion asserts *more precise* behaviour than the xfail body (exact scores,
reason strings, eligibility verdicts, or ordering), with the production context cited
in an `XFAIL-ACCOUNTING` comment in each test:

- **(b) contexts (8):** RU-15 ×2 (assumed 2000/800 vs actual need; aligned-token
  agreement asserted), RU-26 ×2 (streaming eligibility-only / tier router-only caller
  contexts), profile-threshold (ECONOMY 0.50 vs fixed 0.60; BALANCED alignment asserted),
  all-below-threshold (ordering vs selection contracts; exact per-policy tops + route
  raises), MANUAL known-over-budget (scoped bypass; known-pricing rejection + unknown-pricing
  bypass contrast), endpoint-defaults token basis (profile $0.036 rejection reason string,
  MAX_QUALITY demotion observable, router kept-not-rejected).
- **(c) stale (9):** RU-01 winner `a`→`c`; RU-27 literal-wiring premise → functional
  demotion + history wiring; RU-18-dispatch `observed_stats` literal → applied-resolution
  tokens (session-history mechanism); RU-20 mystery selection/labelling → rejection +
  `is_assumption` labelling; RU-22 namespaces → canonical consolidation (legacy getters pinned);
  WV-A1 → lock violation raised, adapter untouched, locked model succeeds;
  WV-A3 → registered-manual-model fixture reaching the (now-correct) gate assert;
  WV-B1 → fixed-conversion-shaped fixtures, both routing directions;
  WV-R1-SINGLE → persistence (already passing) + payload id→name resolution.

Mixed tests (#3 RU-09, #10 RU-19, #29 WV-E1) keep their markers because a genuine
conjunct remains; the fixed conjuncts are documented in §3/§4 so the coordinator's
fix closes them cleanly (XPASS-strict will then fail loudly until unmarked).

## 7. Verification runs

- Before: 5 probe files together — `154 passed, 33 xfailed` (markers: 13/9/0/9/2).
- Per-xfail `--runxfail` replays used for workspace classification (all 9 failures
  inspected) and targeted probes for RU-01/09/11/15/20/22/23, profile-threshold,
  all-below, MANUAL-over-budget, endpoint/default token basis, endpoint and dispatch
  source tokens (values quoted in §3–§5).
- After (touched files only): consistency `31 passed, 6 xfailed`;
  final `51 passed, 3 xfailed`; routing_reverification `28 passed`;
  workspace `35 passed, 5 xfailed`; arch (untouched) `26 passed, 2 xfailed`.
  Combined touched run (4 files): `145 passed, 14 xfailed`. No production files modified.
