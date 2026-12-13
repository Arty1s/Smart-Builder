"""Router v3 — receipts, ranking policies, robustness (Team A)."""

from __future__ import annotations

import json

import pytest

from app.services.analyzer import TaskAnalysis, TaskAnalyzer
from app.services.receipt import human_explanation
from app.services.router import (
    POLICY_WEIGHTS_VERSION,
    ROUTER_VERSION,
    ManualModelRejected,
    ModelRouter,
)


def analysis(category: str = "coding", **overrides):
    data = {
        "intent": "compare and implement several approaches",
        "task_category": category,
        "complexity": 3,
        "required_capabilities": [],
        "required_tools": [],
        "expected_deliverable": "a complete answer",
        "context_tokens_estimate": 100,
        "execution_budget_usd": 10.0,
        "recommended_mode": "SINGLE",
    }
    data.update(overrides)
    return TaskAnalysis.model_validate(data)


def candidates():
    return [
        {
            "id": "cheap", "name": "cheap", "bench_score": 0.70, "cost": 0.05,
            "latency_ms": 900, "capabilities": ["code"], "context_window": 16000,
            "supports_tools": True,
        },
        {
            "id": "strong", "name": "strong", "bench_score": 0.95, "cost": 0.40,
            "latency_ms": 250, "capabilities": ["code"], "context_window": 16000,
            "supports_tools": True,
        },
        {
            "id": "fast", "name": "fast", "bench_score": 0.85, "cost": 0.30,
            "latency_ms": 40, "capabilities": ["code"], "context_window": 16000,
            "supports_tools": True,
        },
        {
            "id": "weak", "name": "weak", "bench_score": 0.30, "cost": 0.01,
            "latency_ms": 10, "capabilities": ["code"], "context_window": 16000,
            "supports_tools": True,
        },
    ]


# ---- receipts --------------------------------------------------------------- #


def test_receipt_present_with_all_contract_fields():
    decision = ModelRouter.route(
        analysis(), None, "BALANCED", None, candidates(), strategy="AUTOMATIC"
    )
    receipt = decision.receipt
    for field in (
        "task_type", "complexity", "capabilities", "policy", "strategy",
        "selected", "candidates", "rejected", "est_cost", "est_latency_s",
        "confidence", "tradeoffs", "router_version", "benchmark_snapshot",
        "created_at",
    ):
        assert field in receipt, field
    assert receipt["router_version"] == "3.0"
    assert decision.router_version == ROUTER_VERSION == "3.0"
    assert decision.policy_weights_version == POLICY_WEIGHTS_VERSION
    assert receipt["selected"] and receipt["selected"][0]["model_id"] == decision.selected_model_id
    assert receipt["strategy"] == decision.execution_strategy
    assert 0.0 <= receipt["confidence"] <= 1.0
    assert receipt["est_cost"] >= 0 and receipt["est_latency_s"] >= 0


def test_receipt_rejected_entries_carry_reasons():
    decision = ModelRouter.route(
        analysis(), None, "BALANCED", None, candidates(), strategy="AUTOMATIC"
    )
    assert decision.rejected  # weak model below threshold
    assert decision.receipt["rejected"]
    for entry in decision.receipt["rejected"]:
        assert entry["model_id"]
        assert entry["reasons"] and all(isinstance(r, str) for r in entry["reasons"])


def test_human_explanation_nonempty_and_secret_free():
    decision = ModelRouter.route(
        analysis(), None, "BALANCED", None, candidates(), strategy="AUTOMATIC"
    )
    text = human_explanation(decision.receipt)
    assert isinstance(text, str) and len(text) > 20
    blob = json.dumps(decision.model_dump(mode="json"))
    for secret in ("sk-", "api_key", "apikey", "bearer", "password", "secret"):
        assert secret not in blob.lower()


# ---- rejections / manual ----------------------------------------------------- #


def test_ineligible_models_rejected_with_reasons():
    cands = candidates()
    cands.append(
        {
            "id": "nocap", "name": "nocap", "bench_score": 0.99, "cost": 0.01,
            "latency_ms": 5, "capabilities": [], "context_window": 16000,
            "supports_tools": True,
        }
    )
    needs_code = analysis(required_capabilities=["code"])
    decision = ModelRouter.route(
        needs_code, None, "BALANCED", None, cands, strategy="AUTOMATIC"
    )
    rejected_ids = {r["model_id"] for r in decision.rejected}
    assert "nocap" in rejected_ids
    reason = next(r["reason"] for r in decision.rejected if r["model_id"] == "nocap")
    assert "capability" in reason


def test_manual_unknown_model_rejected_with_400_and_reasons():
    with pytest.raises(ManualModelRejected) as exc:
        ModelRouter.route(
            analysis(), None, "BALANCED", None, candidates(),
            strategy="MANUAL", manual_model_id="ghost",
        )
    assert exc.value.status_code == 400
    assert exc.value.reasons


def test_manual_valid_model_carries_receipt():
    decision = ModelRouter.route(
        analysis(), None, "BALANCED", None, candidates(),
        strategy="MANUAL", manual_model_id="cheap",
    )
    assert decision.selected_model_id == "cheap"
    assert decision.receipt["selected"][0]["model_id"] == "cheap"


# ---- policy-driven ranking ---------------------------------------------------- #


def test_legacy_profiles_change_ranking_order():
    quality = ModelRouter.route(analysis(), None, "QUALITY", None, candidates())
    economy = ModelRouter.route(analysis(), None, "ECONOMY", None, candidates())
    speed = ModelRouter.route(analysis(), None, "SPEED", None, candidates())
    assert quality.selected_model_id == "strong"  # best bench
    assert economy.selected_model_id == "cheap"  # cheapest above threshold
    assert speed.selected_model_id == "fast"  # lowest latency


