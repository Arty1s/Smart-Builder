# Workspace/Mode Verification — the seams work, the wiring between them does not

**Role:** independent verifier (audit only; no production code modified — the
pre-existing dirty-tree edits are the parent session's just-built features).
**Scope:** workspace/mode semantics against mandate scenarios A–G: gateway
model-lock contextvar (`providers/gateway.py`), orchestration dispatch lock +
handoff gate (`orchestration.py`), worker SAME/MULTI wiring + assigned-model
persistence (`workers/runner.py`), execution fanout/stamping/semantic gate
(`api/executions.py`), planner templates (`planner.py`), handoff packages
(`workflow_handoffs.py`), canonical routing (`canonical_routing.py`).
Context: `audit/FINAL_REVERIFICATION.md` (FD-1…FD-12 carried where relevant).
**Probe suite:** `backend/tests/test_workspace_verification.py` (new, 40 tests:
**22 passed, 18 `xfail(strict=True)`** — every xfail names a measured WV-*
defect; a fix XPASS-fails loudly). Predecessor suites re-run: **108 passed**
combined (`test_modes` 2, `test_dispatch_integration` 17,
`test_workspace_workflows` 11, `test_model_lock` 11, `test_workflow_handoffs`
10, plus agent-handoff/deliverables/deliverable-execution/budget-guard).

> **Evidence honesty (read first).** Every result below is mock-executed:
> fixture `RecordingAdapter`s behind a real `ProviderGateway`, canned
> `chat_fn`s, or the production default `MockProvider` echo. There is **no
> real-provider evidence in this audit**. "COMPLETED" means a mock chat
> returned text and terminal-state validation passed — it never means a real
> model produced the output, a real file was built by the execution flow, or
> generated code ran. The real-file deliverables service
> (`api/deliverables.py`) is a separate endpoint the execution flow never
> calls.

## 0. Blunt verdict

The individual mechanisms are mostly real: the gateway lock does block
unauthorized models when calls actually go through the gateway; the canonical
engine does differentiate by capability; strategy estimation does pick
MULTI for multi-domain work; the budget guard does refuse overspend. But the
**composition is broken at every seam the mandate asks about**:

- Planner workflow templates **never reach execution via the API** (WV-C1:
  the create flow pollutes the analysis dict, the planner rejects it as
  `extra_forbidden`, and fanout silently falls back to legacy/single tasks).
  Behind that, the templates' DAG depth (4–6) exceeds the orchestrator's
  hard depth cap of 3 anyway (WV-DEPTH1), so website/research/writing
  multi-stage flows cannot dispatch even with clean inputs.
- MULTI per-task routing **selects nothing in production**: the runner's
  canonical router returns a bare string the orchestrator's `_select_model`
  discards (WV-B0), and the persistence meant to record the result calls a
  method that does not exist on the worker and swallows the crash (WV-R1).
  Every mode therefore leaves `assigned_model_id` NULL — measured.
- The handoff gate **false-blocks every implement/validate task**, including
  complete ones (WV-H1): its build-call attempts bind the requirements dict
  as the task, so objectives are always empty. Incomplete handoffs "block"
  only because everything blocks.
- The production worker's chat path **bypasses the gateway entirely**
  (WV-A1), so the model lock is never consulted by the code path that
  actually runs executions; it only bites fixture/test wiring that routes
  through `ProviderGateway.chat`.
- Workspace continuity does not exist (WV-E1): a modification run creates a
  brand-new `deliverable-{id}.md` artifact with no lineage to the prior one,
  and the project-files table is never touched by executions.

Scenario scorecard: **A PARTIAL, B FAIL, C PARTIAL, D FAIL, E FAIL,
F PARTIAL, G PARTIAL** (details §1–§7). Do not ship the end-to-end
workspace/mode claim until WV-C1, WV-DEPTH1, WV-B0, WV-R1, WV-H1 are closed.

---

## 1. Scenario A — Same-model lock: PARTIAL

**Passing (gateway/orchestration seam, depth-legal legacy graph):**
`test_a_same_lock_every_call_on_depth_legal_graph` — planner fanout
(t1→t2→t3) dispatched SAME with a fixture gateway recording
(provider, model, messages) per call: every adapter call used
`locked-m` on `p1`; a nested unauthorized call (`evil-model`) raised
`ModelLockViolation` exactly once and **no adapter ever saw `evil-model`**.
Retries (`test_a_same_retry_after_failure_uses_same_model`): first call
fails, retry reuses `locked-m`. Judge/validation nesting
(`test_a_same_judge_nested_call_locked`): judge's `judge-model` call blocked
by the lock, judge's locked-model call succeeded; adapter saw only
`locked-m`. Gateway semantics also measured: lock pins the model **name**
only — a 5xx on p1 falls back to p2 carrying the same model string
(`test_a_gateway_provider_fallback_keeps_model_name`; dispatch sets
`set_model_lock(model=…)` with provider `None`, `orchestration.py:561`,
`gateway.py:457-470`).

**Semantic classification:** PASS for plain SAME — the classifier factory is
never invoked and the ANALYSIS event carries `semantic_skipped_lock: true`
with deterministic source (`test_a_semantic_gate_same_skips_classifier_factory`,
gate at `executions.py:866`); control SINGLE builds it exactly once.

**Failures:**
- **WV-DEPTH1 (mandate case itself):** complex website specs
  (research→plan_design→implement×2→validate→deliver, 5 batches) raise
  `CapExceeded: Dependency depth 5 exceeds cap 3` before any AI call
  (`test_a_same_website_every_call_locked`, xfail). `MAX_DEPTH=3`
  (`orchestration.py:61`, enforced `:811-818`) vs template depths
  (`planner.py:624-660`).
- **WV-A1:** production default chat path never consults the lock:
  `_default_mock_chat_fn` calls `provider.chat(request)` directly
  (`runner.py:1082-1091`) and `_worker()` constructs the worker with a bare
  `MockProvider` (`executions.py:1325-1328`). Measured: under an active
  lock, the default chat_fn happily delivers `evil-model` to the adapter
  (`test_a_default_worker_chat_fn_respects_lock`, xfail). Task calls still
  carry the locked model because `_select_model` returns it — the lock is
  enforced by selection, not by the gateway, on the only path that runs.
- **WV-A2:** `_reassign`'s `alternate_models` fallback ignores SAME mode
  (`orchestration.py:1411-1413`): a SAME task with alternates switches to
  `other-m` on retry (measured: calls `['locked-m','other-m']`, xfail).
  Mitigated in production fanout only because planner specs set
  `alternate_models=[]` (`executions.py:385`).
- **WV-A3 (low):** SAME+`manual_model` re-enables classifier construction
  (`executions.py:866`); factory invoked once (xfail). With an analysis
  model configured, create-time classification could call a non-locked
  model (the lock contextvar only exists inside dispatch anyway).

## 2. Scenario B — Multi-model canonical routing: FAIL

**Engine level PASS** (`test_b_engine_capability_differentiation`,
`test_b_engine_dominant_model_reused`, direct `ModelRouter.route` with
runner-shaped candidates): research/reasoning/validation-capped analyses
pick the reasoning model, code-capped pick the code model; a dominant
bench-0.95 model is truthfully reused for every analysis. Receipts exist at
this seam (`decision.candidates`, `decision.receipt`).

**Worker level: nothing is selected or recorded.**
- **WV-B0:** runner `canonical_router` returns a bare string
  (`runner.py:1810`); `_select_model` extracts via `_field(result,
  "model_id", …)` which is `None` for a string, then falls through to
  alternates/None (`orchestration.py:1379-1388`). Measured directly:
  bare-string router ⇒ chat receives `model_id=None`, run records `None`;
  dict router ⇒ correct pick. Escalation handles bare strings
  (`orchestration.py:1474`) — initial selection does not. The predecessor
  smoke test hides this with `assert all(...) or True`
  (`test_model_lock.py:298`).
- **WV-R1:** `_persist_assigned_models` calls `self._pk(...)`
  (`runner.py:1389`) — `ExecutionWorker` has no `_pk` (it lives on
  `SqlAlchemyUsageBridge`, `runner.py:749`); the `AttributeError` is
  swallowed at `runner.py:1405-1406` and again at the call site
  (`runner.py:1911-1914`). `hasattr(ExecutionWorker, "_pk")` is `False`
  (measured). Result: `assigned_model_id` is NULL after SINGLE, SAME and
  MULTI runs alike (see §8).
- **WV-C1 stacking:** via the API the worker never even receives planner
  specs (legacy fallback), so per-stage capabilities the mandate asks to
  route by are absent before routing starts.
- **WV-B1:** runner `_profile_to_candidate` sets
  `bench_score = first benchmark value only` (`runner.py:1693-1698`). With
  runner-shaped candidates, a `{coding:.99, reasoning:.30}` model beats a
  `{coding:.30, reasoning:.99}` model on a reasoning analysis — domain
  benchmarks never reach the scorer (xfail; consistent with FD-3b).
- **WV-B3:** planner emits capabilities outside the analyzer vocabulary —
  `validation` (`planner.py:524,637,651`), `summarization`
  (`planner.py:638,650,656,660`) vs `KNOWN_CAPABILITIES`
  (`analyzer.py:84-96`). `canonical_router` builds `TaskAnalysis` verbatim
  (`runner.py:1728-1739`) ⇒ `ValidationError: unknown capability:
  'validation'` ⇒ route returns `None` for validate/deliver/report stages
  (measured; xfail). Latent behind WV-C1 on the API path.

Worker tests `test_b_worker_multi_capability_assignment`,
`test_b_worker_multi_dominant_model_assignment`: **xfail (WV-B0+WV-R1+WV-C1)**.

## 3. Scenario C — AUTO: PARTIAL

**Planner seam PASS:** clean analysis ⇒ AUTO simple (complexity 1) → 1
task; complex website → research/plan_design/implement×2/validate/deliver
(`test_c_planner_auto_simple_single_complex_multi`, `planner.py:460-483,624-638`).
**Strategy seam PASS:** simple profile ⇒ `SINGLE` via the explicit
simple-task rule (`strategy.py:240,312-317`); multi-domain profile with
domain-diverse priced candidates ⇒ `MULTI_MODEL_MULTI` with auditable
alternatives (`test_c_strategy_*`). Note measured estimation behaviour:
with homogeneous candidates the fan-out gain is exactly `+0.000` and the
epsilon rule (`strategy.py:272-282,340-348`) collapses even complex tasks
to SINGLE — by design, but it means "complex ⇒ multi" holds only when
domain evidence differs.

**API seam FAIL — WV-C1:** `_enqueue_execution` writes `task_profile`,
`classification` (always, `executions.py:893-900`) and `strategy_choice`
(when candidates exist, `:934`) into the analysis dict, then calls
`_fanout_tasks` with it (`:988`). `TaskAnalysis` is extra-forbidden, so
`_planner_task_specs` raises and AUTO silently returns the single-task
fallback (`executions.py:440-452`); SAME/MULTI similarly degrade to the
legacy 3-role fallback with **no dependencies** (`:414-437`). Measured:
polluted analysis ⇒ `ValidationError: Extra inputs are not permitted`
(`task_profile`, `classification`, …) and AUTO ⇒ `['t1']`
(`test_c_polluted_analysis_reaches_planner`, xfail); API AUTO complex
prompt ⇒ `['t1']` (`test_c_auto_api_simple_one_task_complex_many`, xfail);
API SAME website ⇒ `['t1','t2','t3']` (measured via `--runxfail` on the
G probe). This single defect nullifies the planner templates, AUTO
fan-out, and every downstream scenario routed through the API.

## 4. Scenario D — Handoff integrity: FAIL

**Service level PASS** (`test_d_handoff_service_complete_vs_incomplete`,
`workflow_handoffs.py`): `build_handoff` harvests
specifications/acceptance/file_refs, `validate_handoff(pkg,
"software")` accepts complete and rejects spec-less packages,
`summarize_for_prompt` carries specs + refs (not bodies).

**Orchestration gate FAIL — WV-H1/H2/H3:**
- WV-H1: `_handoff_gate` tries `build(task, ctx, upstream)` → `TypeError`,
  then `build(req, upstream)` where `req` is the `{"required": [...]}`
  dict — so the package is built from the requirements stub: objectives
  always empty (`orchestration.py:1552-1573`). Measured end-to-end:
  plan_design returns full specs JSON ⇒ implement run FAILED with
  `handoff validation failed: handoff objectives must not be empty`,
  implement chat never called, no supplement stored
  (`test_d_complete_handoff_survives_into_implement`, xfail).
- WV-H2: even a correctly-bound build would starve: `_planner_task_specs`
  drops the planner's `acceptance_criteria` (`executions.py:377-388` vs
  `planner.py:42`), and upstream outputs in `ctx.outputs` are raw strings
  (`orchestration.py:1519-1521`) while `build_handoff` expects
  `list[dict]` with `specifications` keys (`workflow_handoffs.py:252-278`)
  — JSON text is never parsed into specifications.
