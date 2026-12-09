# AI Orchestration Audit (Agent 5)

## Scope inspected

- `backend/app/services/analyzer.py`, `planner.py`, `router.py`, `policy.py`, `history.py`, `orchestration.py`, `evaluator.py`, `validation.py`, `benchmarks.py`
- `backend/app/services/providers/*` (including `circuit.py`, `mock_provider.py`, `gateway.py`)
- `backend/app/workers/runner.py`, `backend/app/services/usage.py`, `backend/app/services/billing.py`
- `backend/app/api/executions.py`, `backend/app/schemas/execution.py`

## Automated test results

Command:

```text
cd backend
python -m pytest -q
```

Result: `228 passed, 7 skipped, 234 warnings in 62.68s`.

Relevant suites passed:

```text
tests/test_modes.py tests/test_routing.py tests/test_routing_v2.py tests/test_dag.py
tests/test_budget.py tests/test_budget_race.py tests/test_cancellation.py
tests/test_lifecycle_e2e.py tests/test_integration_e2e.py
tests/test_benchmarks_async.py tests/test_benchmarks_strategy.py tests/test_strategy_admin.py
```

No test failures were observed.

## Real local end-to-end run

### Setup

A seeded SQLite database was created with `seed_demo()` (demo org, ultra entitlement, mock provider, 3 demo models). The run used `fastapi.testclient.TestClient`, the real worker (`ExecutionWorker.run_once()`), and canned mock chat responses. Representative commands:

```text
DATABASE_URL=sqlite:///.../audit_e2e.db
python -m pytest  # baseline
python audit_script.py  # TestClient + worker run_once
```

Observed mode outcomes:

| Mode | Tasks | Status | Usage rows | Reservation | Artifact |
|---|---:|---|---:|---|---|
| SINGLE | 1 | COMPLETED | 1 | RECONCILED | 1 |
| SAME_MODEL_MULTI | 3 | COMPLETED | 3 | RECONCILED | 1 |
| MULTI_MODEL_MULTI | 3 | COMPLETED | 3 | RECONCILED | 1 |
| AUTO | 3 (planner DAG) | COMPLETED | 3 | RECONCILED | 1 |

Observed lifecycle events for every successful run:

```text
CREATED -> ANALYZING -> ANALYSIS -> PLANNING -> PLAN -> ROUTING -> ROUTE_DECISION -> QUEUED -> RUNNING -> VALIDATING -> COMPLETED
```

Agent-level events were emitted (`agent:run_started`, `agent:task_started`, `agent:task_completed`, etc.).

### Strategy run

Executions were created with `strategy=AUTOMATIC|MAX_QUALITY|MAX_EFFICIENCY|FASTEST|MANUAL`. Result:

- `AUTOMATIC`, `MAX_QUALITY`, `MAX_EFFICIENCY`, `FASTEST`: all completed, but routing rationale was identical:

```text
BALANCED routing for mode SINGLE: no eligible verified model in the registry;
MockProvider fallback selected. Deterministic, explicitly flagged as mock ...
```

- All four persisted the same candidate list:

```json
[{"model_id":"mock-echo","score":1.0,"cost_estimate":0.0,"latency_estimate":0.0,
  "rationale":"mock fallback, deterministic and flagged is_mock","bench_score":0.0,"reliability":1.0}]
```

- `MANUAL` with `manual_model=demo-mock-medium` was rejected at creation with HTTP 400:

```text
Manual model rejected: manual model 'demo-mock-medium' rejected: missing capability: code
```

- `MANUAL` with unknown model `ghost-model` was rejected with HTTP 400:

```text
Manual model rejected: 'ghost-model' is not a known registered model (3 registered).
Manual selection never falls back to another model silently.
```

### Cancel / timeout / budget / retry

Observed in the same run:

