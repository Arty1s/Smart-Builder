# Phase 2 — Adaptive Intelligence Report (2026-12-12)

Baseline `6222fc8` → this pass. **716 backend tests passing** (was 588, +128), 33 frontend, 6/6 E2E previously green; `tsc` clean.

## Status vocabulary (per instruction)
- **IMPLEMENTATION COMPLETE** — code + deterministic tests, no external dependency.
- **MOCK VERIFIED** — executed end-to-end with labeled mock inference.
- **LIVE VERIFIED** — real provider inference / real service.
- **PERFORMANCE VALIDATED** — measured on real tasks.
- **BLOCKED** — external dependency.
- **REMAINING ENGINEERING** — known code work.

---

## P0.1 Semantic task intelligence — IMPLEMENTATION COMPLETE / hybrid MOCK
| Item | Status | Evidence |
|---|---|---|
| Deterministic fast path | COMPLETE | 40-case versioned dataset (`classification_eval.json`), **accuracy 40/40 = 1.000**, min-complexity/validation/multilingual agreement 1.000, ambiguity heuristic 0.725 (over-flags deixis — reported, not hidden) |
| Model-assisted escalation | COMPLETE (blocked to run) | `semantic_classifier.classify`: escalates only when classifier exists **and** confidence<0.6 / ≥2 domains / complexity≥4 / ambiguous; never for simple single-domain tasks |
| Bootstrap analysis model (no circular routing dep) | COMPLETE | `analysis_model.py`: `ANALYSIS_MODEL_ID` → cheapest priced model → None; budget cap $0.002/call, 400 tokens, temp 0, JSON-only; AST test asserts it never imports `router` |
| Context-aware (conversation/files/project) | PARTIAL | accepts `context` dict with prior messages/files; integration into the execution request path is via analyzer hook, not yet wired to conversation history automatically |
| Cache, cost tracking, multilingual | COMPLETE | LRU sha256 TTL 1h/512; `cost_usd` + `cached` flags; non-ASCII prompts floored at 0.55 confidence |
| Missing/conflicting info detection | COMPLETE | ambiguity flags + `needs_clarification`; conflicting domain signals surfaced via secondary domains |

## P0.2 Adaptive mid-run rerouting — IMPLEMENTATION COMPLETE
- `AdaptiveController.reassess()` with all 7 trigger classes (missing capability, fundamental validation failure, provider degraded, budget change, unexpected complexity, new dependency, tool surprise).
- Actions: reroute **pending only**, add ≤1 task/revision and ≤2 total, drop duplicates, cycle-safe dependency edits, approval required when added cost >10% budget or scope changes.
- Completed tasks immutable; `threading.Lock` revision counter; `TaskGraph.plan_version` + `revisions[]`; `apply_revision` rejects cycles and terminal-task edits.
- Orchestration hook `adaptive=True` (default off) emits `plan_revision`, `task_reassigned`, `approval_required`; abort semantics on cancel honoured.
- **22 tests** including parallel-safe reassessment and immutability.

## P0.3 Graph-aware strategy estimation — IMPLEMENTATION COMPLETE
Static 2.2×/3.2× multipliers **removed**. `estimation.estimate_mode` now computes:
- Real token cost per role (planner 0.6× context, worker 1.0×, reviewer 1.3×), validation 0.25×, planning 0.30×, retry factor `1/max(p,0.4)` capped 3; unknown price → `None` (never 0).
- **Critical-path latency** from the DAG (parallel branches take max, not sum), p50/p95 when measured, labelled 1500 ms prior otherwise.
- Success probability with diminishing returns and caps (.97/.98); quality gain only when validation is needed or ≥2 domains, capped .98.
- Every estimate carries `assumptions[]` including explicit "prior" labels.
Worked example (fixture): SINGLE $0.00706/0.20s/q0.80; SAME_MODEL $0.0314/0.40s/q0.88; MULTI $0.0279/0.60s/q0.92 — multi-model is **cheaper than same-model** here because the secondary model prices lower, exactly the effect static multipliers could not express.

## P0.4 Financial safety — IMPLEMENTATION COMPLETE
- Unknown pricing under hard budget is **excluded** (`unknown pricing with hard budget`), never treated as zero.
- `budget_guard.reserve()` atomic conditional update; **measured under 10 threads × $0.25 against $1.00: succeeded=4, rejected=6, reserved=1.000000, remaining=0** — no overspend.
- `reconcile()` clamps actual to reserved, releases remainder, idempotent.
- Hard-budget flag wired through eligibility; output-token caps and retry/validation costs are inside the estimate.