- WV-H3: `validate(pkg)` never passes `deliverable_kind`
  (`orchestration.py:1579`), so the software-spec rule
  (`workflow_handoffs.py:379-384`) is unenforced at the gate even if H1/H2
  were fixed.
- Incomplete handoffs do block (`test_d_incomplete_handoff_blocks_dependent`
  PASS) — but vacuously: complete ones block identically. The verbatim
  HANDOFF channel in `_build_messages` (`orchestration.py:1653-1694`)
  would carry specs to implement **if** the gate ever let it run; today it
  cannot, and the `summarize_for_prompt` supplement is unreachable.

## 5. Scenario E — Workspace continuity: FAIL

Seeded via API: website project + uploaded `notes.txt` (memory-ingested)
+ `unrelated.txt`; a v1 SINGLE execution run produced
`deliverable-{id}.md`; a modification execution then ran mock-labelled.

- **WV-E1:** the prior artifact is **not** updated and the new artifact
  carries no lineage/version reference to it; `_finalize` always creates
  `deliverable-{new_id}.md` (`runner.py:2022-2033`). The project-files list
  is unchanged by executions (separate `project_files` table; no writer on
  this path). Measured by `test_e_existing_artifact_updated_and_files_reflect`
  (xfail). Corollary: project preview cannot surface execution artifacts —
  preview kinds exclude runner's `kind="deliverable"`
  (`projects.py:290` vs `runner.py:2029`).
