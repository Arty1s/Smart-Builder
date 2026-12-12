"""Graph-aware estimation and estimate-driven strategy selection (P0.2).

All numbers are computed from an explicit fixture; no provider, network or DB
is used. Assumptions are asserted to carry a "prior" label whenever an input
is unmeasured.
"""

from __future__ import annotations

import pytest

from app.services.estimation import estimate_mode
from app.services.strategy import select_strategy
from app.services.task_profile import TaskProfile


PRICED_CANDIDATES = [
    {
        "model_id": "primary",
        "quality": 0.80,
        "bench_score": 0.80,
        "input_price": 2.0,
        "output_price": 8.0,
        "input_tokens": 1000,
        "output_tokens": 500,
        "p50_ms": 120,
        "p95_ms": 200,
    },
    {
        "model_id": "secondary",
        "quality": 0.70,
        "bench_score": 0.70,
        "input_price": 1.0,
        "output_price": 4.0,
        "input_tokens": 1000,
        "output_tokens": 500,
        "p50_ms": 90,
        "p95_ms": 150,
    },
]

PROFILE = {
    "needs_validation": True,
    "primary_domain": "software",
    "secondary_domains": ["data"],
    "complexity": 4,
}


# --------------------------------------------------------------------------- #
# Critical path
# --------------------------------------------------------------------------- #


def test_parallel_branches_use_max_not_sum():
    tasks = [
        {"id": "a", "agent_role": "worker", "latency_ms": 10_000},
        {"id": "b", "agent_role": "worker", "latency_ms": 10_000},
    ]
    est = estimate_mode(
        "SAME_MODEL_MULTI", profile=PROFILE, candidates=PRICED_CANDIDATES, plan_tasks=tasks
    )
    assert est.critical_path_s == pytest.approx(10.0)
    assert est.expected_latency_s == pytest.approx(10.0)


def test_sequential_chain_sums_latency():
    tasks = [
        {"id": "a", "agent_role": "worker", "latency_ms": 10_000},
        {"id": "b", "agent_role": "worker", "latency_ms": 10_000, "dependencies": ["a"]},
    ]
    est = estimate_mode(
        "SAME_MODEL_MULTI", profile=PROFILE, candidates=PRICED_CANDIDATES, plan_tasks=tasks
    )
    assert est.critical_path_s == pytest.approx(20.0)


def test_mixed_dag_longest_path_with_reviewer_validation():
    tasks = [
        {"id": "a", "agent_role": "worker", "latency_ms": 5_000},
        {"id": "b", "agent_role": "worker", "latency_ms": 8_000},
        {"id": "c", "agent_role": "worker", "latency_ms": 2_000, "dependencies": ["a", "b"]},
        {"id": "d", "agent_role": "reviewer", "latency_ms": 4_000, "dependencies": ["c"]},
    ]
    est = estimate_mode(
        "MULTI_MODEL_MULTI", profile=PROFILE, candidates=PRICED_CANDIDATES, plan_tasks=tasks
    )
    # max(5, 8) + 2 + reviewer(4 + 25% validation) = 15
    assert est.critical_path_s == pytest.approx(15.0)


def test_critical_path_ignores_unknown_dependencies():
    tasks = [
        {"id": "a", "agent_role": "worker", "latency_ms": 1_000, "dependencies": ["ghost"]},
    ]
    est = estimate_mode(
        "SINGLE", profile=PROFILE, candidates=PRICED_CANDIDATES, plan_tasks=tasks
    )
    assert est.critical_path_s == pytest.approx(1.0)
    assert any("prior" in note.lower() for note in est.assumptions)


# --------------------------------------------------------------------------- #
# Cost
# --------------------------------------------------------------------------- #


def test_unknown_price_propagates_none_not_zero():
    est = estimate_mode(
        "SINGLE",
        profile=PROFILE,
        candidates=[{"model_id": "mystery", "quality": 0.6}],
    )
    assert est.expected_cost is None
    assert any("pricing unknown" in note.lower() for note in est.assumptions)

    explicitly_unknown = estimate_mode(
        "SINGLE",
        profile=PROFILE,
        candidates=[{"model_id": "mystery", "input_price": None, "output_price": None}],
    )
    assert explicitly_unknown.expected_cost is None