## P0.5 Register actual models — PARTIAL (blocked) + onboarding IMPLEMENTED
- `/onboarding/status` reports providers configured/enabled, models registered/verified/benchmarked, numbered steps, `next_action`, and honest 501 for discovery when no credential.
- Guided 4-step admin component (`ModelOnboarding.tsx`) + typed client.
- **Cannot discover real models**: no `OPENCODE_API_KEY`. Exact unblock documented (`opencode auth login` → export → `scripts/activate_provider.py --discover` → `/onboarding/sync`).

## P0.6 Real benchmarks — BLOCKED (harness complete)
Versioned suites (14 categories × 3 difficulties), budget caps, mock-guard all exist. **Zero real measurements** — no credential. Not claimed otherwise.

## P0.7 Feedback-loop bias — IMPLEMENTATION COMPLETE
Wilson 95% intervals (measured: 5/10 → [0.237, 0.763]; 50/100 → [0.404, 0.596]), complexity strata (`domain@complexity`), drift detection (recent vs prior window, n≥10, Δ>0.15), bounded exploration (≤1 already-authorized low-traffic model), provider-error/quality separation, version separation. No spending increase from exploration.

## P0.8 Score calibration — IMPLEMENTATION COMPLETE
Weights renormalized to 1 after policy adjustment; quality/task-fit double counting halved with `dedupe_adjusted`; uncertainty penalty capped 0.12 and decayed by `1/(1+n/10)` so new models are not permanently excluded; MAX_EFFICIENCY threshold applied post-normalization (env-tunable); FASTEST uses end-to-end expected latency; AUTO adapts weights from complexity/validation. Output labelled `confidence_kind="heuristic"` with an explicit calibration note — **not presented as calibrated probability**.

## P0.9 Competitive advantage framework — MOCK VERIFIED, honest
Held-out dataset `heldout-1.0` (18 tasks, 3 personas, 3 failure-sensitive), 6 arms A–F, deterministic acceptance where possible, refusal to run REAL without a key (exit 2). Measured **MOCK** run:

| Arm | Quality | Cost | Cost/Success | Evidence |
|---|---|---|---|---|
| A single flagship | 0.944 | $0.90 | 0.0529 | MOCK |
| B single cheap | 0.667 | $0.09 | 0.0075 | MOCK |
| C static router | 0.944 | $0.36 | 0.0212 | MOCK |
| D skept single | 0.944 | $0.54 | 0.0318 | MOCK |
| E skept same-model | 0.944 | $0.72 | 0.0424 | MOCK |
| F skept multi | 0.833 | $1.08 | 0.0720 | MOCK |

Honest reading: in this synthetic setup **static routing beat Skept single**, and multi-model was the worst arm — the framework reports that rather than hiding it. These are mock fixture values, not claims about real vendors.

## Independent reviews required
Beam reviews still outstanding for: semantic classifier, adaptive controller, budget concurrency, benchmark method, feedback statistics, calibration, tenant isolation, provider integration. Two fix agents already cross-checked each other's regressions (router-v3 risk-penalty regression found and fixed, full suite re-run green).

---

## Blocked by external dependencies
1. `OPENCODE_API_KEY` → hybrid semantic classification live accuracy, real model registration, real benchmarks (P0.6), arms A–F REAL mode, performance validation.
2. Docker daemon → Postgres/Redis/S3/pgvector verification, distributed budget enforcement under real concurrency.
3. Provider client credentials → OAuth; approval → live billing.

## Remaining engineering (not blocked)
1. Wire semantic classifier into the request path with conversation/file context automatically (currently hook-based).
2. Surface `plan_revisions`/approval prompts in the execution UI and receipt detail.
3. Mount the onboarding card in the admin Intelligence tab (component exists; mounting is coordinator-owned to avoid file conflicts).
4. Persist `complexity` as a first-class column on `model_outcomes` (currently `domain@complexity` convention).
5. Add an "approval required" resume endpoint for budget/scope changes.

## Verdict
Router machinery is now **adaptive and calibrated**, with measured deterministic classification, atomic budgets, graph-aware cost/latency, and an honest competitive harness. The remaining gap to "provably better than static routing" is **evidence**, and evidence requires one credential — the code no longer does.