- Cancel mid-run: status `CANCELLED`, no artifact, reservation `RELEASED`.
- Provider timeout (`SlowMockProvider`, 300ms latency, 0.02s timeout): status `FAILED`, `EXECUTION_ERROR` event, no artifact, `Timeout` in error.
- Budget exhaustion (`budget=0.01`, chat cost `1.0`): status `FAILED`, no artifact, error contains `cost` and budget/limit text.
- Retry path: `attempts={"t1":1,"t2":2,"t3":1}`, `agent:task_error` emitted, final status `COMPLETED`.
- Permanent failure: status `FAILED`, `agent:task_error` and `agent:escalation` emitted, no artifact.

### Usage / cost observation

Successful `SINGLE` run:

```json
{"unit":"agent_chat","input_tokens":12,"output_tokens":9,"cost_estimate":0.001,"model_id":null}
```

The 12/9 token counts came from the canned mock response, not from a provider billing record. `cost_estimate` was the constant `0.001` supplied by the test chat function. `model_id` was `null` in the SQL usage row because the worker's `mock-echo` model id is not present in the seeded model registry.

## Findings

### AI-001 (P1) — Cost is not computed from real token counts

- Evidence: `backend/app/services/orchestration.py`, `_extract_usage()` returns `cost` from `response.cost_usd` / `usage.cost_usd`; `_account()` records that value directly; no call to `UsageTracker.estimate_cost()` or pricing lookup.
- Real run evidence: usage row showed `input_tokens=12`, `output_tokens=9`, `cost_estimate=0.001`, a constant supplied by the canned response.
- Root cause: orchestration trusts a provider-reported/caller-supplied cost instead of pricing real token counts. MockProvider itself does not emit `cost_usd` in its usage payload.
- Impact: cost reporting can be arbitrary or zero in production unless every adapter emits a correct cost.

### AI-002 (P1) — Routing strategies do not change behavior in the seeded/real candidate set

- Evidence: `backend/app/api/executions.py` `_route()` and `backend/app/services/router.py` `_hard_filter_reasons()`. All seeded demo models have only the `chat` capability, while router required capabilities include deterministic capabilities such as `analysis` (for instruction-following) and `structured_output`.
- Real run evidence: `AUTOMATIC`, `MAX_QUALITY`, `MAX_EFFICIENCY`, and `FASTEST` all produced the identical fallback rationale and identical candidate list.
- Root cause: every registered model fails hard filters, so routing always falls into the mock fallback branch in `_route()`.
- Impact: strategy selection is effectively cosmetic in this deployment; the "intelligent" router cannot select a real model.

### AI-003 (P2) — Neutral defaults are hard-coded and can be mistaken for measurements

- Evidence: `backend/app/services/router.py`:
  - `_bench_for()`: `_to_float(raw, 0.70)` with comment "no benchmark data => neutral assumption"
  - `_normalize_candidate()`: `success = _to_float(success_raw, 0.90)`
  - latency default `1000.0`
- Root cause: missing benchmark/health data is converted into plausible-looking scores.
- Impact: unrated models receive a 0.70 benchmark, 0.90 reliability, and 1000ms latency, which can affect ranking and audit output unless callers explicitly treat them as unknown.

### AI-004 (P2) — Usage rows are not linked to registered models and lack mock provenance

- Evidence: real run usage row had `model_id=null`; `backend/app/workers/runner.py` `SqlAlchemyUsageBridge.add_record()` maps `model_id` through `_pk(db, "models", "name", record.get("model_id"))`, and `mock-echo` is not a registered model. The bridge also has no `is_mock` column mapping.
- Root cause: worker model id (`mock-echo`) does not exist in the model registry, and usage schema/bridge does not persist mock status.
- Impact: usage and billing audit rows cannot be tied back to a real model record; mock runs are not explicitly marked in usage rows.

### AI-005 (P2) — Budget cap enforcement depends on provider-reported cost

