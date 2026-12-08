"""Q1 Quality: classification ladder, judge hook, disagreement, economics.

All tests are deterministic and use no network or real model calls.
"""

import asyncio

import pytest

from app.services.evaluator import (
    EscalationDecision,
    Evaluator,
    escalate_to_stronger,
)
from app.services.orchestration import AgentOrchestrator, AgentTask, CapExceeded
from app.services.validation import (
    CheckEvidence,
    QualityValidator,
    VerificationStatus,
    VerifiedResult,
    classify_result,
)

JSON_CRITERIA = "Return JSON with status ok"
OPEN_CRITERIA = "Give a short thoughtful summary"
VALID_JSON = '{"ok": true}'


class _RecordingUsage:
    def __init__(self):
        self.rows = []

    def record_usage(self, **kwargs):
        self.rows.append(kwargs)
        return kwargs


def _chat(task, model_id, messages):
    return {
        "content": VALID_JSON,
        "model": model_id,
        "is_mock": True,
        "input_tokens": 10,
        "output_tokens": 5,
        "cost_usd": 0.001,
    }


# --------------------------------------------------------------------------- #
# 1. Classification ladder (deterministic checks are primary)
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_classification_ladder_verified_by_objective_check():
    result = classify_result(VALID_JSON, JSON_CRITERIA)
    assert result.status is VerificationStatus.VERIFIED
    assert result.objective_signals >= 1
    assert result.passed is True
    assert any(
        e.check == "structured_output" and e.source == "deterministic" and e.passed
        for e in result.evidence
    )
    assert any("structured_output" in reason for reason in result.reasons)


@pytest.mark.mock
def test_classification_open_ended_capped_at_partially_verified():
    result = classify_result("A concise thoughtful summary of the topic.", OPEN_CRITERIA)
    assert result.open_ended is True
    assert result.status is VerificationStatus.PARTIALLY_VERIFIED
    assert result.status is not VerificationStatus.VERIFIED
    assert result.objective_signals == 0
    # The self-check passes, but by itself it can never reach VERIFIED.
    assert any(
        e.check == "deliverable_completeness" and e.source == "self" and e.passed
        for e in result.evidence
    )


@pytest.mark.mock
def test_classification_unverified_without_any_signal():
    result = classify_result(
        "some text",
        OPEN_CRITERIA,
        open_ended=False,
        check_results={"deliverable_completeness": []},
    )
    assert result.status is VerificationStatus.UNVERIFIED
    assert result.passed is False
    assert result.reasons


@pytest.mark.mock
def test_classification_failed_malformed_json_has_reasons():
    result = classify_result("{not json", JSON_CRITERIA)
    assert result.status is VerificationStatus.FAILED
    assert result.malformed is True
    assert any("invalid JSON" in reason for reason in result.reasons)


@pytest.mark.mock
def test_classification_failed_empty_output_has_reasons():
    result = classify_result(None, OPEN_CRITERIA)
    assert result.status is VerificationStatus.FAILED
    assert result.malformed is True
    assert any("output is empty" in reason for reason in result.reasons)


@pytest.mark.mock
def test_validation_result_exposes_verification_without_breaking_legacy_keys():
    result = QualityValidator.validate(VALID_JSON, JSON_CRITERIA)
    assert result["passed"] is True
    assert result.passed is True
    assert result["suggested_action"] in {"retry", "escalate", "fail"}
    assert result["status"] == "VERIFIED"
    assert result.report.verification.status is VerificationStatus.VERIFIED
    assert result["verification"]["status"] == "VERIFIED"


@pytest.mark.mock
def test_validation_action_ladder_is_preserved():
    bad = "{bad json"
    assert QualityValidator.validate(bad, JSON_CRITERIA, attempt=0).suggested_action == "retry"
    assert QualityValidator.validate(bad, JSON_CRITERIA, attempt=1).suggested_action == "escalate"
    assert QualityValidator.validate(bad, JSON_CRITERIA, attempt=2).suggested_action == "fail"


