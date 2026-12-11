"""Real inter-agent handoff, conditional execution and bounded replanning.

All chat calls are canned and deterministic: no provider, network or DB is used.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from app.services.analyzer import TaskAnalyzer
from app.services.orchestration import (
    AgentOrchestrator,
    AgentTask,
    TRUNCATION_MARKER,
    UPSTREAM_OUTPUT_CHARS,
)
from app.services.planner import ExecutionPlanner


def _run(tasks, chat_fn, *, mode="SAME_MODEL_MULTI", **kwargs):
    orchestrator = AgentOrchestrator(chat_fn, **kwargs)
    result = asyncio.run(orchestrator.dispatch(mode, tasks=tasks))
    return orchestrator, result


def _handoff(messages: list[dict]) -> dict:
    content = next(
        message["content"] for message in messages
        if message.get("role") == "user"
        and str(message.get("content", "")).startswith("HANDOFF")
    )
    start = content.index("{")
    end = content.rindex("}") + 1
    return json.loads(content[start:end]), content


def _upstream(messages: list[dict]) -> dict[str, str]:
    return _handoff(messages)[0]["upstream_outputs"]


# --------------------------------------------------------------------------- #
# 1. Handoff / dependency isolation
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_dependency_output_is_visible_only_to_its_dependent():
    seen: dict[str, list[dict]] = {}

    def chat(task, model_id, messages):
        seen[task.id] = list(messages)
        return {"content": f"REAL OUTPUT {task.id}", "input_tokens": 1, "output_tokens": 1}

    orchestrator, result = _run(
        [
            AgentTask(id="t1", task="produce"),
            AgentTask(id="t2", task="consume", depends_on=["t1"]),
            AgentTask(id="t3", task="independent"),
        ],
        chat,
    )
    assert result.status == "COMPLETED"
    assert any("REAL OUTPUT t1" in text for text in _upstream(seen["t2"]).values())
    assert not any("REAL OUTPUT t1" in text for text in _upstream(seen["t3"]).values())
    assert _upstream(seen["t1"]) == {}
    assert any("upstream_outputs" in message["content"] for message in seen["t2"])
    assert any(e["event_type"] == "task_completed" for e in orchestrator.events)


@pytest.mark.mock
def test_parallel_peers_do_not_see_each_other_but_declared_dep_is_shared():
    seen: dict[str, list[dict]] = {}

    def chat(task, model_id, messages):
        seen[task.id] = list(messages)
        return {"content": f"PAYLOAD:{task.id}", "input_tokens": 1, "output_tokens": 1}

    _run(
        [
            AgentTask(id="peer_a", task="a"),
            AgentTask(id="peer_b", task="b"),
            AgentTask(id="joiner", task="join", depends_on=["peer_a", "peer_b"]),
        ],
        chat,
    )
    for peer in ("peer_a", "peer_b"):
        assert "PAYLOAD:" not in " ".join(_upstream(seen[peer]).values())
    joined = " ".join(_upstream(seen["joiner"]).values())
    assert "PAYLOAD:peer_a" in joined and "PAYLOAD:peer_b" in joined


@pytest.mark.mock
def test_upstream_truncation_marker_is_explicit_in_the_prompt():
    seen: dict[str, list[dict]] = {}

    def chat(task, model_id, messages):
        seen[task.id] = list(messages)
        text = "X" * (UPSTREAM_OUTPUT_CHARS + 500) if task.id == "producer" else "ok"
        return {"content": text, "input_tokens": 1, "output_tokens": 1}

    _run(
        [AgentTask(id="producer", task="p"), AgentTask(id="consumer", task="c", depends_on=["producer"])],
        chat,
    )
    handoff, content = _handoff(seen["consumer"])
    assert TRUNCATION_MARKER in content
    value = next(iter(handoff["upstream_outputs"].values()))
    assert value.endswith(TRUNCATION_MARKER)
    assert len(value) == UPSTREAM_OUTPUT_CHARS + len(TRUNCATION_MARKER)


@pytest.mark.mock
def test_shared_artifacts_summary_is_included_in_every_handoff():
    seen: dict[str, list[dict]] = {}

    def chat(task, model_id, messages):
        seen[task.id] = list(messages)
        return {"content": f"artifact-of-{task.id}", "input_tokens": 1, "output_tokens": 1}

    _run(
        [AgentTask(id="t1", task="a"), AgentTask(id="t2", task="b", depends_on=["t1"])],
        chat,
    )
    handoff, _ = _handoff(seen["t2"])
    assert "shared_artifacts" in handoff
    assert handoff["shared_artifacts"]["count"] >= 1
    assert any(key.startswith("task:") for key in handoff["shared_artifacts"]["keys"])


@pytest.mark.mock
@pytest.mark.parametrize("role", ["reviewer", "validator"])
def test_reviewer_and_validator_get_upstream_with_explicit_check_instruction(role):
    seen: dict[str, list[dict]] = {}

    def chat(task, model_id, messages):
        seen[task.id] = list(messages)
        return {"content": "DELIVERABLE v1", "input_tokens": 1, "output_tokens": 1}

    _run(
        [
            AgentTask(id="writer", task="write"),
            AgentTask(id="checker", role=role, task="check", depends_on=["writer"]),
        ],
        chat,
    )
    _, content = _handoff(seen["checker"])
    assert "REVIEWER INSTRUCTION" in content
    assert "cross-check the upstream_outputs" in content
    assert "DELIVERABLE v1" in " ".join(_upstream(seen["checker"]).values())


# --------------------------------------------------------------------------- #
# 2. Conditional execution and planner support
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_conditional_skip_on_failed_dependency_emits_event_and_continues():
    calls: list[str] = []

    def chat(task, model_id, messages):
        calls.append(task.id)
        if task.id == "t1":
            raise RuntimeError("provider failed")
        return {"content": "ok", "input_tokens": 1, "output_tokens": 1}

    orchestrator, result = _run(
        [
            AgentTask(id="t1", task="fail"),
            AgentTask(id="t2", task="conditional", depends_on=["t1"], when="t1.status == completed"),
            AgentTask(id="t3", task="unrelated"),
        ],
        chat,
    )
    assert "t2" not in calls
    t2 = next(run for run in result.runs if run.task_id == "t2")
    assert t2.state.value == "SKIPPED"
    skipped = [
        payload for kind, payload in _event_types(orchestrator)
        if kind == "task_skipped" and payload.get("task_id") == "t2"
    ]
    assert skipped and "t1.status == completed" in skipped[0]["reason"]
    assert result.status == "FAILED"  # t1 really failed; the graph kept going
    assert any(run.task_id == "t3" and run.state.value == "COMPLETED" for run in result.runs)


def _event_types(orchestrator):
    return [(e["event_type"], e["payload"]) for e in orchestrator.events]


@pytest.mark.mock
def test_conditional_skip_on_validated_false_and_true_branch_runs():
    def always_false(output, task):
        return "budget cap exceeded"  # non-retryable: no plan revision noise

    orchestrator = AgentOrchestrator(lambda task, model, messages: {"content": "x"}, validator=always_false)
    result = asyncio.run(
        orchestrator.dispatch(
            "SAME_MODEL_MULTI",
            tasks=[
                AgentTask(id="t1", task="a"),
                AgentTask(id="skip_if_false", task="s", depends_on=["t1"], when="t1.validated == true"),
                AgentTask(id="run_if_false", task="r", depends_on=["t1"], when="t1.validated == false"),
            ],
        )
    )
    states = {run.task_id: run.state.value for run in result.runs}
    assert states["skip_if_false"] == "SKIPPED"
    assert states["run_if_false"] != "SKIPPED"
    reasons = [e["payload"]["reason"] for e in orchestrator.events if e["event_type"] == "task_skipped"]
    assert any("t1.validated == true" in reason for reason in reasons)


@pytest.mark.mock
def test_when_field_is_additive_through_coercion_and_dump():
    original = AgentTask(id="t1", task="x", when="dep.status == failed")
    assert AgentTask.coerce(original) is original
    coerced = AgentTask.coerce({"id": "t2", "task": "y", "when": "dep.validated == false"})
    assert coerced.when == "dep.validated == false"
    dumped = original.to_dict()
    assert dumped["when"] == "dep.status == failed"
    assert AgentTask.coerce({"id": "t3", "task": "z", "when": ""}).when is None


@pytest.mark.mock
def test_planner_can_emit_a_conditional_verify_task():
    analysis = TaskAnalyzer().analyze(
        "Analyze the supplied requirements, implement the deliverable, and then validate "
        "the result with clear acceptance criteria and a short summary.",
        {},
    )
    graph = ExecutionPlanner.plan(analysis, conditional_verify=True)
    verify = graph.get("t4")
    assert verify.when == "t2.validated == false"
    assert set(verify.dependencies) == {"t2", "t3"}
    assert graph.validate_dag() is None
    assert graph.metadata["conditional_verify"] is True
    plain = ExecutionPlanner.plan(analysis)
    assert [task.id for task in plain.tasks] == ["t1", "t2", "t3"]


# --------------------------------------------------------------------------- #
# 3. Bounded plan revisions / partial results
# --------------------------------------------------------------------------- #


@pytest.mark.mock
def test_replan_is_limited_to_one_per_task_and_three_per_run():
    orchestrator = AgentOrchestrator(lambda *args: {"content": "x"})
    tasks = [AgentTask(id=f"t{i}", task="x") for i in range(4)]
    revisions = [orchestrator.replan(task, "validation failed") for task in tasks]
    assert [task.id for task in revisions if task] == [
        "t0_remediation", "t1_remediation", "t2_remediation",
    ]
    assert revisions[3] is None
    assert orchestrator.replan(tasks[0], "validation failed") is None
    assert all(e["event_type"] == "replan_blocked" for e in orchestrator.events[-2:])


@pytest.mark.mock
def test_replan_rejects_non_retryable_failure():
    orchestrator = AgentOrchestrator(lambda *args: {"content": "x"})
    task = AgentTask(id="t1", task="x")
    assert orchestrator.replan(task, "budget cap exceeded") is None
    assert orchestrator.replan(task, "cancelled by user") is None
    assert not any(e["event_type"] == "plan_revision" for e in orchestrator.events)


@pytest.mark.mock
def test_replan_during_run_is_bounded_and_never_recurses():
    calls: list[str] = []

    def chat(task, model_id, messages):
        calls.append(task.id)
        return {"content": "bad output", "input_tokens": 1, "output_tokens": 1}

    orchestrator = AgentOrchestrator(
        chat, validator=lambda output, task: "validation failed"
    )
    result = asyncio.run(
        orchestrator.dispatch(
            "SAME_MODEL_MULTI",
            tasks=[AgentTask(id=f"t{i}", task="x", max_retries=0) for i in range(4)],
        )
    )
    revisions = [e for e in orchestrator.events if e["event_type"] == "plan_revision"]
    assert len(revisions) == 3
    assert len(result.runs) == 7  # 4 originals + 3 remediations, nothing more
    assert len(calls) == 7
    assert len(result.metadata["revisions"]) == 3
    assert result.status == "FAILED"


@pytest.mark.mock
def test_partial_outputs_and_artifacts_survive_terminal_failure():
    def chat(task, model_id, messages):
        if task.id == "broken":
            return {"content": "HALF FINISHED DELIVERABLE", "input_tokens": 1, "output_tokens": 1}
        return {"content": f"GOOD-{task.id}", "input_tokens": 1, "output_tokens": 1}

    orchestrator = AgentOrchestrator(
        chat,
        validator=lambda output, task: (
            "budget cap exceeded" if task.id == "broken" else True
        ),
    )
    result = asyncio.run(
        orchestrator.dispatch(
            "SAME_MODEL_MULTI",
            tasks=[
                AgentTask(id="first", task="a", max_retries=0),
                AgentTask(id="broken", task="b", depends_on=["first"], max_retries=0),
                AgentTask(id="third", task="c", max_retries=0),
            ],
        )
    )
    assert result.status == "FAILED"
    assert result.outputs == {"first": "GOOD-first", "third": "GOOD-third"}
    assert result.partial_outputs["broken"] == "HALF FINISHED DELIVERABLE"
    assert result.partial_outputs["first"] == "GOOD-first"
    assert result.artifacts["task:first"] == "GOOD-first"
    assert result.artifacts["partial:broken"] == "HALF FINISHED DELIVERABLE"
    assert result.to_dict()["partial_outputs"] == result.partial_outputs