- Evidence: `backend/app/services/orchestration.py` `_account()` raises `CapExceeded` only when `ctx.spent_usd + cost > max_cost`. `MockProvider` reports zero cost, so the default worker never trips a budget cap unless the chat function reports cost.
- Real run evidence: budget scenario only failed because the canned chat function reported `cost_usd=1.0`; default `MockProvider` runs complete with zero cost.
- Root cause: budget accounting uses extracted response cost rather than pricing real token counts.
- Impact: default/local runs and any adapter that omits cost bypass budget caps.

### AI-006 (P2) — Retry/escalation can loop over the same model and does not verify improvement

- Evidence: `backend/app/services/orchestration.py` `_reassign()` tries `task.alternate_models`, then falls back to `current`; escalation callback in `backend/app/workers/runner.py` cycles through candidates and may return the same model. Permanent failure run emitted `agent:escalation` repeatedly while status remained FAILED.
- Root cause: escalation is a model swap heuristic, not a verified recovery strategy; no outcome check guarantees improvement.
- Impact: retries can consume budget/time without changing result quality.

### AI-007 (P3) — Validation status can be optimistic for empty/weak objective signals

- Evidence: `backend/app/services/validation.py` `classify_result()` marks `VERIFIED` when any objective check passes, but `review_stub` and completeness are self-checks. For open-ended output, status caps at `PARTIALLY_VERIFIED`, not `VERIFIED`.
- Real run evidence: all successful mock deliverables reached `COMPLETED`, but their text was a canned mock string; validation accepted non-empty output.
- Root cause: deterministic checks validate shape, not semantic correctness.
- Impact: "completed" means structural validation passed, not that the answer is correct.

### AI-008 (P3) — MANUAL rejection is honest but strict

- Evidence: `backend/app/services/router.py` `MANUAL` branch validates only the requested model and raises `ManualModelRejected` on hard-filter failure; no substitution is performed.
- Real run evidence: unknown model and capability-missing model both returned HTTP 400 with reasons; no fallback occurred.
- Assessment: this behavior is correct and honest. The strictness means a manually selected model must satisfy every hard filter, including capabilities that may be over-required by deterministic analysis.

## What is genuinely intelligent vs deterministic-heuristic vs mocked

### Genuinely intelligent (optional, opt-in)

- Optional `cheap_model_hook` in `analyzer.py` can refine classification for complexity >= 4, but only additively; deterministic complexity never decreases.
- Optional `judge_fn` in `evaluator.py` can cross-check worker output and flag disagreement; it never replaces deterministic checks.
- Provider gateway fallback and circuit breaker are real operational mechanisms (timeouts, 5xx failover, open/half-open state).

### Deterministic-heuristic (no LLM, no network)

- Task analysis (`detect_category`, `estimate_complexity`, capability/tool detection) is regex/keyword scoring.
- Planning is fixed: complexity <= 2 becomes one task; otherwise analyze -> execute -> validate.
- Routing is deterministic filtering and weighted scoring over candidate fields.
- Validation is deterministic structural checks (JSON, compile, pytest, file existence, completeness).
- Escalation is arithmetic (`net_gain = expected_gain - latency_cost`) plus caps.

### Mocked / demo-only

- `MockProvider` is explicitly flagged `is_mock=True` on class, responses, models, and raw payload.
- Default worker uses `MockProvider`; all default local runs are mock runs.
- Seeded demo models are mock models with placeholder pricing and only `chat` capability.
- Benchmark suite includes `multimodal-flagged` cases explicitly labeled as text-only proxies.
- Billing defaults to test mode (`BILLING_ENABLED=false`); all billing calls return `test_mode=True` receipts.
- Routing fallback in a DB without eligible models selects `mock-echo` and labels it mock in rationale.

## Bottom line

The orchestration core is robust and honestly mocked, but its "intelligence" is mostly deterministic heuristics plus optional hooks. The biggest gaps are cost integrity (costs are not derived from real token counts) and routing effectiveness (strategies cannot select a real model in the seeded candidate set and collapse to a mock fallback).