# --------------------------------------------------------------------------- #
# 2. Judge hook: callable-only, cost, confidence, disagreement
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_judge_hook_default_none_is_deterministic_only():
    evaluation = asyncio.run(Evaluator().evaluate(VALID_JSON, JSON_CRITERIA))
    assert evaluation.judge_used is False
    assert evaluation.disagreement is False
    assert evaluation.status is VerificationStatus.VERIFIED
    assert evaluation.usage_breakdown["deterministic_cost_usd"] == 0.0
    assert evaluation.usage_breakdown["judge_cost_usd"] == 0.0
    assert evaluation.usage_breakdown["total_cost_usd"] == 0.0


@pytest.mark.mock
def test_judge_confidence_alone_cannot_verify():
    evaluation = asyncio.run(
        Evaluator().evaluate(
            "A concise thoughtful summary.",
            OPEN_CRITERIA,
            judge_fn=lambda output: {"confidence": 0.99},
        )
    )
    assert evaluation.judge_used is True
    assert evaluation.judge.abstained is True
    assert evaluation.status is not VerificationStatus.VERIFIED
    assert evaluation.status is VerificationStatus.PARTIALLY_VERIFIED


@pytest.mark.mock
def test_judge_pass_without_objective_signal_cannot_verify_and_cost_is_tracked():
    def judge(output, criteria):
        return {
            "verdict": True,
            "confidence": 1.0,
            "usage": {"cost_usd": 0.02, "input_tokens": 8, "output_tokens": 4},
        }

    evaluation = asyncio.run(
        Evaluator().evaluate("A concise thoughtful summary.", OPEN_CRITERIA, judge_fn=judge)
    )
    assert evaluation.status is VerificationStatus.PARTIALLY_VERIFIED
    assert any(e.source == "judge" for e in evaluation.verification.evidence)
    usage = evaluation.usage_breakdown
    assert usage["judge_cost_usd"] == pytest.approx(0.02)
    assert usage["total_cost_usd"] == pytest.approx(0.02)
    assert usage["deterministic_cost_usd"] == 0.0
    assert usage["judge_input_tokens"] == 8
    assert usage["judge_output_tokens"] == 4


@pytest.mark.mock
def test_judge_plus_objective_deterministic_signal_can_verify():
    evaluation = asyncio.run(
        Evaluator().evaluate(
            VALID_JSON,
            JSON_CRITERIA,
            judge_fn=lambda output: {"verdict": True, "confidence": 0.7},
        )
    )
    assert evaluation.judge_used is True
    assert evaluation.disagreement is False
    assert evaluation.status is VerificationStatus.VERIFIED


@pytest.mark.mock
def test_disagreement_flag_set_when_worker_claim_and_judge_conflict():
    evaluation = asyncio.run(
        Evaluator().evaluate(
            VALID_JSON,
            JSON_CRITERIA,
            worker_claim=True,
            judge_fn=lambda output: {"verdict": False, "confidence": 0.9},
        )
    )
    assert evaluation.disagreement is True
    assert evaluation.worker_claim is True
    assert evaluation.judge.verdict is False
    assert evaluation.status is not VerificationStatus.VERIFIED
    assert evaluation.status is VerificationStatus.UNVERIFIED
    assert any("disagreement" in reason for reason in evaluation.reasons)


@pytest.mark.mock
def test_judge_cannot_override_hard_deterministic_failure():
    evaluation = asyncio.run(
        Evaluator().evaluate(
            "{not json",
            JSON_CRITERIA,
            judge_fn=lambda output: {"verdict": True, "confidence": 1.0},
        )
    )
    assert evaluation.status is VerificationStatus.FAILED
    assert evaluation.disagreement is True  # worker failed, judge says pass
    assert evaluation.verification.malformed is True


@pytest.mark.mock
def test_judge_hook_must_be_callable():
    with pytest.raises(TypeError):
        Evaluator("not-callable")
    with pytest.raises(TypeError):
        asyncio.run(Evaluator().evaluate("text", OPEN_CRITERIA, judge_fn="not-callable"))