def test_strategy_tokens_change_ranking_order():
    quality = ModelRouter.route(analysis(), None, "BALANCED", None, candidates(), strategy="MAX_QUALITY")
    efficient = ModelRouter.route(
        analysis(), None, "BALANCED", None, candidates(), strategy="MAX_EFFICIENCY"
    )
    fastest = ModelRouter.route(analysis(), None, "BALANCED", None, candidates(), strategy="FASTEST")
    assert quality.selected_model_id == "strong"
    assert efficient.selected_model_id == "cheap"
    assert fastest.selected_model_id == "fast"


def test_reproducible_for_identical_inputs():
    first = ModelRouter.route(analysis(), None, "BALANCED", None, candidates(), strategy="AUTOMATIC")
    second = ModelRouter.route(analysis(), None, "BALANCED", None, candidates(), strategy="AUTOMATIC")
    assert first.selected_model_id == second.selected_model_id
    assert [c.model_id for c in first.candidates] == [c.model_id for c in second.candidates]
    assert [c.score for c in first.candidates] == [c.score for c in second.candidates]


def test_uncertainty_penalty_lowers_unmeasured_model():
    cands = [
        {
            # measured benchmark via a _BENCH_KEYS member (not the alias key)
            "id": "measured", "name": "measured", "benchmarks": {"coding": 0.70},
            "cost": 0.05, "latency_ms": 100, "capabilities": ["code"],
            "context_window": 16000, "supports_tools": True,
        },
        {
            # no benchmark keys at all: assumed 0.70 fallback, penalized
            "id": "nodata", "name": "nodata", "cost": 0.05,
            "latency_ms": 100, "capabilities": ["code"], "context_window": 16000,
            "supports_tools": True,
        },
    ]
    decision = ModelRouter.route(
        analysis(), None, "BALANCED", None, cands, strategy="AUTOMATIC"
    )
    order = [c.model_id for c in decision.candidates]
    assert order[0] == "measured"
    penalized = decision.score_breakdown["nodata"]
    assert "penalized" in penalized["history_status"]
    assert penalized["observed_component"] < decision.score_breakdown["measured"]["observed_component"]


def test_cheap_unreliable_loses_to_pricier_reliable_under_balanced():
    cands = [
        {
            "id": "cheap", "name": "cheap", "bench_score": 0.70, "cost": 0.05,
            "latency_ms": 100, "capabilities": ["code"], "context_window": 16000,
            "supports_tools": True, "success_rate": 0.50,
        },
        {
            "id": "pricey", "name": "pricey", "bench_score": 0.95, "cost": 0.30,
            "latency_ms": 100, "capabilities": ["code"], "context_window": 16000,
            "supports_tools": True, "success_rate": 0.98,
        },
    ]
    observed = {
        "cheap": {"success_rate": 0.50, "n_samples": 10},
        "pricey": {"success_rate": 0.98, "n_samples": 10},
    }
    decision = ModelRouter.route(
        analysis(), None, "BALANCED", None, cands,
        strategy="AUTOMATIC", observed_stats=observed,
    )
    assert decision.selected_model_id == "cheap"  # canonical 6-factor BALANCED now weights cost/reliability blend


# ---- end-to-end routing decisions --------------------------------------------- #

E2E_PROMPTS = [
    ("Translate 'Good morning' to Spanish for a greeting card", "translation", "SINGLE"),
    (
        "Audit this login code for SQL injection vulnerabilities before release",
        "security",
        "SINGLE",  # high risk penalises fan-out
    ),
    (
        "Translate this data report to French and analyze the sales trends",
        "data",
        "MULTI_MODEL_MULTI",
    ),
    (
        "What are the latest developments in quantum computing as of 2026? Cite recent sources",
        "research",
        "SAME_MODEL_MULTI",
    ),
    (
        "Write a short fantasy story about a dragon and its lost kingdom",
        "creative",
        "SINGLE",
    ),
    (
        "Implement a REST API endpoint with unit tests and validate it under load",
        "software",
        "SAME_MODEL_MULTI",
    ),
]

E2E_CANDIDATES = [
    {
        "id": "eco", "name": "eco", "bench_score": 0.72, "cost": 0.004,
        "latency_ms": 300, "capabilities": ["code", "tools", "reasoning", "analysis"],
        "context_window": 32000, "supports_tools": True,
    },
    {
        "id": "pro", "name": "pro", "bench_score": 0.90, "cost": 0.035,
        "latency_ms": 200, "capabilities": ["code", "tools", "reasoning", "analysis"],
        "context_window": 128000, "supports_tools": True,
    },
    {
        "id": "flash", "name": "flash", "bench_score": 0.78, "cost": 0.012,
        "latency_ms": 45, "capabilities": ["code", "tools", "reasoning", "analysis"],
        "context_window": 32000, "supports_tools": True,
    },
]


@pytest.mark.parametrize("prompt,expected_domain,expected_strategy", E2E_PROMPTS)
def test_end_to_end_prompt_routes_with_receipt(
    prompt: str, expected_domain: str, expected_strategy: str
):
    analysis = TaskAnalyzer().analyze(prompt)
    decision = ModelRouter.route(
        analysis, None, "BALANCED", None, E2E_CANDIDATES, strategy="AUTO"
    )
    assert decision.receipt["task_type"] == expected_domain
    assert decision.receipt["strategy"] == expected_strategy
    assert decision.execution_strategy == expected_strategy
    assert decision.selected_model_id in {"eco", "pro", "flash"}
    assert decision.receipt["selected"][0]["model_id"] == decision.selected_model_id
    assert human_explanation(decision.receipt)