def test_retry_factor_raises_cost():
    history = {"primary": {"success_rate": 0.5}}
    without = estimate_mode("SINGLE", profile=PROFILE, candidates=PRICED_CANDIDATES)
    with_history = estimate_mode(
        "SINGLE", profile=PROFILE, candidates=PRICED_CANDIDATES, history=history
    )
    assert with_history.components["retry_factor"] == pytest.approx(2.0)
    assert with_history.expected_cost == pytest.approx(
        2.0 * without.components["worker_cost"], rel=0.01
    )


def test_retry_factor_is_capped_at_three():
    est = estimate_mode(
        "SINGLE",
        profile=PROFILE,
        candidates=PRICED_CANDIDATES,
        history={"primary": {"success_rate": 0.01}},
    )
    assert est.components["retry_factor"] <= 3.0


def test_role_context_multipliers_are_explicit():
    est = estimate_mode("MULTI_MODEL_MULTI", profile=PROFILE, candidates=PRICED_CANDIDATES)
    worker = est.components["worker_cost"]
    assert est.components["planner_cost"] == pytest.approx(0.6 * worker)
    assert est.components["reviewer_cost"] == pytest.approx(1.3 * worker)


def test_validation_and_planning_cost_ratios():
    est = estimate_mode("SAME_MODEL_MULTI", profile=PROFILE, candidates=PRICED_CANDIDATES)
    worker = est.components["worker_cost"]
    assert est.components["validation_cost"] == pytest.approx(0.25 * worker)
    assert est.components["planning_cost"] == pytest.approx(0.30 * worker)


def test_cost_formula_uses_candidate_pricing():
    est = estimate_mode("SINGLE", profile=PROFILE, candidates=PRICED_CANDIDATES)
    expected = (1000 * 2.0 + 500 * 8.0) / 1_000_000 * est.components["retry_factor"]
    assert est.expected_cost == pytest.approx(round(expected, 6), abs=1e-6)


# --------------------------------------------------------------------------- #
# Success / quality / assumptions
# --------------------------------------------------------------------------- #


def test_success_probability_diminishing_returns_and_caps():
    single = estimate_mode("SINGLE", profile=PROFILE, candidates=PRICED_CANDIDATES)
    same = estimate_mode("SAME_MODEL_MULTI", profile=PROFILE, candidates=PRICED_CANDIDATES)
    multi = estimate_mode("MULTI_MODEL_MULTI", profile=PROFILE, candidates=PRICED_CANDIDATES)
    assert single.success_probability < same.success_probability < multi.success_probability
    assert same.success_probability <= 0.97
    assert multi.success_probability <= 0.98


def test_success_probability_uses_observed_history():
    est = estimate_mode(
        "SINGLE",
        profile=PROFILE,
        candidates=PRICED_CANDIDATES,
        history={"primary": {"success_rate": 0.5}},
    )
    assert est.success_probability == pytest.approx(0.5)


def test_quality_gain_requires_validation_and_two_domains():
    plain = {"needs_validation": False, "primary_domain": "software"}
    for mode, expected in (
        ("SINGLE", 0.80),
        ("SAME_MODEL_MULTI", 0.80),
        ("MULTI_MODEL_MULTI", 0.80),
    ):
        est = estimate_mode(mode, profile=plain, candidates=PRICED_CANDIDATES)
        assert est.expected_quality == pytest.approx(expected)


def test_quality_is_capped_at_098():
    candidates = [dict(PRICED_CANDIDATES[0], quality=0.95, bench_score=0.95)]
    est = estimate_mode("MULTI_MODEL_MULTI", profile=PROFILE, candidates=candidates)
    assert est.expected_quality == pytest.approx(0.98)