- Passing half: unrelated file bytes untouched after the run, new artifact
  exists with mock-labelled content (`mock echo: …`), memory document
  still present (`test_e_unrelated_file_untouched_and_mock_labelled` PASS).

## 6. Scenario F — Failure recovery: PARTIAL

- **SAME, failing model:** PASS — retries stay on the locked model, run
  FAILs honestly, no other model attempted
  (`test_f_same_failing_model_never_switches`; gateway-backed calls all
  `locked-m`). Caveat WV-A2 when alternates are present.
- **MULTI, failing model:** orchestration mechanics PASS with a
  dict-returning router — primary fails, escalation excludes it, retry on
  secondary completes (`test_f_multi_orchestration_escalation_dict_router`).
  Worker level FAIL (`test_f_multi_worker_reroutes_excluding_failed`,
  xfail WV-B0): initial selection is `None`, so the canonical primary is
  never attempted; the escalation path's candidate list exists in-memory
  (`runner.py:1808-1809`) but is never persisted as a receipt.
- **Budget:** PASS at both seams. `budget_guard`: reserve $0.20 against a
  $0.10 ledger raises `BudgetExceeded` (402) with balance byte-identical
  (reserved 0 / spent 0 / remaining 0.10); reserve $0.08 + reconcile $0.03
  settles to spent 0.03 / remaining 0.07, no overspend
  (`test_f_budget_guard_insufficient_no_overspend`, `budget_guard.py:412,516`).
  Orchestration: a $5.00 response against a $0.01 cap raises `CapExceeded`
  on first accounting, no retry-spend loop
  (`test_f_orchestration_budget_cap_blocks_overspend`, `orchestration.py:2019-2023`).