# --------------------------------------------------------------------------- #
# 3. Escalation economics
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_escalation_decision_has_explicit_math():
    decision = escalate_to_stronger(0.05, 1.0, 0.02)
    assert isinstance(decision, EscalationDecision)
    assert decision.allowed is True
    assert decision.should_escalate is True
    assert decision.net_gain == pytest.approx(0.03)
    assert "net_gain=0.0300" in decision.reason
    assert "expected_gain=0.0500" in decision.reason
    assert "latency_cost=0.0200" in decision.reason
    assert "remaining_budget=1.0000" in decision.reason


@pytest.mark.mock
def test_escalation_budget_exceeded_blocks_and_nonprofitable_blocks():
    broke = escalate_to_stronger(0.05, 0.01, 0.02)
    assert broke.affordable is False
    assert broke.allowed is False
    assert "< latency_cost" in broke.reason

    no_gain = escalate_to_stronger(0.01, 1.0, 0.02)
    assert no_gain.worthwhile is False
    assert no_gain.allowed is False


@pytest.mark.mock
def test_escalation_cap_one_by_default_two_when_validator_demands_and_affordable():
    first = escalate_to_stronger(0.05, 1.0, 0.02, escalations_used=0)
    assert first.allowed is True
    assert first.limit == 1

    second = escalate_to_stronger(0.05, 1.0, 0.02, escalations_used=1)
    assert second.allowed is False  # one escalation per task by default

    demanded = escalate_to_stronger(
        0.05, 1.0, 0.02, escalations_used=1, validator_demands=True
    )
    assert demanded.allowed is True
    assert demanded.limit == 2

    demanded_broke = escalate_to_stronger(
        0.05, 0.005, 0.02, escalations_used=1, validator_demands=True
    )
    assert demanded_broke.limit == 1  # budget does not allow the second one
    assert demanded_broke.allowed is False

    third = escalate_to_stronger(
        0.05, 1.0, 0.02, escalations_used=2, validator_demands=True
    )
    assert third.allowed is False  # absolute cap of two


# --------------------------------------------------------------------------- #
# 4. Orchestration wiring (bounded, no new agents, judge cost accounted)
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_orchestrator_wires_judge_disagreement_and_records_cost():
    usage = _RecordingUsage()

    def judge(output, criteria):
        return {
            "verdict": False,
            "confidence": 0.9,
            "usage": {"cost_usd": 0.002, "input_tokens": 3, "output_tokens": 2},
        }

    orchestrator = AgentOrchestrator(
        _chat,
        validator=QualityValidator.validate,
        judge_fn=judge,
        usage=usage,
    )
    result = asyncio.run(
        orchestrator.dispatch(
            "SINGLE",
            tasks=[AgentTask(id="t1", task=JSON_CRITERIA)],
            budget={"max_cost_usd": 1.0},
        )
    )
    validation = result.runs[0].validation
    assert validation["disagreement"] is True
    assert validation["status"] == "UNVERIFIED"
    assert validation["judge_used"] is True
    assert validation["usage"]["judge_cost_usd"] == pytest.approx(0.002)
    assert any(e["event_type"] == "judge_evaluation" for e in orchestrator.events)
    assert any(row["kind"] == "judge_evaluation" for row in usage.rows)
    assert result.total_cost_usd == pytest.approx(0.003)


@pytest.mark.mock
def test_orchestrator_judge_pass_keeps_completion_with_no_disagreement():
    orchestrator = AgentOrchestrator(
        _chat,
        validator=QualityValidator.validate,
        judge_fn=lambda output: {"verdict": True, "cost_usd": 0.004},
    )
    result = asyncio.run(
        orchestrator.dispatch(
            "SINGLE",
            tasks=[AgentTask(id="t1", task=JSON_CRITERIA)],
            budget={"max_cost_usd": 1.0},
        )
    )
    assert result.status == "COMPLETED"
    assert result.runs[0].validation["disagreement"] is False
    assert result.runs[0].validation["status"] == "VERIFIED"
    assert result.total_cost_usd == pytest.approx(0.005)