def test_assumptions_include_prior_when_unmeasured():
    est = estimate_mode(
        "SINGLE", profile={"needs_validation": False}, candidates=[{"model_id": "x"}]
    )
    assert est.assumptions
    assert any("prior" in note.lower() for note in est.assumptions)


def test_depth_prior_without_plan_tasks_is_labelled():
    latencies = []
    for mode in ("SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI"):
        est = estimate_mode(mode, profile=PROFILE, candidates=PRICED_CANDIDATES)
        latencies.append(est.expected_latency_s)
        assert any("prior depth" in note for note in est.assumptions)
    assert latencies == pytest.approx([0.2, 0.4, 0.6])


def test_estimates_are_deterministic():
    first = estimate_mode("MULTI_MODEL_MULTI", profile=PROFILE, candidates=PRICED_CANDIDATES)
    second = estimate_mode("MULTI_MODEL_MULTI", profile=PROFILE, candidates=PRICED_CANDIDATES)
    assert first.to_dict() == second.to_dict()


# --------------------------------------------------------------------------- #
# Worked table + strategy selection
# --------------------------------------------------------------------------- #


def test_worked_estimate_table_three_modes(capsys):
    rows = []
    for mode in ("SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI"):
        est = estimate_mode(mode, profile=PROFILE, candidates=PRICED_CANDIDATES)
        rows.append(
            {
                "mode": mode,
                "cost": est.expected_cost,
                "latency_s": est.expected_latency_s,
                "quality": est.expected_quality,
                "success": est.success_probability,
            }
        )
    header = f"{'mode':<18}{'cost$':>10}{'lat_s':>8}{'quality':>9}{'success':>9}"
    lines = [header] + [
        f"{row['mode']:<18}{row['cost']:>10.6f}{row['latency_s']:>8.2f}"
        f"{row['quality']:>9.2f}{row['success']:>9.4f}"
        for row in rows
    ]
    print("\nWorked estimate table (fixture: 1000 in / 500 out tokens, $2/$8 per 1M):")
    print("\n".join(lines))
    out = capsys.readouterr().out
    assert "Worked estimate table" in out

    assert [row["cost"] for row in rows] == pytest.approx([0.007059, 0.031412, 0.027882])
    assert [row["latency_s"] for row in rows] == pytest.approx([0.2, 0.4, 0.6])
    assert [row["quality"] for row in rows] == pytest.approx([0.80, 0.88, 0.92])
    assert [row["success"] for row in rows] == pytest.approx([0.85, 0.915098, 0.941905], abs=1e-5)


def _task_profile(**overrides):
    data = {
        "intent": "test task",
        "primary_domain": "software",
        "complexity": 3,
        "deliverable": "done",
    }
    data.update(overrides)
    return TaskProfile(**data)


def test_strategy_single_for_simple_task():
    choice = select_strategy(
        _task_profile(complexity=1, needs_validation=False), PRICED_CANDIDATES, "AUTO"
    )
    assert choice.mode == "SINGLE"
    assert choice.expected_cost == pytest.approx(0.007059)


def test_strategy_multi_for_two_domains_with_validation():
    choice = select_strategy(
        _task_profile(
            complexity=4,
            needs_validation=True,
            primary_domain="data",
            secondary_domains=["translation"],
        ),
        PRICED_CANDIDATES,
        "BALANCED",
    )
    assert choice.mode == "MULTI_MODEL_MULTI"


def test_strategy_budget_tight_forces_single():
    choice = select_strategy(
        _task_profile(complexity=4, needs_validation=True),
        PRICED_CANDIDATES,
        "BALANCED",
        budget=0.014,
    )
    assert choice.mode == "SINGLE"
    assert "budget" in choice.rationale.lower()


def test_strategy_choice_exposes_estimate_fields():
    choice = select_strategy(
        _task_profile(complexity=4, needs_validation=True), PRICED_CANDIDATES, "BALANCED"
    )
    assert 0.0 <= choice.success_probability <= 1.0
    assert choice.critical_path_s >= 0.0
    assert choice.components
    assert choice.assumptions
