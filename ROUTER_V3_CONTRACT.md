# Intelligent Router v3 — Interface Contract (2026-12-12)

Baseline `a463f0f`. Goal: functional, evidence-based routing with strategy selection and receipts.

## Ownership (no overlaps)
- **Team A (Muse)** — `services/task_profile.py` (new), `services/strategy.py` (new), `services/receipt.py` (new), `services/analyzer.py` (extend), `services/router.py` (owns; may call B's modules), tests `test_task_profile.py`, `test_strategy_selection.py`, `test_router_v3.py`.
- **Team B (HY4)** — `services/model_profile.py`, `services/eligibility.py`, `services/ranking.py`, `services/feedback.py` (all new), `alembic/versions/0010_model_intelligence.py`, tests `test_model_profile.py`, `test_eligibility.py`, `test_ranking.py`, `test_feedback.py`. **Must not edit router.py/analyzer.py.**
- **Team C (Beam)** — `api/intelligence.py` (new), `frontend/app/admin/page.tsx` (intelligence tab), `frontend/lib/intelligence.ts` (new), `tests/test_intelligence_api.py`. **Must not edit router.py/services owned above.**

## Frozen interfaces (B implements, A consumes; A must degrade gracefully if import fails)
```python
# model_profile.py
@dataclass
class ModelProfile:
    model_id: int; name: str; display_name: str
    provider_id: int | None; provider_name: str | None
    status: str                 # active|degraded|experimental|deprecated|disabled|discovered
    enabled: bool; healthy: bool
    capabilities: set[str]; modalities: set[str]
    context_window: int | None; max_output: int | None
    supports_tools: bool; supports_streaming: bool; supports_structured: bool
    input_cost: float | None; output_cost: float | None; cached_cost: float | None  # USD / 1M
    pricing_verified_at: str | None
    benchmark: dict[str, float]; benchmark_samples: dict[str, int]
    extra: dict
def build_profiles(db, organization_id: int | None = None) -> list[ModelProfile]

# eligibility.py
@dataclass
class Rejection:
    model_id: int; name: str; reasons: list[str]
def filter_eligible(profiles, *, required_capabilities=(), required_modalities=(),
    min_context=0, need_tools=False, need_streaming=False, need_structured=False,
    budget=None, allowed_model_ids=None, allowed_providers=None,
    allow_statuses=("active","experimental","degraded")) -> tuple[list[ModelProfile], list[Rejection]]

# ranking.py
@dataclass
class ScoredCandidate:
    model_id: int; name: str; score: float; components: dict[str, float]
    expected_cost: float | None; expected_latency_ms: float | None
    confidence: float; assumptions: list[str]
def rank(profiles, *, task_domain: str, policy: str, budget: float | None = None,
    weights: dict | None = None, history: dict | None = None,
    input_tokens: int = 2000, expected_output_tokens: int = 800) -> list[ScoredCandidate]

# feedback.py
def record_outcome(db, *, execution_id, model_id, domain, success, cost, latency_ms,
    retries=0, validation_status=None, provider_error=False) -> None
def model_stats(db, model_id: int, domain: str | None = None) -> dict
def recompute_aggregates(db, *, model_id: int | None = None) -> int
```

## A's required additions
- `TaskProfile` (pydantic, strict) fields: intent, primary_domain, secondary_domains, complexity 1-5, deliverable, required_capabilities, required_tools, input_modalities, output_modality, context_tokens_estimate, reasoning_requirement, accuracy_requirement, creativity_requirement, freshness_required, privacy_level, latency_sensitivity, budget_sensitivity, decomposable, needs_validation, needs_clarification, risk_level, recommended_strategy, classification_source, classification_cost_usd.
- `analyzer.analyze()` keeps its public return shape backward-compatible (TaskAnalysis gains fields, existing keys preserved).
- `strategy.select_strategy(task_profile, candidates_summary, policy, budget) -> StrategyChoice{mode, expected_quality, expected_cost, expected_latency_s, rationale, alternatives}` comparing single vs same_model vs multi_model utilities; must be able to choose SINGLE for simple tasks (explicit test).
- `receipt.DecisionReceipt` pydantic: task_type, complexity, capabilities, policy, strategy, selected[{model_id,name,role}], candidates[{model_id,score,components,expected_cost}], rejected[{model_id,reasons}], est_cost, est_latency_s, confidence, tradeoffs, router_version="3.0", benchmark_snapshot, created_at. Router returns it in decision payload under key `receipt` (backward-compatible keys kept).
- Router keeps existing signature/keys; adds receipt + `strategy` + policy weights version.

## Rules
- No fabricated benchmark numbers; unknown stays None/absent.
- No model hardcoded as best; weights configurable via env + DB policy.
- Preserve 493 backend tests; add new ones.
- Migration 0010 additive + idempotent (adds Model.lifecycle_status, capability_tags JSON, release_info JSON, verified_at, plus index).