@pytest.mark.mock
def test_orchestrator_escalation_blocked_when_budget_cannot_pay():
    orchestrator = AgentOrchestrator(
        _chat,
        validator=lambda output, task: False,
        escalation_callback=lambda task, reason, info: "stronger-model",
        escalation_expected_gain=0.05,
        escalation_latency_cost=0.02,
    )
    result = asyncio.run(
        orchestrator.dispatch(
            "SINGLE",
            tasks=[AgentTask(id="t1", task="do the work")],
            budget={"max_cost_usd": 0.01},
        )
    )
    assert result.status == "FAILED"
    events = [e["event_type"] for e in orchestrator.events]
    assert "escalation_decision" in events
    assert "escalation_blocked" in events
    assert "escalation" not in events
    blocked = next(e for e in orchestrator.events if e["event_type"] == "escalation_blocked")
    assert "latency_cost=0.0200" in blocked["payload"]["decision"]["reason"]


@pytest.mark.mock
def test_orchestrator_records_escalation_decision_when_allowed():
    orchestrator = AgentOrchestrator(
        _chat,
        validator=lambda output, task: False,
        escalation_callback=lambda task, reason, info: "stronger-model",
        escalation_expected_gain=0.05,
        escalation_latency_cost=0.01,
    )
    result = asyncio.run(
        orchestrator.dispatch(
            "SINGLE",
            tasks=[AgentTask(id="t1", task="do the work")],
            budget={"max_cost_usd": 1.0},
        )
    )
    events = [e["event_type"] for e in orchestrator.events]
    assert "escalation_decision" in events
    assert "escalation" in events
    assert "escalation_blocked" not in events
    escalation = next(e for e in orchestrator.events if e["event_type"] == "escalation")
    assert escalation["payload"]["escalations_used"] == 1
    assert result.status == "FAILED"  # escalation never spawns a new agent


@pytest.mark.mock
def test_retry_bound_is_respected_with_or_without_hooks():
    calls = []

    def failing_chat(task, model_id, messages):
        calls.append(1)
        raise RuntimeError("permanent mock failure")

    orchestrator = AgentOrchestrator(failing_chat, max_retries_cap=2)
    result = asyncio.run(
        orchestrator.dispatch(
            "SINGLE", tasks=[AgentTask(id="t1", task="x", max_retries=10)]
        )
    )
    assert len(calls) == 3  # initial attempt + at most 2 retries
    assert result.status == "FAILED"


@pytest.mark.mock
def test_no_judge_hook_means_no_judge_events():
    orchestrator = AgentOrchestrator(_chat, validator=QualityValidator.validate)
    result = asyncio.run(
        orchestrator.dispatch("SINGLE", tasks=[AgentTask(id="t1", task=JSON_CRITERIA)])
    )
    assert result.status == "COMPLETED"
    assert not any(e["event_type"] == "judge_evaluation" for e in orchestrator.events)
    assert not any(e["event_type"].startswith("escalation") for e in orchestrator.events)


@pytest.mark.mock
def test_agent_cap_still_enforced_with_quality_hooks():
    orchestrator = AgentOrchestrator(
        _chat,
        judge_fn=lambda output: True,
        escalation_expected_gain=0.05,
    )
    tasks = [AgentTask(id=f"t{i}", task="x") for i in range(5)]
    with pytest.raises(CapExceeded):
        asyncio.run(
            orchestrator.dispatch(
                "SAME_MODEL_MULTI", tasks=tasks, budget={"max_agents": 3}
            )
        )


@pytest.mark.mock
def test_contract_types_are_available():
    assert VerifiedResult(status=VerificationStatus.VERIFIED).status is VerificationStatus.VERIFIED
    evidence = CheckEvidence(check="x", source="judge", passed=True, reasons=["ok"])
    assert evidence.source == "judge"
    with pytest.raises(ValueError):
        CheckEvidence(check="x", source="unknown", passed=True)