## 7. Scenario G — Full flow per workspace type: PARTIAL

Full pipeline = API create (analyze→plan→route) → worker execute (mock) →
validate → deliverable artifact. Measured with the **production default
worker** (bare `MockProvider`, no injected chat):

| Workspace | Tasks via API | Result | Artifact |
|---|---|---|---|
| website | `['t1','t2','t3']` (WV-C1 fallback; clean seam would be 5-stage) | xfail — WV-C1, WV-DEPTH1 behind it | — |
| research | legacy fallback (clean seam: 6-stage) | xfail — WV-C1, WV-DEPTH1 | — |
| writing | legacy fallback (clean seam: 4-stage) | xfail — WV-C1, WV-DEPTH1 | — |
| data | depth-3 template fits caps | **COMPLETED** | `deliverable-{id}.md`, mock-labelled |
| general (no project) | legacy 3-task depth-legal | **COMPLETED** | `deliverable-{id}.md`, mock-labelled |

(`test_g_data_full_flow`, `test_g_general_full_flow` PASS;
website/research/writing xfail.)

**Validation honesty PASS:** execution-flow validation is terminal-state
only (`all_agents_terminal`); no event or artifact claims a runtime/code
check. At the deliverables-service seam, with `CODE_EXEC_ENABLED` off,
`validate_static_site` reports `passed=None`, `reason="code execution
disabled"`, sandbox check `passed=None` — never a fabricated green
(`test_g_code_exec_disabled_validation_honest`, `deliverables.py:628-701`).
But note what "deliver" means here: a markdown echo stuffed with the mock
transcript (`runner.py:2019-2033`), not a generated site/report/code
package — the execution flow never invokes `produce_*`. Mock labelling is
present only in content (`mock echo:` prefix from `MockProvider`);
artifact rows carry no `is_mock` flag.

