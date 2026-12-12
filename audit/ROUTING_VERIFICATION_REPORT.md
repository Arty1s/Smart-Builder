# Routing Verification Report (Beam) — 2026-12-12

Independent verification of `PHASE2_ADAPTIVE_REPORT.md` claims. Audit-only: no production code changed.
New probe suite: `backend/tests/test_router_verification.py` (29 tests: 28 passed + 1 xfailed(strict)).
Full backend regression: **761 passed, 7 skipped, 3 xfailed**, 772 warnings (241.7s).

## 1. Ranking math

| Claim | Result | Measured |
|---|---|---|
| Policy ordering on 3-model fixture | PASS | BALANCED/AUTO/MANUAL `[2,1,3]`; MAX_QUALITY `[1,2,3]`; MAX_EFFICIENCY `[2,1,3]`; FASTEST `[2,3,1]` |
| Weights renormalize to ~1 after policy adjustment | PASS | `sum(normalized_weights)==1.0` for all 6 policies × all candidates |
| `dedupe_adjusted` fires when `task_fit==quality` | PASS | `dedupe_adjusted is True` when benchmark only contains `code` |
| Uncertainty decay `1/(1+n/10)` at n=0/10/90 | PASS | `-0.12`, `-0.06`, `-0.012` (capped magnitude × decay) |
| Tie-break by `model_id` under shuffled input | PASS | `[1,2]` for both input orders |
| Determinism across 5 repeated calls | PASS | deep-equal serialized decision dicts |

Evidence: `backend/app/services/ranking.py:458` (`_policy_adjustments`), `ranking.py:576` (`_dedupe_weights`), `ranking.py:160` (`calibrated_uncertainty_penalty`), `ranking.py:640` (`sort(key=(-score, model_id))`).

## 2. Feedback stats

| Claim | Result | Measured |
|---|---|---|
| Wilson 5/10 → [0.237, 0.763] | PASS | `[0.236593, 0.763407]` |
| 30-day half-life decay | PASS | 1 success now + 1 failure 30d ago → `decayed_success = 0.6667` |
| Provider-error separation | PASS | `quality_n=1`, `provider_error_n=1`, `success_rate=1.0`, `availability=0.5` |
| Complexity strata parse `"coding@complex"` | PASS | `parse_domain("coding@complex")==("coding","complex")` |
| Drift triggers only n≥10 and delta>0.15 | PARTIAL (D2) | triggers at 10/20 windows; does not trigger at 9; exact 0.15 boundary triggers due to float (see D2) |
| `cost_per_success` None at 0 successes | PASS | `None` |

Evidence: `backend/app/services/feedback.py:118` (`wilson_interval`), `feedback.py:230` (`model_stats` decay loop), `feedback.py:210` (provider_error filtering), `feedback.py:95` (`parse_domain`), `feedback.py:286` (`drift_flag`).

## 3. Strategy estimation

| Claim | Result | Measured |
|---|---|---|
| Critical path = max, not sum (parallel DAG) | PASS | 2 parallel 10s tasks → `10.0s` |
| Unknown pricing propagates `None` | PASS | `expected_cost is None` |
| Multi cheaper than same-model (secondary cheap) | PASS | MULTI `0.027882` < SAME_MODEL `0.031412` |
| SINGLE chosen when delta ≤ 0.02 | UNVERIFIED | Branch present (`strategy.py`) but no natural fixture triggered it in 7,000+ random probes (see D3) |
| Budget-tight forces SINGLE | PASS | budget=0.014 → `SINGLE`, rationale contains "budget" |

Evidence: `backend/app/services/estimation.py:232` (`_critical_path_s`), `estimation.py:150` (`_prices`/None propagation), `backend/app/services/strategy.py:230` (budget-tight rule).

## 4. Determinism

| Claim | Result | Measured |
|---|---|---|
| Same inputs → identical decision dict (5 calls) | PASS | deep-equal including floats |
| Tie-break by `model_id` stable under shuffled input | PASS | identical output order |

## 5. Classification

| Claim | Result | Measured |
|---|---|---|
| Deterministic accuracy 40/40 = 1.000 | PASS | recomputed manually: `40/40 = 1.0` |
| Min-complexity / validation / multilingual agreement 1.000 | PASS | all `1.0` |
| Ambiguity heuristic 0.725 (over-flags deixis) | PASS | `6 TP, 11 FP, 23 TN, 0 FN` → agreement `0.725` |
| Escalate only on triggers; never simple single-domain | PASS | complexity 4 single-domain → escalate `True`; complexity 2 single-domain ambiguous → escalate `False` |

Evidence: `backend/scripts/classification_eval.json` (40 cases); `backend/app/services/semantic_classifier.py:120` (`should_escalate`), `semantic_classifier.py:95` (`confidence_for`).

## 6. Budget

| Claim | Result | Measured |
|---|---|---|
| Reserve/reconcile invariants (sequential) | PASS | 4×0.25 reserve → reserved `1.0`; 5th raises; reconcile releases `0.15`; idempotent 2nd call |
| Hard-budget excludes unknown pricing (real `filter_eligible`) | PASS | unknown model rejected with `"unknown pricing with hard budget"` |

Evidence: `backend/app/services/budget_guard.py:260` (`reserve`), `budget_guard.py:330` (`reconcile`), `backend/app/services/eligibility.py:130` (`filter_eligible` hard_budget branch).

## 7. Regression

| Run | Passed | Skipped | Xfailed | Warnings |
|---|---|---|---|---|
| Baseline (report) | 716 | 7 | 2 | — |
| Final (with new probes) | 761 | 7 | 3 | 772 |

No failures. All pre-existing tests green.

## Severity-ranked defects

- **D1 (Medium) — `rank()` has no distinct MANUAL policy.** `_POLICY_ALIASES` (`ranking.py:79-90`) omits `"manual"`; `rank(policy="MANUAL")` silently aliases to BALANCED (`ranking.py:459`). The Phase 2 report enumerates MANUAL among ranking policies, but no distinct scoring exists. Evidence: identical `[2,1,3]` order for BALANCED and MANUAL on the 3-model fixture.
- **D2 (Low) — `drift_flag` float boundary.** `feedback.py:286` uses `abs(recent_rate - prior_rate) > float(delta)`. With rates `17/20` and `14/20`, the difference is `0.15000000000000002`, so a nominally 0.15 delta triggers. Marked `xfail(strict)` in `test_router_verification.py`.
- **D3 (Low) — `SINGLE_ADVANTAGE_EPSILON` branch appears unreachable.** `strategy.py` (utility-margin rule) never triggered across 7,000+ randomized fixtures; elimination rules make fan-out utility advantage exceed 0.02 whenever fan-out stays eligible. Dead-code risk; not a correctness failure.

## Blunt verdict

Phase 2's **deterministic** claims are earned: ranking math, Wilson intervals, half-life decay, provider-error separation, complexity strata, critical-path DAG math, unknown-pricing propagation, multi-vs-same cost advantage, budget atomicity, and classification accuracy all reproduce under independent probes. No fabricated numbers were found. Two low/medium defects are documented (MANUAL aliasing, float boundary) plus one likely dead-code branch. The remaining gap to "provably better than static routing" is **evidence**: all competitive arms (A–F) are mock-only and real-model registration/benchmarks remain blocked on `OPENCODE_API_KEY`. Claims are substantially earned but not fully proven.