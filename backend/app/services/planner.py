"""Deterministic execution planning.

The planner turns a :class:`TaskAnalysis` into a small, validated DAG.  Simple
work (complexity <= 2) bypasses decomposition and becomes one task; anything
more involved becomes the canonical three-stage analyze -> execute -> validate
graph.  No LLM call is made.
"""

from __future__ import annotations

import heapq
from collections import defaultdict
from typing import Any, Iterable, Mapping, Sequence

from pydantic import Field, field_validator

try:  # package import (normal application path)
    from .analyzer import ExecutionMode, StrictModel, TaskAnalysis, hybridmethod
except ImportError:  # direct-file import in unit tests
    from analyzer import ExecutionMode, StrictModel, TaskAnalysis, hybridmethod  # type: ignore


class RetryPolicy(StrictModel):
    max_retries: int = Field(default=2, ge=0, le=10)
    backoff: float = Field(default=1.0, ge=0, le=3600)


class Task(StrictModel):
    """One unit of work in the execution graph."""

    id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    capabilities: list[str] = Field(default_factory=list)
    agent_role: str = Field(min_length=1)
    dependencies: list[str] = Field(default_factory=list)
    # Additive, optional predicate consumed by the orchestrator, e.g.
    # "t2.validated == false" or "dep.status == failed". ``None`` means
    # unconditional execution.
    when: str | None = None
    inputs: dict[str, Any] = Field(default_factory=dict)
    expected_output: str = Field(min_length=1)
    acceptance_criteria: list[str] = Field(default_factory=list)
    budget: float = Field(gt=0)
    timeout_s: int = Field(gt=0)
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy)
    # Additive, optional per-task metadata (stage/workflow/handoff hints).
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("dependencies", mode="before")
    @classmethod
    def _normalize_dependencies(cls, v: Any) -> list[str]:
        if v is None:
            return []
        if isinstance(v, str):
            return [v] if v.strip() else []
        return [str(item) for item in v if str(item).strip()]

    @field_validator("when", mode="before")
    @classmethod
    def _normalize_condition(cls, v: Any) -> str | None:
        if v is None:
            return None
        text = str(v).strip()
        return text or None

    @field_validator("acceptance_criteria", mode="before")
    @classmethod
    def _normalize_criteria(cls, v: Any) -> list[str]:
        if v is None:
            return []
        if isinstance(v, str):
            return [v] if v.strip() else []
        return [str(item) for item in v if str(item).strip()]

    def model_dump(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """Add execution-engine aliases to the serialized task payload."""
        data = super().model_dump(*args, **kwargs)
        data.setdefault("role", self.agent_role)
        data.setdefault("task", self.description)
        data.setdefault("depends_on", list(self.dependencies))
        data.setdefault("when", self.when)
        data.setdefault("max_retries", self.retry_policy.max_retries)
        data.setdefault("metadata", dict(self.metadata))
        return data


# Friendly aliases used by other services / tests.
TaskNode = Task
PlannedTask = Task


class TaskGraph(StrictModel):
    tasks: list[Task] = Field(default_factory=list)
    analysis: TaskAnalysis | None = None
    mode: ExecutionMode | None = None
    estimated_budget_usd: float = Field(default=0.0, ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)
    # Additive adaptive-planning state. Defaults preserve every existing caller.
    plan_version: int = Field(default=1, ge=1)
    revisions: list[dict[str, Any]] = Field(default_factory=list)

    # -- DAG operations ---------------------------------------------------- #

    def validate_dag(self) -> None:
        """Raise ``ValueError`` on duplicate ids, unknown deps or cycles."""
        validate_dag(self.tasks)

    def validate(self) -> None:
        """Alias for :meth:`validate_dag`."""
        self.validate_dag()

    def topological_order(self) -> list[str]:
        """Kahn's algorithm with deterministic (input-order) tie-breaking."""
        return topological_order(self.tasks)

    def ordered_tasks(self) -> list[Task]:
        by_id = {task.id: task for task in self.tasks}
        return [by_id[task_id] for task_id in self.topological_order()]

    def get(self, task_id: str) -> Task:
        for task in self.tasks:
            if task.id == task_id:
                return task
        raise KeyError(task_id)


# --------------------------------------------------------------------------- #
# Pure DAG helpers
# --------------------------------------------------------------------------- #


def validate_dag(tasks: Sequence[Task] | Sequence[Mapping[str, Any]]) -> None:
    """Validate ids and dependency references without raising on cycles.

    Cycles are detected by :func:`topological_order`; ``validate_dag`` calls it
    so callers get a single comprehensive check.
    """
    seen: set[str] = set()
    for task in tasks:
        data = task if isinstance(task, Mapping) else task.model_dump()
        task_id = str(data.get("id") or "").strip()
        if not task_id:
            raise ValueError("every task must have a non-empty id")
        if task_id in seen:
            raise ValueError(f"duplicate task id: {task_id!r}")
        seen.add(task_id)
        for dep in data.get("dependencies") or []:
            if str(dep) not in seen and str(dep) != task_id:
                # Forward references are allowed as long as the target exists in
                # the graph; check the full set below.
                pass
    ids = {str((t if isinstance(t, Mapping) else t.model_dump()).get("id")) for t in tasks}
    for task in tasks:
        data = task if isinstance(task, Mapping) else task.model_dump()
        for dep in data.get("dependencies") or []:
            if str(dep) not in ids:
                raise ValueError(
                    f"task {data.get('id')!r} depends on unknown task {dep!r}"
                )
            if str(dep) == str(data.get("id")):
                raise ValueError(f"task {data.get('id')!r} cannot depend on itself")
    topological_order(tasks)


def topological_order(tasks: Sequence[Task] | Sequence[Mapping[str, Any]]) -> list[str]:
    """Return task ids in topological order using Kahn's algorithm.

    Raises ``ValueError`` for duplicate ids, unknown dependencies and cycles.
    Ties are resolved by the original task order for deterministic schedules.
    """
    entries: list[dict[str, Any]] = []
    for task in tasks:
        data = task if isinstance(task, Mapping) else task.model_dump()
        entries.append(data)

    ids: list[str] = [str(entry.get("id") or "").strip() for entry in entries]
    if any(not task_id for task_id in ids):
        raise ValueError("every task must have a non-empty id")
    if len(set(ids)) != len(ids):
        duplicates = sorted({task_id for task_id in ids if ids.count(task_id) > 1})
        raise ValueError(f"duplicate task ids: {duplicates}")

    index = {task_id: i for i, task_id in enumerate(ids)}
    indegree: dict[str, int] = {task_id: 0 for task_id in ids}
    successors: dict[str, list[str]] = defaultdict(list)

    for entry in entries:
        task_id = str(entry.get("id")).strip()
        for dep in entry.get("dependencies") or []:
            dep_id = str(dep).strip()
            if dep_id not in index:
                raise ValueError(
                    f"task {task_id!r} depends on unknown task {dep_id!r}"
                )
            if dep_id == task_id:
                raise ValueError(f"task {task_id!r} cannot depend on itself")
            indegree[task_id] += 1
            successors[dep_id].append(task_id)

    ready: list[tuple[int, str]] = [
        (index[task_id], task_id) for task_id in ids if indegree[task_id] == 0
    ]
    heapq.heapify(ready)
    order: list[str] = []
    while ready:
        _, task_id = heapq.heappop(ready)
        order.append(task_id)
        for child in successors[task_id]:
            indegree[child] -= 1
            if indegree[child] == 0:
                heapq.heappush(ready, (index[child], child))

    if len(order) != len(ids):
        remaining = [task_id for task_id in ids if indegree[task_id] > 0]
        raise ValueError(f"cycle detected in task graph involving: {remaining}")
    return order


# --------------------------------------------------------------------------- #
# Adaptive revision application (additive)
# --------------------------------------------------------------------------- #

#: Terminal task states are immutable: an adaptive revision may never mutate
#: them. ``status`` is optional on task dicts and absent from the Task schema.
TERMINAL_TASK_STATUSES: frozenset[str] = frozenset(
    {
        "completed", "done", "succeeded", "success",
        "failed", "error", "skipped", "cancelled", "canceled",
    }
)

_TASK_FIELDS: frozenset[str] = frozenset(Task.model_fields)


def _task_data(task: Any) -> dict[str, Any]:
    if isinstance(task, Mapping):
        return dict(task)
    if hasattr(task, "model_dump"):
        return dict(task.model_dump())
    return dict(getattr(task, "__dict__", {}))


def _is_terminal(task: Mapping[str, Any]) -> bool:
    return str(task.get("status") or "").strip().lower() in TERMINAL_TASK_STATUSES


def _clean_task_data(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Coerce an adaptive task payload to the strict Task schema."""
    data = {key: value for key, value in raw.items() if key in _TASK_FIELDS and key != "status"}
    data.setdefault("id", "adaptive_task")
    data.setdefault("description", "Adaptive follow-up work")
    data.setdefault("agent_role", "worker")
    data.setdefault("expected_output", "completed adaptive task")
    data.setdefault("budget", 0.01)
    data.setdefault("timeout_s", 120)
    if "dependencies" not in data and "depends_on" in data:
        data["dependencies"] = data["depends_on"]
    return data


def apply_revision(
    graph: TaskGraph | Mapping[str, Any], revision: Mapping[str, Any]
) -> TaskGraph:
    """Return a *new* :class:`TaskGraph` version with ``revision`` applied.

    Supported change types (matching :mod:`adaptive_controller`): ``add_task``,
    ``remove_task``, ``update_deps`` and ``reroute`` (recorded only).  The
    resulting DAG is validated via :func:`validate_dag`; cycles and mutation of
    terminal tasks raise ``ValueError``.  The original graph is never modified.
    """
    if isinstance(graph, TaskGraph):
        base = graph.model_dump()
    elif isinstance(graph, Mapping):
        base = dict(graph)
    else:
        raise TypeError("graph must be a TaskGraph or a mapping")

    tasks: list[dict[str, Any]] = [_task_data(task) for task in (base.get("tasks") or [])]
    by_id = {str(task.get("id")): task for task in tasks}

    raw_changes = revision.get("changes", []) if isinstance(revision, Mapping) else list(revision)
    if isinstance(raw_changes, Mapping):
        raw_changes = [raw_changes]
    changes = [dict(change) for change in (raw_changes or [])]

    for change in changes:
        kind = str(change.get("type") or "").strip().lower()
        detail = change.get("detail") or {}
        if not isinstance(detail, Mapping):
            detail = {"value": detail}
        if kind == "add_task":
            template = detail.get("task") or detail
            candidate = _clean_task_data(template if isinstance(template, Mapping) else {})
            if str(candidate["id"]) in by_id:
                continue
            tasks.append(candidate)
            by_id[str(candidate["id"])] = candidate
        elif kind in ("remove_task", "drop_task"):
            task_id = str(detail.get("task_id") or detail.get("id") or "")
            target = by_id.get(task_id)
            if target is None:
                continue
            if _is_terminal(target):
                raise ValueError(f"cannot remove terminal task {task_id!r}")
            tasks = [task for task in tasks if str(task.get("id")) != task_id]
            by_id.pop(task_id, None)
        elif kind in ("update_deps", "set_dependencies"):
            task_id = str(detail.get("task_id") or detail.get("id") or "")
            target = by_id.get(task_id)
            if target is None:
                continue
            if _is_terminal(target):
                raise ValueError(f"cannot change dependencies of terminal task {task_id!r}")
            deps = detail.get("dependencies", detail.get("deps", [])) or []
            if isinstance(deps, str):
                deps = [deps]
            deps = [str(dep) for dep in list(deps) if str(dep).strip()]
            target["dependencies"] = deps
            target["depends_on"] = list(deps)
        elif kind == "reroute":
            task_id = str(detail.get("task_id") or detail.get("id") or "")
            target = by_id.get(task_id)
            if target is not None and _is_terminal(target):
                raise ValueError(f"cannot reroute terminal task {task_id!r}")
        # Unknown change types are auditable no-ops.

    # Validate the full DAG (duplicates, unknown deps and cycles all raise).
    validate_dag(tasks)
    clean_tasks = [Task.model_validate(_clean_task_data(task)) for task in tasks]

    payload = {
        key: value
        for key, value in base.items()
        if key in TaskGraph.model_fields and key not in ("tasks", "plan_version", "revisions")
    }
    history = [dict(item) for item in (base.get("revisions") or [])]
    if isinstance(revision, Mapping):
        history.append(dict(revision))
    return TaskGraph(
        tasks=clean_tasks,
        plan_version=int(base.get("plan_version", 1) or 1) + 1,
        revisions=history,
        **payload,
    )


def _coerce_analysis(analysis: TaskAnalysis | Mapping[str, Any]) -> TaskAnalysis:
    if isinstance(analysis, TaskAnalysis):
        return analysis
    if isinstance(analysis, Mapping):
        # WV-C1: executions enriches the analysis dict with routing metadata
        # (task_profile/classification/strategy_choice) before planning.
        # Unknown keys are dropped instead of failing validation into a
        # silent single-task fallback.
        fields = TaskAnalysis.model_fields
        return TaskAnalysis.model_validate(
            {k: v for k, v in dict(analysis).items() if k in fields}
        )
    raise TypeError("analysis must be a TaskAnalysis or a mapping")


def _role_for(category: str) -> str:
    return {
        "coding": "software_engineer",
        "math": "mathematician",
        "structured_output": "data_engineer",
        "reasoning": "analyst",
        "instruction_following": "technical_writer",
        "knowledge": "researcher",
        "summarization": "summarizer",
        "extraction": "data_extractor",
        "translation": "translator",
        "tool_use": "tool_operator",
        "long_context": "research_analyst",
        "safety": "compliance_reviewer",
    }.get(category, "general_assistant")


def _split_budget(total: float) -> tuple[float, float, float]:
    total = max(total, 0.03)
    analyze = round(total * 0.15, 6)
    execute = round(total * 0.70, 6)
    validate = round(max(0.01, total - analyze - execute), 6)
    return max(0.01, analyze), max(0.01, execute), validate


def _split_budget_n(total: float, n: int) -> list[float]:
    n = max(1, int(n))
    total = max(total, 0.01 * n)
    per = total / n
    values = [round(max(0.01, per), 6) for _ in range(n)]
    diff = round(total - sum(values), 6)
    values[-1] = round(max(0.01, values[-1] + diff), 6)
    return values


def _normalize_project_type(project_type: Any) -> str | None:
    if not isinstance(project_type, str):
        return None
    token = project_type.strip().lower()
    mapping = {
        "website": "development",
        "application": "development",
        "coding": "development",
        "research": "research",
        "writing": "content",
        "design": "content",
        "data": "data",
        "marketing": "marketing",
        "business": "business",
    }
    return mapping.get(token)


def _prompt(analysis: TaskAnalysis) -> str:
    return analysis.source_prompt or analysis.intent


# --------------------------------------------------------------------------- #
# Service
# --------------------------------------------------------------------------- #


class ExecutionPlanner:
    """Build validated task graphs from a :class:`TaskAnalysis`.

    ``conditional_verify`` is opt-in: when requested, the graph gains one
    verifier task guarded by ``when="t2.validated == false"`` so it only runs
    when the execute stage failed validation. Existing callers keep the
    canonical (possibly 3-task) graph.
    """

    @hybridmethod
    def plan(
        self,
        analysis: TaskAnalysis | Mapping[str, Any],
        *,
        conditional_verify: bool = False,
        project_type: str | None = None,
    ) -> TaskGraph:
        a = _coerce_analysis(analysis)
        prompt = _prompt(a)
        role = _role_for(a.task_category)
        criteria = [
            f"Deliver: {a.expected_deliverable}",
            "deliverable_completeness: non-empty and substantive",
        ]
        deliverable = {
            "coding": "software",
            "math": "numeric",
            "structured_output": "numeric",
            "knowledge": "research",
            "summarization": "research",
            "long_context": "research",
            "instruction_following": "writing",
            "translation": "writing",
        }.get(a.task_category)
        if deliverable:
            criteria.append(f"deliverable: {deliverable}")
        if "code" in a.required_capabilities:
            criteria.append("code_compiles: python")
        if "structured_output" in a.required_capabilities:
            criteria.append("structured_output: valid JSON")
        if "tools" in a.required_capabilities:
            criteria.append("only use explicitly requested tools")

        workflow = _normalize_project_type(project_type)

        if a.complexity <= 2:
            # Bypass decomposition: one self-contained task (regardless of type).
            task = Task(
                id="t1",
                description=f"{a.intent} (category: {a.task_category})",
                capabilities=list(a.required_capabilities) or ["general"],
                agent_role=role,
                dependencies=[],
                inputs={"prompt": prompt, "context": {}},
                expected_output=a.expected_deliverable,
                acceptance_criteria=criteria,
                budget=round(a.execution_budget_usd, 6),
                timeout_s=120 + a.complexity * 60,
                retry_policy=RetryPolicy(max_retries=1, backoff=1.0),
            )
            graph = TaskGraph(
                tasks=[task],
                analysis=a,
                mode=a.recommended_mode,
                estimated_budget_usd=task.budget,
                metadata={"decomposition": "single", "complexity": a.complexity},
            )
            graph.validate_dag()
            return graph

        if workflow is None:
            # Existing 3-task DAG: analyze -> execute -> validate.
            b_analyze, b_execute, b_validate = _split_budget(a.execution_budget_usd)
            t1 = Task(
                id="t1",
                description=f"Analyze requirements and decompose the request: {a.intent}",
                capabilities=["analysis", "reasoning", "structured_output"],
                agent_role="requirements_analyst",
                dependencies=[],
                inputs={"prompt": prompt, "task_category": a.task_category},
                expected_output="structured requirement list and acceptance criteria",
                acceptance_criteria=[
                    "structured_output: valid JSON",
                    "deliverable_completeness: non-empty and substantive",
                ],
                budget=b_analyze,
                timeout_s=60 + a.complexity * 15,
                retry_policy=RetryPolicy(max_retries=1, backoff=1.0),
            )
            t2 = Task(
                id="t2",
                description=f"Execute the core work: {a.intent}",
                capabilities=list(a.required_capabilities) or ["general"],
                agent_role=role,
                dependencies=["t1"],
                inputs={
                    "analysis_from": "t1",
                    "prompt": prompt,
                    "required_tools": list(a.required_tools),
                },
                expected_output=a.expected_deliverable,
                acceptance_criteria=criteria,
                budget=b_execute,
                timeout_s=120 + a.complexity * 60,
                retry_policy=RetryPolicy(max_retries=2, backoff=2.0),
            )
            t3 = Task(
                id="t3",
                description=f"Review and validate the deliverable: {a.expected_deliverable}",
                capabilities=["validation", "structured_output"],
                agent_role="reviewer",
                dependencies=["t2"],
                inputs={
                    "artifact_from": "t2",
                    "acceptance_criteria": criteria,
                },
                expected_output="validation report with pass/fail and suggested action",
                acceptance_criteria=[
                    "structured_output: valid JSON",
                    "review_stub: no placeholders",
                ],
                budget=b_validate,
                timeout_s=60 + a.complexity * 15,
                retry_policy=RetryPolicy(max_retries=1, backoff=1.0),
            )
            tasks = [t1, t2, t3]
            if conditional_verify:
                tasks.append(
                    Task(
                        id="t4",
                        description=(
                            "Conditionally re-verify the failed deliverable: "
                            f"{a.expected_deliverable}"
                        ),
                        capabilities=["validation", "reasoning"],
                        agent_role="verifier",
                        dependencies=["t2", "t3"],
                        when="t2.validated == false",
                        inputs={
                            "artifact_from": "t2",
                            "review_from": "t3",
                            "acceptance_criteria": criteria,
                        },
                        expected_output="independent verification report with a corrected recommendation",
                        acceptance_criteria=[
                            "structured_output: valid JSON",
                            "review_stub: no placeholders",
                        ],
                        budget=max(0.01, round(b_validate / 2, 6)),
                        timeout_s=60 + a.complexity * 15,
                        retry_policy=RetryPolicy(max_retries=0, backoff=1.0),
                    )
                )
            graph = TaskGraph(
                tasks=tasks,
                analysis=a,
                mode=a.recommended_mode,
                estimated_budget_usd=round(b_analyze + b_execute + b_validate, 6),
                metadata={
                    "decomposition": "analyze_execute_validate",
                    "complexity": a.complexity,
                    "conditional_verify": bool(conditional_verify),
                },
            )
            graph.validate_dag()
            return graph

        # Workflow templates.
        complex_mode = a.complexity >= 4
        trimmed = a.complexity == 3

        def make_task(stage_id, role, capabilities, dependencies, stage_criteria, implement_like=False, output_files=None, extra_meta=None):
            validate_like = stage_id == "validate"
            is_impl = implement_like or stage_id.startswith("implement")
            meta = {
                "stage": stage_id,
                "workflow": workflow,
                "handoff_out": "standard",
                "output_files": list(output_files or []),
            }
            if is_impl or validate_like:
                meta["handoff_in"] = {"required": ["objectives", "acceptance_criteria"]}
            if extra_meta:
                meta.update(extra_meta)
            ac = list(criteria) if (is_impl or validate_like) else [
                "structured_output: valid JSON",
                "deliverable_completeness: non-empty and substantive",
            ]
            if stage_criteria:
                ac = ac + [stage_criteria]
            if stage_id == "plan_design":
                if "design_spec: present" not in ac:
                    ac = ac + ["design_spec: present"]
            to = 120 + a.complexity * 60 if is_impl else 60 + a.complexity * 15
            retries = 2 if is_impl else 1
            return Task(
                id=stage_id,
                description=f"{stage_id}: {a.intent}",
                capabilities=list(capabilities) or ["general"],
                agent_role=role,
                dependencies=list(dependencies),
                inputs={"prompt": prompt, "stage": stage_id},
                expected_output=a.expected_deliverable if (is_impl or stage_id in ("deliver", "report")) else "structured stage output",
                acceptance_criteria=ac,
                budget=0.01,
                timeout_s=to,
                retry_policy=RetryPolicy(max_retries=retries, backoff=1.0 if retries == 1 else 2.0),
                metadata=meta,
            )

        # Build stage list per workflow.
        stage_specs = []  # (id, role, caps, deps, criteria, implement_like)
        if workflow == "development":
            deps_plan = []
            if a.freshness_required or a.complexity >= 4:
                stage_specs.append(("research", "researcher", ["research", "analysis"], [], None, False))
                deps_plan = ["research"]
            stage_specs.append(("plan_design", "planner", ["analysis", "structured_output"], deps_plan, "design_spec: present", False))
            _imagery = (
                "image" in [str(m).strip().lower() for m in (getattr(a, "input_modalities", None) or [])]
                or any(str(c).strip().lower() in {"image_generation", "visual_assets", "vision", "image"} for c in (a.required_capabilities or []))
                or any(str(t).strip().lower() in {"image_generation", "visual_assets"} for t in (a.required_tools or []))
                or bool(getattr(a, "needs_multimodal", False))
                or str(getattr(a, "output_modality", "text") or "").strip().lower() == "image"
            )
            if _imagery:
                stage_specs.append((
                    "asset_generation", "developer", ["vision"], ["plan_design"], None, False,
                    [], {"asset_generation": True, "capabilities": ["image_generation"]},
                ))
                impl_deps_base = ["asset_generation"]
            else:
                impl_deps_base = ["plan_design"]
            if complex_mode:
                stage_specs.append(("implement_frontend", "developer", list(a.required_capabilities) or ["general"], list(impl_deps_base), None, True, ["src/index.html"]))
                stage_specs.append(("implement_backend", "developer", list(a.required_capabilities) or ["general"], list(impl_deps_base), None, True, ["src/server.py"]))
                impl_deps = ["implement_frontend", "implement_backend"]
            else:
                stage_specs.append(("implement", "developer", list(a.required_capabilities) or ["general"], list(impl_deps_base), None, True, ["src/index.html"]))
                impl_deps = ["implement"]
            stage_specs.append(("validate", "validator", ["validation", "structured_output"], impl_deps, None, False))
            stage_specs.append(("deliver", "aggregator", ["summarization", "analysis"], ["validate"], None, False))
        elif workflow == "research":
            stage_specs.append(("research_plan", "planner", ["analysis", "structured_output"], [], None, False))
            if complex_mode:
                stage_specs.append(("research_collect_a", "researcher", ["research", "analysis"], ["research_plan"], None, False))
                stage_specs.append(("research_collect_b", "researcher", ["research", "analysis"], ["research_plan"], None, False))
                collect_deps = ["research_collect_a", "research_collect_b"]
            else:
                stage_specs.append(("research_collect", "researcher", ["research", "analysis"], ["research_plan"], None, False))
                collect_deps = ["research_collect"]
            stage_specs.append(("verify_sources", "validator", ["validation", "research"], collect_deps, None, False))
            stage_specs.append(("analyze", "analyst", ["analysis", "reasoning"], ["verify_sources"], None, False))
            stage_specs.append(("report", "technical_writer", ["summarization", "structured_output"], ["analyze"], None, False))
            stage_specs.append(("review", "reviewer", ["validation", "structured_output"], ["report"], None, False))
        elif workflow == "content":
            stage_specs.append(("outline", "planner", ["analysis", "structured_output"], [], None, False))
            stage_specs.append(("draft", "technical_writer", list(a.required_capabilities) or ["general"], ["outline"], None, True))
            stage_specs.append(("review", "reviewer", ["validation", "structured_output"], ["draft"], None, False))
            stage_specs.append(("deliver", "aggregator", ["summarization", "analysis"], ["review"], None, False))
        elif workflow == "data":
            stage_specs.append(("profile_data", "data_engineer", ["analysis", "structured_output"], [], None, False))
            stage_specs.append(("analyze", "analyst", ["analysis", "reasoning"], ["profile_data"], None, False))
            stage_specs.append(("report", "technical_writer", ["summarization", "structured_output"], ["analyze"], None, False))
        elif workflow == "marketing":
            # market_research optional at cx3 unless freshness; full at cx>=4
            if a.freshness_required or complex_mode:
                stage_specs.append(("market_research", "researcher", ["research", "analysis"], [], None, False, []))
                deps_audience = ["market_research"]
            else:
                deps_audience = []
            stage_specs.append(("audience_analysis", "analyst", ["analysis", "reasoning"], deps_audience, None, False, []))
            stage_specs.append(("positioning", "planner", ["analysis", "structured_output"], ["audience_analysis"], "audience: defined", False, []))
            stage_specs.append(("strategy", "planner", ["analysis", "structured_output"], ["positioning"], "positioning: present", False, []))
            if complex_mode:
                stage_specs.append(("content_email", "writer", list(a.required_capabilities) or ["general"], ["strategy"], None, True, ["content/content_email.md"]))
                stage_specs.append(("content_social", "writer", list(a.required_capabilities) or ["general"], ["strategy"], None, True, ["content/content_social.md"]))
                content_deps = ["content_email", "content_social"]
            else:
                stage_specs.append(("content_create", "writer", list(a.required_capabilities) or ["general"], ["strategy"], None, True, ["content/content_create.md"]))
                content_deps = ["content_create"]
            stage_specs.append(("review", "reviewer", ["validation", "structured_output"], content_deps, None, False, []))
            stage_specs.append(("deliver", "aggregator", ["summarization", "analysis"], ["review"], None, False, ["campaign.md"]))
        elif workflow == "business":
            # business_context -> market_analysis -> competitive_analysis -> financial_scenarios -> strategy -> validate -> report
            stage_specs.append(("business_context", "analyst", ["analysis", "reasoning"], [], None, False, []))
            if a.freshness_required or complex_mode:
                stage_specs.append(("market_analysis", "researcher", ["research", "analysis"], ["business_context"], None, False, []))
                deps_comp = ["market_analysis"]
            else:
                deps_comp = ["business_context"]
            stage_specs.append(("competitive_analysis", "researcher", ["research", "analysis"], deps_comp, None, False, []))
            stage_specs.append(("financial_scenarios", "data_engineer", ["analysis", "structured_output"], ["competitive_analysis"], None, False, [], {"deterministic_calculations": True}))
            stage_specs.append(("strategy", "planner", ["analysis", "structured_output"], ["financial_scenarios"], "positioning: present", False, []))
            stage_specs.append(("validate", "validator", ["validation", "structured_output"], ["strategy"], None, False, []))
            stage_specs.append(("report", "aggregator", ["summarization", "analysis"], ["validate"], None, False, ["business-plan.md"]))

        # Create tasks with budgets split evenly.
        budgets = _split_budget_n(a.execution_budget_usd, len(stage_specs))
        tasks = []
        for idx, spec in enumerate(stage_specs):
            sid, role_name, caps, deps, crit, impl_like = spec[:6]
            output_files = spec[6] if len(spec) > 6 else None
            extra_meta = spec[7] if len(spec) > 7 else None
            t = make_task(sid, role_name, caps, deps, crit, impl_like, output_files=output_files, extra_meta=extra_meta)
            t.budget = budgets[idx]
            tasks.append(t)

        # For parallel variants, normalize stage metadata to base stage name.
        for t in tasks:
            if t.id in ("implement_frontend", "implement_backend"):
                t.metadata["stage"] = "implement"
            if t.id in ("research_collect_a", "research_collect_b"):
                t.metadata["stage"] = "research_collect"
            if t.id in ("content_email", "content_social"):
                t.metadata["stage"] = "content_create"

        if conditional_verify:
            # budget for verifier
            vbudget = max(0.01, round(a.execution_budget_usd * 0.05, 6))
            impl_task_ids = [t.id for t in tasks if t.metadata.get("stage") == "implement"] or ["implement"]
            validate_id = "validate" if any(t.id == "validate" for t in tasks) else tasks[-2].id
            tasks.append(
                Task(
                    id="t4",
                    description=(
                        "Conditionally re-verify the failed deliverable: "
                        f"{a.expected_deliverable}"
                    ),
                    capabilities=["validation", "reasoning"],
                    agent_role="verifier",
                    dependencies=list(dict.fromkeys(impl_task_ids + [validate_id])),
                    when=f"{impl_task_ids[0]}.validated == false",
                    inputs={
                        "artifact_from": impl_task_ids[0],
                        "review_from": validate_id,
                        "acceptance_criteria": criteria,
                    },
                    expected_output="independent verification report with a corrected recommendation",
                    acceptance_criteria=[
                        "structured_output: valid JSON",
                        "review_stub: no placeholders",
                    ],
                    budget=vbudget,
                    timeout_s=60 + a.complexity * 15,
                    retry_policy=RetryPolicy(max_retries=0, backoff=1.0),
                    metadata={
                        "stage": "conditional_verify",
                        "workflow": workflow,
                        "handoff_out": "standard",
                        "handoff_in": {"required": ["objectives", "acceptance_criteria"]},
                    },
                )
            )

        graph = TaskGraph(
            tasks=tasks,
            analysis=a,
            mode=a.recommended_mode,
            estimated_budget_usd=round(sum(t.budget for t in tasks), 6),
            metadata={
                "decomposition": f"workflow_{workflow}",
                "complexity": a.complexity,
                "conditional_verify": bool(conditional_verify),
                "workflow": workflow,
            },
        )
        graph.validate_dag()
        return graph


plan = ExecutionPlanner.plan

__all__ = [
    "RetryPolicy",
    "Task",
    "TaskNode",
    "PlannedTask",
    "TaskGraph",
    "ExecutionPlanner",
    "validate_dag",
    "topological_order",
    "apply_revision",
    "TERMINAL_TASK_STATUSES",
    "plan",
]