## 8. Receipts, assigned models, fanout literals

- **`assigned_model_id` persisted after a run: NO — in any mode.** After
  COMPLETED SINGLE and SAME runs (default worker), every
  `execution_tasks.assigned_model_id` row is NULL (measured;
  `test_receipt_single_assigned_model_persisted`,
  `test_receipt_same_assigned_model_persisted`, both xfail WV-R1). The
  column exists (`models.py:549-551`) and the UPDATE is written
  (`runner.py:1397-1403`) but crashes before executing. Per-task model
  records that do exist: the single create-time `RoutingDecision` row and
  `agent:task_started` progress events (which carry `model_id=None` for
  MULTI tasks under WV-B0). There is no persisted per-task routing receipt
  (scores/rationale) for MULTI decisions — `_task_candidates` is
  process-local (`runner.py:1648,1808-1809`).
- **Fanout mock literals: PASS.** `_fanout_tasks` output contains no
  `mock-echo`/`mock-tools` anywhere across SINGLE/SAME/MULTI/AUTO ×
  complexities {1,3,5} × project types {website, research, writing, data,
  general, None} (`test_fanout_no_mock_model_literals_any_mode`). Caveat
  for honesty: the create-flow *routing* fallback still stamps
  `mock-echo` as the selected model into `RoutingDecision` and SAME/SINGLE
  task specs when no verified model exists (`executions.py:727-742`,
  stamping `:1064-1074`) — labelled mock, but it is a model-id, so
  "no mock ids" holds only for the fanout function the mandate scoped.

## 9. Defect list, ranked

