# Phase 2 Contract — Adaptive Intelligence (2026-12-12)

Baseline `6222fc8` (588 backend tests). No regressions. No fake evidence.

## Ownership (exclusive)
- **T1 Muse — Semantic task intelligence (P0.1)**: `services/analysis_model.py`, `services/semantic_classifier.py` (new), `analyzer.py` (hook), `scripts/eval_classification.py`, `scripts/classification_eval.json` (versioned dataset), tests `test_semantic_classification.py`.
- **T2 HY4 — Adaptive controller + graph estimation (P0.2, P0.3)**: `services/adaptive_controller.py`, `services/estimation.py` (new), `services/strategy.py` (replace static multipliers), `planner.py` (versioned plans), `orchestration.py` (hooks), tests `test_adaptive_controller.py`, `test_graph_estimation.py`.
- **T3 HY4 — Budget safety + calibration + feedback bias (P0.4, P0.7, P0.8)**: `services/budget_guard.py` (new), `services/ranking.py`, `services/feedback.py`, `services/eligibility.py`, `services/usage.py` (hooks only), tests `test_budget_guard.py`, `test_ranking_calibration.py`, `test_feedback_bias.py`.
- **T4 Beam — Competitive evaluation + onboarding (P0.9, P0.5 non-credential parts)**: `scripts/benchmark_arms.py` (A–F arms), `scripts/eval_dataset_v1.json` (held-out, versioned), `backend/app/api/onboarding.py` (new: status + sync stubs with honest states), `frontend/components/admin/ModelOnboarding.tsx`, `frontend/lib/onboarding.ts`, tests `test_onboarding_api.py`, `test_eval_arms.py`.
- No one edits `main.py` (coordinator wires).

## Frozen interfaces
```python
# semantic_classifier.py
@dataclass Classification:
    profile: TaskProfile; source: str            # deterministic|semantic|hybrid
    confidence: float; escalated: bool; cost_usd: float; cached: bool
def classify(prompt: str, context: dict | None = None, *, classifier=None) -> Classification
# classifier callable: (prompt, context) -> dict with subset of TaskProfile fields
# escalation rule: deterministic runs first; escalate when confidence < 0.6
#   OR ambiguous markers OR >=2 domains OR complexity>=4. classifier None -> stay deterministic, escalated=False, cost 0.
# Never call classifier for complexity<=2 and single domain.

# estimation.py
@dataclass StrategyEstimate:
    mode: str; expected_cost: float; expected_latency_s: float
    expected_quality: float; success_probability: float; critical_path_s: float
    components: dict; assumptions: list[str]
def estimate_mode(mode, *, profile, candidates, plan_tasks=None, history=None) -> StrategyEstimate
# critical path via DAG topo/longest-path when plan_tasks provided; else depth*latency heuristic labeled as prior

# adaptive_controller.py
class AdaptiveController:
    def __init__(self, *, max_replans=3, max_added_tasks=2, budget_remaining=None, router=None, estimator=None)
    def reassess(self, *, plan, task, observation, remaining_budget) -> Revision
# Revision: {"revision": n, "changes":[{type,detail}], "requires_approval": bool, "reason": str}
# trigger categories: missing_capability, validation_fundamental, provider_degraded,
#   budget_changed, unexpected_complexity, new_dependency, tool_surprise
# bounded: no revision beyond caps; completed tasks immutable; pending tasks only.

# budget_guard.py
def reserve(db, *, org_id, user_id, amount_usd, execution_id, ttl_s=900) -> Reservation  # atomic, raises BudgetExceeded
def reconcile(db, reservation_id, actual_usd) -> dict
def require_estimated_cost(profile, *, hard_budget: bool, tokens_in, tokens_out) -> float | None
# hard_budget=True and pricing missing -> None (caller must exclude model), never 0.0
```

## Binding rules
- MockProvider stays dev-only; benchmarks label mock.
- Unknown price under hard budget = excluded (P0.4 explicit).
- Ranking confidence ≠ correctness probability; label `confidence_kind="heuristic"` unless calibrated.
- Feedback: Wilson interval, complexity strata, version separation, drift flag; no self-reinforcing selection.
- Adaptive: completed tasks immutable; approvals for material budget/scope; auditable revisions array.
