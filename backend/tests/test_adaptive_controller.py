"""Adaptive controller, versioned plans and orchestration hooks (P0.3)."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.services.adaptive_controller import AdaptiveController
from app.services.orchestration import AgentOrchestrator, AgentTask, ExecutionCancelled
from app.services.planner import TaskGraph, apply_revision


def make_plan(*, duplicate: bool = False, budget: float = 1.0) -> dict:
    tasks = [
        {
            "id": "t1",
            "description": "first",
            "agent_role": "worker",
            "capabilities": [],
            "dependencies": [],
            "status": "COMPLETED",
        },
        {
            "id": "t2",
            "description": "second",
            "agent_role": "worker",
            "capabilities": [],
            "dependencies": ["t1"],
            "status": "QUEUED",
        },
        {
            "id": "t3",
            "description": "third",
            "agent_role": "reviewer",
            "capabilities": [],
            "dependencies": ["t1"],
            "status": "QUEUED",
        },
    ]
    if duplicate:
        tasks.append(
            {
                "id": "t4",
                "description": "second",
                "agent_role": "worker",
                "capabilities": [],
                "dependencies": ["t1"],
                "status": "QUEUED",
            }
        )
    return {"tasks": tasks, "estimated_budget_usd": budget, "plan_version": 1}


# --------------------------------------------------------------------------- #
# Controller triggers and actions
# --------------------------------------------------------------------------- #


def test_missing_capability_adds_one_task():
    plan = make_plan()
    controller = AdaptiveController(budget_remaining=1.0)
    revision = controller.reassess(
        plan=plan,
        task=plan["tasks"][0],
        observation={"error": "missing capability: image understanding"},
        remaining_budget=0.9,
    )
    assert revision["revision"] == 1
    assert any(change["type"] == "add_task" for change in revision["changes"])
    assert "missing_capability" in revision["reason"]


def test_added_tasks_bounded_by_cap():
    controller = AdaptiveController(max_replans=10, max_added_tasks=2, budget_remaining=1.0)
    total = 0
    for _ in range(5):
        plan = make_plan()
        revision = controller.reassess(
            plan=plan,
            task=plan["tasks"][0],
            observation={"error": "missing capability: vision"},
            remaining_budget=0.9,
        )
        total += sum(1 for change in revision["changes"] if change["type"] == "add_task")
    assert total == 2
    assert controller.added_task_count == 2


def test_completed_task_never_targeted_by_changes():
    plan = make_plan()
    seen: list[str] = []
    controller = AdaptiveController(
        router=lambda task, reason, info: seen.append(str(task.get("id"))) or "backup",
        budget_remaining=1.0,
    )
    revision = controller.reassess(
        plan=plan,
        task=plan["tasks"][0],
        observation={"health": "degraded"},
        remaining_budget=0.9,
    )
    assert all(change.get("detail", {}).get("task_id") != "t1" for change in revision["changes"])
    assert "t1" not in seen
    assert {"t2", "t3"} <= set(seen)


def test_provider_degraded_reroutes_pending_only():
    plan = make_plan()
    seen: list[str] = []
    controller = AdaptiveController(
        router=lambda task, reason, info: seen.append(str(task.get("id"))) or "new-model",
        budget_remaining=1.0,
    )
    revision = controller.reassess(
        plan=plan,
        task=plan["tasks"][0],
        observation={"health": "down"},
        remaining_budget=0.9,
    )
    reroutes = [change for change in revision["changes"] if change["type"] == "reroute"]
    assert {change["detail"]["task_id"] for change in reroutes} == {"t2", "t3"}
    assert all(change["detail"]["model_id"] == "new-model" for change in reroutes)


def test_approval_flag_when_added_cost_exceeds_ten_percent():
    plan = make_plan(budget=1.0)
    controller = AdaptiveController(budget_remaining=1.0)
    revision = controller.reassess(
        plan=plan,
        task=plan["tasks"][0],
        observation={"error": "missing capability: tool", "added_cost_usd": 0.25},
        remaining_budget=0.9,
    )
    assert revision["requires_approval"] is True


def test_validation_fundamental_requires_approval():
    plan = make_plan()
    controller = AdaptiveController(budget_remaining=1.0)
    revision = controller.reassess(
        plan=plan,
        task=plan["tasks"][0],
        observation={
            "validation": {
                "status": "FAILED",
                "hard_checks": ["schema violation"],
                "feedback": "fundamental mismatch",
            }
        },
        remaining_budget=0.9,
    )
    assert "validation_fundamental" in revision["reason"]
    assert revision["requires_approval"] is True


def test_budget_changed_drops_duplicate_pending_tasks():
    plan = make_plan(duplicate=True)
    controller = AdaptiveController(budget_remaining=1.0)
    revision = controller.reassess(
        plan=plan,
        task=plan["tasks"][0],
        observation={"budget_changed": True},
        remaining_budget=0.2,
    )
    drops = [change for change in revision["changes"] if change["type"] == "drop_task"]
    assert any(change["detail"]["task_id"] == "t4" for change in drops)
    assert "budget_changed" in revision["reason"]


def test_unexpected_complexity_adds_task():
    plan = make_plan()
    controller = AdaptiveController(budget_remaining=1.0)
    revision = controller.reassess(
        plan=plan,
        task=plan["tasks"][0],
        observation={"output_tokens": 400, "estimated_output_tokens": 100},
        remaining_budget=0.9,
    )
    assert any(change["type"] == "add_task" for change in revision["changes"])
    assert "unexpected_complexity" in revision["reason"]


def test_new_dependency_updates_deps_validly():
    plan = make_plan()
    controller = AdaptiveController(budget_remaining=1.0)
    revision = controller.reassess(
        plan=plan,
        task=plan["tasks"][0],
        observation={"new_dependency": True, "update_deps": {"t2": ["t1", "t3"]}},
        remaining_budget=0.9,
    )
    updates = [change for change in revision["changes"] if change["type"] == "update_deps"]
    assert len(updates) == 1
    assert updates[0]["detail"]["task_id"] == "t2"
    assert updates[0]["detail"]["dependencies"] == ["t1", "t3"]
    assert revision["requires_approval"] is True


def test_tool_surprise_reroutes_via_router_only():
    plan = make_plan()
    calls: list[str] = []
    controller = AdaptiveController(
        router=lambda task, reason, info: calls.append(reason) or "tool-expert",
        budget_remaining=1.0,
    )
    revision = controller.reassess(
        plan=plan,
        task=plan["tasks"][0],
        observation={"tool_surprise": True},
        remaining_budget=0.9,
    )
    assert "tool_surprise" in revision["reason"]
    assert calls
    assert any(change["type"] == "reroute" for change in revision["changes"])


def test_no_trigger_is_a_noop_revision():
    plan = make_plan()
    controller = AdaptiveController(budget_remaining=1.0)
    revision = controller.reassess(
        plan=plan,
        task=plan["tasks"][0],
        observation={},
        remaining_budget=0.9,
    )
    assert revision["changes"] == []
    assert controller.revision_count == 0


# --------------------------------------------------------------------------- #
# Auditing, caps and thread safety
# --------------------------------------------------------------------------- #


def test_revision_history_attached_to_plan():
    plan = make_plan()
    controller = AdaptiveController(budget_remaining=1.0)
    for _ in range(2):
        controller.reassess(
            plan=plan,
            task=plan["tasks"][0],
            observation={"error": "missing capability: x"},
            remaining_budget=0.9,
        )
    assert len(plan["revisions"]) == 2
    assert plan["plan_version"] == 3


def test_revision_counter_increments():
    controller = AdaptiveController(max_added_tasks=10, budget_remaining=1.0)
    numbers = []
    for _ in range(3):
        plan = make_plan()
        revision = controller.reassess(
            plan=plan,
            task=plan["tasks"][0],
            observation={"error": "missing capability: x"},
            remaining_budget=0.9,
        )
        numbers.append(revision["revision"])
    assert numbers == [1, 2, 3]
    assert controller.revision_count == 3


def test_concurrent_reassess_is_thread_safe():
    controller = AdaptiveController(max_replans=50, max_added_tasks=50, budget_remaining=1.0)
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [
            pool.submit(
                controller.reassess,
                plan=make_plan(),
                task=make_plan()["tasks"][0],
                observation={"error": "missing capability: x"},
                remaining_budget=0.9,
            )
            for _ in range(20)
        ]
        results = [future.result() for future in futures]
    numbers = sorted(result["revision"] for result in results if result["changes"])
    assert numbers == list(range(1, 21))
    assert controller.revision_count == 20


def test_max_replans_cap_blocks_further_revisions():
    controller = AdaptiveController(max_replans=1, budget_remaining=1.0)
    first = controller.reassess(
        plan=make_plan(),
        task=make_plan()["tasks"][0],
        observation={"error": "missing capability: x"},
        remaining_budget=0.9,
    )
    second = controller.reassess(
        plan=make_plan(),
        task=make_plan()["tasks"][0],
        observation={"error": "missing capability: x"},
        remaining_budget=0.9,
    )
    assert first["changes"]
    assert second["changes"] == []
    assert "cap" in second["reason"]


# --------------------------------------------------------------------------- #
# Versioned planner
# --------------------------------------------------------------------------- #


def test_apply_revision_increments_version_and_records_history():
    plan = make_plan()
    revision = {
        "revision": 1,
        "changes": [
            {
                "type": "add_task",
                "detail": {
                    "task": {
                        "id": "t5",
                        "description": "adaptive",
                        "agent_role": "worker",
                        "dependencies": ["t1"],
                        "expected_output": "done",
                        "budget": 0.01,
                        "timeout_s": 60,
                    }
                },
            }
        ],
        "requires_approval": False,
        "reason": "test",
    }
    updated = apply_revision(plan, revision)
    assert isinstance(updated, TaskGraph)
    assert updated.plan_version == 2
    assert len(updated.revisions) == 1
    assert {task.id for task in updated.tasks} == {"t1", "t2", "t3", "t5"}


def test_apply_revision_rejects_mutation_of_completed_task():
    plan = make_plan()
    revision = {
        "changes": [{"type": "update_deps", "detail": {"task_id": "t1", "dependencies": []}}]
    }
    with pytest.raises(ValueError, match="terminal task"):
        apply_revision(plan, revision)


def test_apply_revision_rejects_cycle():
    plan = make_plan()
    # t3 already depends on t1; making t2 depend on t3 while t3 depends on t2
    # via a second update would create a cycle.
    plan["tasks"][2]["dependencies"] = ["t2"]
    revision = {
        "changes": [
            {"type": "update_deps", "detail": {"task_id": "t2", "dependencies": ["t3"]}}
        ]
    }
    with pytest.raises(ValueError, match="cycle"):
        apply_revision(plan, revision)


# --------------------------------------------------------------------------- #
# Orchestration hooks
# --------------------------------------------------------------------------- #


def _chat_ok(task, model_id, messages):
    return {"content": "ok", "input_tokens": 10, "output_tokens": 5}


def test_orchestration_adaptive_false_preserves_behavior():
    orchestrator = AgentOrchestrator(
        _chat_ok, adaptive_controller=AdaptiveController(budget_remaining=10.0)
    )
    result = asyncio.run(
        orchestrator.dispatch(
            "SAME_MODEL_MULTI",
            tasks=[AgentTask(id="t1", task="one"), AgentTask(id="t2", task="two")],
        )
    )
    assert result.status == "COMPLETED"
    triggers = {"plan_revision", "task_reassigned", "approval_required"}
    assert not any(event["event_type"] in triggers for event in orchestrator.events)


def test_orchestration_adaptive_true_emits_revision_and_reassignment():
    router_calls: list[str] = []

    def router(task, reason, info):
        router_calls.append(str(task.get("id")))
        return "backup-model"

    orchestrator = AgentOrchestrator(
        _chat_ok,
        adaptive_controller=AdaptiveController(router=router, budget_remaining=10.0),
    )
    asyncio.run(
        orchestrator.dispatch(
            "SAME_MODEL_MULTI",
            tasks=[
                AgentTask(id="t1", task="one"),
                AgentTask(id="t2", task="two", depends_on=["t1"]),
            ],
            adaptive=True,
            context={"provider_health": "degraded"},
        )
    )
    events = [event["event_type"] for event in orchestrator.events]
    assert "plan_revision" in events
    assert "task_reassigned" in events
    assert router_calls == ["t2"]


def test_orchestration_adaptive_respects_agent_cap():
    def chat_fail(task, model_id, messages):
        raise RuntimeError("missing capability: vision")

    orchestrator = AgentOrchestrator(
        chat_fail,
        adaptive_controller=AdaptiveController(budget_remaining=10.0),
        max_agents=1,
    )
    result = asyncio.run(
        orchestrator.dispatch(
            "SINGLE",
            tasks=[AgentTask(id="t1", task="one", max_retries=0)],
            adaptive=True,
        )
    )
    assert result.status == "FAILED"
    # The controller may propose an added task, but the orchestrator's hard
    # agent cap prevents it from ever entering the run.
    assert all(not run.task_id.startswith("adaptive_") for run in result.runs)
    assert len(result.runs) == 1


def test_orchestration_adaptive_aborts_when_cancelled():
    orchestrator = AgentOrchestrator(
        _chat_ok, adaptive_controller=AdaptiveController(budget_remaining=10.0)
    )
    cancelled = asyncio.Event()
    cancelled.set()
    with pytest.raises(ExecutionCancelled):
        asyncio.run(
            orchestrator.dispatch(
                "SAME_MODEL_MULTI",
                tasks=[AgentTask(id="t1", task="one")],
                adaptive=True,
                cancel_event=cancelled,
            )
        )
    assert not any(event["event_type"] == "plan_revision" for event in orchestrator.events)