| # | Defect | Sev | Evidence (file:line) |
|---|---|---|---|
| WV-C1 | Create flow pollutes analysis dict (`task_profile`/`classification`/`strategy_choice`) before planning; extra-forbidden planner rejects it; AUTO→single fallback, SAME/MULTI→legacy fallback. Planner templates unreachable via API | **Critical** | `executions.py:893-900,934,988,414-452`; `planner.py:347-352`; probes §3 |
| WV-DEPTH1 | Workflow DAG depths 4–6 > orchestrator `MAX_DEPTH=3`; multi-stage templates CapExceeded at dispatch (clean seam) | **Critical** | `orchestration.py:61,811-818`; `planner.py:624-660` |
| WV-B0 | `_select_model` discards bare-string router results; runner canonical router returns bare string ⇒ MULTI `model_id=None` everywhere | **Critical** | `orchestration.py:1379-1388` vs `runner.py:1810`; probe §2 |
| WV-R1 | `_persist_assigned_models` calls missing `ExecutionWorker._pk`; crash swallowed ⇒ `assigned_model_id` never persisted (any mode) | **Critical** | `runner.py:1389,1405-1406,1911-1914`; `_pk` at `runner.py:749` (other class) |
| WV-H1 | Handoff gate build attempts bind requirements dict as task ⇒ objectives always empty ⇒ all implement/validate tasks false-blocked | **Critical** | `orchestration.py:1552-1573`; probe §4 |
| WV-A1 | Production worker chat bypasses `ProviderGateway` (direct `provider.chat` on bare `MockProvider`); gateway lock never consulted in prod path | High | `runner.py:1082-1091`; `executions.py:1325-1328` |
| WV-E1 | No continuity: modification runs create unlinked new artifacts; project files untouched; preview kind filter excludes execution artifacts | High | `runner.py:2022-2033`; `projects.py:290` |
| WV-B1 | Runner candidate conversion keeps only first benchmark value as `bench_score`; domain strengths lost | High | `runner.py:1693-1698`; probe §2 |
| WV-H2 | `_planner_task_specs` drops `acceptance_criteria`; upstream string outputs never parsed into `specifications` | Medium | `executions.py:377-388`; `orchestration.py:1519-1521`; `workflow_handoffs.py:252-278` |
| WV-B3 | Planner capabilities (`validation`, `summarization`, …) outside analyzer `KNOWN_CAPABILITIES` ⇒ canonical-router `TaskAnalysis` validation fails for validate/deliver stages | Medium | `planner.py:524,637-638,650-656,660`; `analyzer.py:84-96,671-676`; `runner.py:1728-1739` |
| WV-H3 | Gate never passes `deliverable_kind` to `validate_handoff`; software-spec requirement unenforced at gate | Medium | `orchestration.py:1579`; `workflow_handoffs.py:348,379-384` |
| WV-A2 | `_reassign` alternate-models fallback ignores SAME mode (switch on retry if alternates present; fanout mitigates with `[]`) | Medium | `orchestration.py:1411-1413`; `executions.py:385` |
| WV-A3 | SAME+manual exempts semantic gate; classifier factory built (non-locked model possible at create) | Low | `executions.py:866` |

Observations (not defects): lock pins model name, not provider (5xx
fallback switches provider under lock, §1); strategy estimation collapses
to SINGLE when fan-out quality gain is zero (§3); `test_model_lock.py:298`
asserts MULTI assignment with `or True`, masking WV-B0/WV-R1 in the
predecessor suite (11 passed there proves little end-to-end).

## 10. Suite counts (final runs, this audit)

| Suite | Result |
|---|---|
| `test_workspace_verification` (new) | **22 passed, 18 xfailed, 0 failed** |
| `test_modes` | 2 passed |
| `test_dispatch_integration` | 17 passed |
| `test_workspace_workflows` | 11 passed |
| `test_model_lock` | 11 passed |
| `test_workflow_handoffs` | 10 passed |
| Above + `test_agent_handoff`, `test_deliverables`, `test_deliverable_execution`, `test_budget_guard` combined | **108 passed** |

No production code was modified by this audit. Remaining predecessor
failures from `audit/FINAL_REVERIFICATION.md` §6 (routing landscape pins)
were not re-run; they are orthogonal to workspace/mode wiring. All results
above are from clean reruns in `backend/`; warnings are the pre-existing
SAWarning drop-cycle.

**Bottom line:** the mandate's mechanisms exist and pass in isolation —
gateway lock, canonical differentiation, strategy estimation, budget
guard, handoff packages, honest code-exec-disabled validation. The
workspace/mode *semantics* as shipped do not hold end-to-end: planner
templates are unreachable via the API (WV-C1) and undispatchable behind
that (WV-DEPTH1), MULTI routing selects and records nothing (WV-B0,
WV-R1), handoffs block everything (WV-H1), the lock guards a gateway the
production worker never calls (WV-A1), and modification runs do not
continue the workspace (WV-E1). Everything marked COMPLETED in this audit
is mock-executed; no real-provider evidence exists.
