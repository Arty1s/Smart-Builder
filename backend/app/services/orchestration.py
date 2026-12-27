"""Provider-agnostic agent orchestration.

The orchestrator never imports a provider, model, router or DB module. It only
needs an injected ``chat_fn(task, model_id, messages) -> response`` which may be
synchronous or async, so tests can use canned responses.

Hard caps (constructor-overridable but never unbounded)::

    MAX_AGENTS = 8, MAX_DEPTH = 3, MAX_DURATION_S = 600,
    max_cost_usd (from ``budget``), retries capped by ``MAX_RETRIES_CAP``.

Parallel batches are scheduled with ``asyncio.gather`` after a topological sort
of task dependencies; cycles are rejected. Progress is reported through
``progress_callback.emit(event_type, payload)`` (or a plain callable) for SSE.

Real inter-agent handoff (additive): every chat call carries a ``HANDOFF``
message with the real outputs of *declared dependencies only* (clipped at
``UPSTREAM_OUTPUT_CHARS`` with an explicit truncation marker) and a summary of
shared artifact keys. Reviewer/validator roles are instructed to cross-check
that upstream output. Parallel peers never see each other's outputs.

Conditional tasks carry ``when`` predicates (e.g. ``dep.validated == false``);
a false predicate emits ``task_skipped`` with a reason and the graph continues.
A retryable validation failure in a multi-agent run can add one bounded
remediation task (``plan_revision``; max one per task, three per run, no
recursive re-planning). Terminal failures preserve completed work in
``result.partial_outputs`` plus artifacts.

Quality hooks (additive, all optional): an ``evaluator``/``judge_fn`` can
cross-check worker output (disagreement is flagged, judge cost is accounted),
and ``escalate_to_stronger`` economics gate escalation decisions.  Lifecycle,
cancellation, checkpoints and recovery logic are unchanged.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from contextvars import ContextVar
from typing import Any, Awaitable, Callable, Mapping, Optional, Sequence

from .billing import (
    AUTO,
    MULTI_MODEL_MULTI,
    SAME_MODEL_MULTI,
    SINGLE,
    Entitlements,
)
from .tools_registry import UNTRUSTED_WARNING, ToolRegistry
from .evaluator import EscalationDecision, Evaluator, escalate_to_stronger

# --- cap constants ---------------------------------------------------------
MAX_AGENTS = 8
MAX_DEPTH = 8  # WV-DEPTH1: workflow templates legitimately chain 4-6 stages
MAX_DURATION_S = 600.0
MAX_RETRIES_CAP = 3
DEFAULT_MAX_PARALLEL = 4

# Real inter-agent handoff: dependency outputs are shared verbatim up to this
# budget; the truncation marker is always written into the prompt so the model
# never mistakes a clipped excerpt for a complete deliverable.
UPSTREAM_OUTPUT_CHARS = 2000
TRUNCATION_MARKER = "…[truncated]"
# Plan-revision hard caps: one remediation per failed task, three per run.
MAX_REPLANS_PER_TASK = 1
MAX_REPLANS_PER_RUN = 3

_RUN_EMITTERS: ContextVar[tuple] = ContextVar("orchestration_run_emitters", default=())

MODE_ALIASES = {
    "A": SINGLE,
    "B": SAME_MODEL_MULTI,
    "C": MULTI_MODEL_MULTI,
    "SINGLE_AGENT": SINGLE,
    "MULTI_SAME_MODEL": SAME_MODEL_MULTI,
    "MULTI_MODEL": MULTI_MODEL_MULTI,
}


class OrchestrationError(Exception):
    """Base error for orchestration failures."""


class CapExceeded(OrchestrationError, ValueError):
    """A hard cap (agents/depth/duration/cost) would be exceeded."""

    def __init__(self, message: str, *, cap: str = "", limit: Any = None) -> None:
        super().__init__(message)
        self.cap = cap
        self.limit = limit


class ExecutionCancelled(OrchestrationError):
    """Cancellation flag was observed mid-run."""


class AgentState(str, Enum):
    QUEUED = "QUEUED"
    PREPARING = "PREPARING"
    RUNNING = "RUNNING"
    VALIDATING = "VALIDATING"
    COMPLETED = "COMPLETED"
    SKIPPED = "SKIPPED"
    RETRYING = "RETRYING"
    ESCALATED = "ESCALATED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


VALID_TRANSITIONS: dict[AgentState, set[AgentState]] = {
    AgentState.QUEUED: {AgentState.PREPARING, AgentState.CANCELLED},
    AgentState.PREPARING: {AgentState.RUNNING, AgentState.FAILED, AgentState.CANCELLED},
    AgentState.RUNNING: {
        AgentState.VALIDATING,
        AgentState.RETRYING,
        AgentState.FAILED,
        AgentState.CANCELLED,
    },
    AgentState.VALIDATING: {
        AgentState.COMPLETED,
        AgentState.RETRYING,
        AgentState.ESCALATED,
        AgentState.FAILED,
    },
    AgentState.RETRYING: {
        AgentState.PREPARING,
        AgentState.ESCALATED,
        AgentState.FAILED,
        AgentState.CANCELLED,
    },
    AgentState.ESCALATED: {AgentState.COMPLETED, AgentState.FAILED},
    AgentState.COMPLETED: set(),
    AgentState.SKIPPED: set(),
    AgentState.FAILED: set(),
    AgentState.CANCELLED: set(),
}


def _field(obj: Any, *names: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        for name in names:
            if name in obj:
                return obj[name]
        return default
    for name in names:
        if hasattr(obj, name):
            return getattr(obj, name)
    return default


def _jsonable(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "model_dump"):
        return _jsonable(value.model_dump())
    if hasattr(value, "to_dict"):
        return _jsonable(value.to_dict())
    if hasattr(value, "__dict__"):
        return {
            k: _jsonable(v)
            for k, v in vars(value).items()
            if not k.startswith("_") and not callable(v)
        }
    return str(value)


@dataclass
class AgentTask:
    """One unit of agent work. Dicts and arbitrary objects are coerced to this."""

    id: str
    role: str = "agent"
    task: str = ""
    system_prompt: str = ""
    model_id: Optional[str] = None
    tools_allowed: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)
    # Additive: a bounded predicate ("dep.validated == false", "dep.status == failed").
    # ``None`` (or an empty string) means the task always runs.
    when: Optional[str] = None
    max_retries: int = 0
    validate: Optional[Callable[..., Any]] = None
    alternate_models: list[str] = field(default_factory=list)
    estimated_cost_usd: float = 0.0
    depth: int = 0
    metadata: dict = field(default_factory=dict)

    @classmethod
    def coerce(cls, obj: Any) -> "AgentTask":
        if isinstance(obj, cls):
            return obj
        task_id = _field(obj, "id", "task_id", default=None) or str(uuid.uuid4())
        return cls(
            id=str(task_id),
            role=str(_field(obj, "role", default="agent") or "agent"),
            task=str(
                _field(obj, "task", "description", "prompt", "instruction", default="")
                or ""
            ),
            system_prompt=str(_field(obj, "system_prompt", "system", default="") or ""),
            model_id=_field(obj, "model_id", "model", default=None),
            tools_allowed=list(_field(obj, "tools_allowed", "tools", default=[]) or []),
            depends_on=list(
                _field(obj, "depends_on", "deps", "dependencies", default=[]) or []
            ),
            when=(
                str(_field(obj, "when", "condition", default=None) or "").strip() or None
            ),
            max_retries=int(_field(obj, "max_retries", "retries", default=0) or 0),
            validate=_field(obj, "validate", "validator", default=None),
            alternate_models=list(
                _field(obj, "alternate_models", "fallback_models", default=[]) or []
            ),
            estimated_cost_usd=float(
                _field(obj, "estimated_cost_usd", "estimated_cost", default=0) or 0
            ),
            depth=int(_field(obj, "depth", default=0) or 0),
            metadata=dict(_field(obj, "metadata", default={}) or {}),
        )

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def __str__(self) -> str:
        return self.task

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "role": self.role,
            "task": self.task,
            "system_prompt": self.system_prompt,
            "model_id": self.model_id,
            "tools_allowed": list(self.tools_allowed),
            "depends_on": list(self.depends_on),
            "when": self.when,
            "max_retries": self.max_retries,
            "alternate_models": list(self.alternate_models),
            "estimated_cost_usd": self.estimated_cost_usd,
            "depth": self.depth,
            "metadata": dict(self.metadata),
        }


@dataclass
class AgentRun:
    task_id: str
    role: str = "agent"
    state: AgentState = AgentState.QUEUED
    output: str = ""
    error: Optional[str] = None
    attempts: int = 0
    model_id: Optional[str] = None
    messages: list[dict] = field(default_factory=list)
    validation: Optional[dict] = None
    from_checkpoint: bool = False
    cost_usd: float = 0.0
    # Additive token telemetry used by adaptive complexity detection.
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    started_at: Optional[str] = None
    finished_at: Optional[str] = None

    def to_dict(self) -> dict:
        return _jsonable(self.__dict__)


@dataclass
class OrchestrationResult:
    mode: str
    status: str
    runs: list[AgentRun] = field(default_factory=list)
    outputs: dict[str, str] = field(default_factory=dict)
    # Terminal failures still preserve every non-empty deliverable produced by
    # completed (or partially completed) tasks. ``outputs`` keeps its original
    # "completed only" meaning; this field is additive.
    partial_outputs: dict[str, str] = field(default_factory=dict)
    artifacts: dict[str, Any] = field(default_factory=dict)
    total_cost_usd: float = 0.0
    duration_s: float = 0.0
    error: Optional[str] = None
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "mode": self.mode,
            "status": self.status,
            "runs": [r.to_dict() for r in self.runs],
            "outputs": dict(self.outputs),
            "partial_outputs": dict(self.partial_outputs),
            "artifacts": dict(self.artifacts),
            "total_cost_usd": self.total_cost_usd,
            "duration_s": self.duration_s,
            "error": self.error,
            "metadata": _jsonable(self.metadata),
        }


@dataclass
class OrchestrationContext:
    """Per-run state shared by the scheduler and the agents.

    ``outputs`` holds the *real* text produced by tasks that have already
    finished. It is only read for declared dependencies, so agents scheduled in
    the same parallel batch never see each other's work.
    """

    mode: str
    tasks: list[AgentTask]
    parallel: bool
    model_policy: str
    single_model: Optional[str]
    router: Optional[Callable[..., Any]]
    budget: dict
    artifacts: dict
    checkpoints: dict
    deadline: float
    cancel_check: Optional[Callable[..., Any]]
    cancel_event: Optional[asyncio.Event]
    semaphore: asyncio.Semaphore
    metadata: dict
    spent_usd: float = 0.0
    total_tokens: int = 0
    # Additive quality/escalation wiring; defaults keep all existing callers valid.
    evaluator: Optional[Any] = None
    judge_fn: Optional[Callable[..., Any]] = None
    economics_enabled: bool = False
    escalation_expected_gain: float = 1.0
    escalation_latency_cost: float = 0.0
    max_escalations: int = 2
    escalations_by_task: dict[str, int] = field(default_factory=dict)
    # Inter-agent handoff / conditional execution state (additive).
    outputs: dict[str, str] = field(default_factory=dict)
    task_status: dict[str, dict] = field(default_factory=dict)
    pending_tasks: list[AgentTask] = field(default_factory=list)
    replan_count: int = 0
    # Adaptive controller wiring (opt-in; ``adaptive=False`` preserves legacy
    # behaviour exactly).
    adaptive: bool = False
    adaptive_controller: Optional[Any] = None
    adaptive_lock: Optional[asyncio.Lock] = None


# Legacy private name kept for callers that imported it; the public name is
# ``OrchestrationContext``.
_RunContext = OrchestrationContext


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


async def _call_flex(hook: Callable[..., Any], *arg_sets: tuple, **kwargs: Any) -> Any:
    """Call a user hook with the first arity it accepts (sync or async)."""
    last_error: Optional[TypeError] = None
    for args in arg_sets:
        try:
            result = hook(*args, **kwargs)
            return await _maybe_await(result)
        except TypeError as exc:
            last_error = exc
    if last_error is not None:
        raise last_error
    return None


class AgentOrchestrator:
    """Execute agent task graphs through an injected chat function.

    Args:
        chat_fn: ``(task, model_id, messages) -> response`` (sync or async).
        tools: Optional :class:`ToolRegistry` (its advertised tools are added
            to system prompts; all web content stays tagged untrusted).
        usage: Optional ``UsageTracker``-like object with ``record_usage(...)``.
        entitlements: Optional :class:`Entitlements`; if given and ``tier`` is
            passed to a run, mode access is enforced.
        progress_callback: Callable ``(event_type, payload)`` or object with an
            ``emit`` method (SSE bridge).
        escalation_callback: Router hook ``(task, reason, info)`` returning a
            new model id / dict with ``model_id`` when reassignment is wanted.
        validator: Optional global hook ``(output, task) -> bool|dict|str``.
        judge_fn: Optional callable judge hook (default ``None`` = deterministic
            only). May be sync/async and take 1-3 args; cost/tokens are tracked.
        evaluator: Optional :class:`~app.services.evaluator.Evaluator`; created
            from ``judge_fn`` when omitted.
        escalation_expected_gain / escalation_latency_cost: economics inputs;
            supplying either enables the bounded escalation decision gate.
        max_escalations: hard total cap (2).
    """

    MAX_AGENTS = MAX_AGENTS
    MAX_DEPTH = MAX_DEPTH
    MAX_DURATION_S = MAX_DURATION_S
    MAX_RETRIES_CAP = MAX_RETRIES_CAP

    def __init__(
        self,
        chat_fn: Optional[Callable[..., Any]] = None,
        *,
        tools: Optional[ToolRegistry] = None,
        usage: Optional[Any] = None,
        entitlements: Optional[Entitlements] = None,
        progress_callback: Optional[Any] = None,
        escalation_callback: Optional[Callable[..., Any]] = None,
        validator: Optional[Callable[..., Any]] = None,
        judge_fn: Optional[Callable[..., Any]] = None,
        evaluator: Optional[Any] = None,
        escalation_expected_gain: Optional[float] = None,
        escalation_latency_cost: float = 0.0,
        max_escalations: int = 2,
        max_agents: int = MAX_AGENTS,
        max_depth: int = MAX_DEPTH,
        max_duration_s: float = MAX_DURATION_S,
        max_cost_usd: Optional[float] = None,
        max_retries_cap: int = MAX_RETRIES_CAP,
        max_parallel: Optional[int] = None,
        config: Optional[Mapping[str, Any]] = None,
        adaptive_controller: Optional[Any] = None,
        image_fn: Optional[Callable[..., Any]] = None,
        asset_writer: Optional[Callable[..., Any]] = None,
    ) -> None:
        cfg = dict(config or {})
        self.chat_fn = chat_fn
        self.tools = tools
        self.usage = usage
        self.entitlements = entitlements
        self.progress_callback = progress_callback
        self.escalation_callback = escalation_callback
        self.validator = validator
        self.judge_fn = cfg.get("judge_fn", judge_fn)
        if self.judge_fn is not None and not callable(self.judge_fn):
            raise TypeError("judge_fn must be callable or None")
        self.evaluator = cfg.get("evaluator", evaluator)
        if self.evaluator is None and self.judge_fn is not None:
            self.evaluator = Evaluator(judge_fn=self.judge_fn)
        configured_gain = cfg.get("escalation_expected_gain", escalation_expected_gain)
        self.escalation_expected_gain = (
            None if configured_gain is None else float(configured_gain)
        )
        self.escalation_latency_cost = max(
            0.0,
            float(cfg.get("escalation_latency_cost", escalation_latency_cost) or 0.0),
        )
        self.max_escalations = min(
            2, max(0, int(cfg.get("max_escalations", max_escalations)))
        )
        self._economics_enabled = (
            self.evaluator is not None
            or self.escalation_expected_gain is not None
            or self.escalation_latency_cost > 0
        )
        self.max_agents = min(int(cfg.get("max_agents", max_agents)), MAX_AGENTS)
        self.max_depth = min(int(cfg.get("max_depth", max_depth)), MAX_DEPTH)
        self.max_duration_s = min(
            float(cfg.get("max_duration_s", max_duration_s)), MAX_DURATION_S
        )
        self.max_cost_usd = cfg.get("max_cost_usd", max_cost_usd)
        self.max_retries_cap = min(
            int(cfg.get("max_retries_cap", max_retries_cap)), MAX_RETRIES_CAP
        )
        self.max_parallel = int(
            cfg.get("max_parallel", max_parallel or DEFAULT_MAX_PARALLEL)
        )
        self.events: list[dict] = []
        self.emit_errors: list[str] = []
        self._replans_by_task: dict[str, int] = {}
        self._revisions: list[dict] = []
        self.adaptive_controller = cfg.get("adaptive_controller", adaptive_controller)
        # Asset generation (capability-gated; None = no image-capable provider
        # wired — asset tasks then fail explicitly, never fabricate images).
        self.image_fn = image_fn
        self.asset_writer = asset_writer

    def set_chat_fn(self, chat_fn: Callable[..., Any]) -> None:
        self.chat_fn = chat_fn

    # ------------------------------------------------------------------
    # Public dispatch API
    # ------------------------------------------------------------------

    async def run_single(
        self,
        tasks: Any = None,
        *,
        prompt: Optional[str] = None,
        budget: Any = None,
        tier: Any = None,
        model_id: Optional[str] = None,
        **kwargs: Any,
    ) -> OrchestrationResult:
        """Mode A: one agent (extra tasks are run sequentially by that agent)."""
        return await self.dispatch(
            SINGLE, tasks=tasks, prompt=prompt, budget=budget, tier=tier,
            model_id=model_id, **kwargs
        )

    async def run_same_model_multi(
        self,
        tasks: Any = None,
        *,
        prompt: Optional[str] = None,
        budget: Any = None,
        tier: Any = None,
        model_id: Optional[str] = None,
        **kwargs: Any,
    ) -> OrchestrationResult:
        """Mode B: several agents, all using one model, dependency-parallel."""
        return await self.dispatch(
            SAME_MODEL_MULTI, tasks=tasks, prompt=prompt, budget=budget, tier=tier,
            model_id=model_id, **kwargs
        )

    async def run_multi_model_multi(
        self,
        tasks: Any = None,
        *,
        prompt: Optional[str] = None,
        budget: Any = None,
        tier: Any = None,
        router: Optional[Callable[..., Any]] = None,
        **kwargs: Any,
    ) -> OrchestrationResult:
        """Mode C: several agents, per-task model assignment via router."""
        return await self.dispatch(
            MULTI_MODEL_MULTI, tasks=tasks, prompt=prompt, budget=budget, tier=tier,
            router=router, **kwargs
        )

    async def dispatch(
        self,
        mode: Any = SINGLE,
        tasks: Any = None,
        *,
        progress_callback: Optional[Any] = None,
        **kwargs: Any,
    ) -> OrchestrationResult:
        """Dispatch a mode; ``progress_callback`` may be per-run (SSE bridge)."""
        token = _RUN_EMITTERS.set(
            _RUN_EMITTERS.get() + ((progress_callback,) if progress_callback else ())
        )
        lock_token = None
        try:
            raw_mode = str(getattr(mode, "value", mode) or "").strip().upper()
            model_id = kwargs.get("model_id")
            if raw_mode in ("SAME_MODEL_MULTI", "MULTI_SAME_MODEL", "B") and model_id is not None:
                try:
                    from .providers.gateway import set_model_lock

                    lock_token = set_model_lock(model=model_id)
                except Exception:
                    lock_token = None
            return await self._dispatch_impl(mode, tasks, **kwargs)
        finally:
            _RUN_EMITTERS.reset(token)
            if lock_token is not None:
                try:
                    from .providers.gateway import clear_model_lock

                    clear_model_lock(lock_token)
                except Exception:
                    pass

    async def _dispatch_impl(
        self,
        mode: Any = SINGLE,
        tasks: Any = None,
        *,
        prompt: Optional[str] = None,
        budget: Any = None,
        tier: Any = None,
        model_id: Optional[str] = None,
        router: Optional[Callable[..., Any]] = None,
        context: Optional[Mapping[str, Any]] = None,
        **kwargs: Any,
    ) -> OrchestrationResult:
        if self.chat_fn is None:
            raise OrchestrationError("chat_fn must be injected before dispatch")
        task_list = self._coerce_tasks(tasks, prompt)
        normalized_mode = self._normalize_mode(mode, task_list)
        if self.entitlements is not None and tier is not None:
            self.entitlements.enforce(tier, normalized_mode)

        budget_dict = dict(budget) if isinstance(budget, Mapping) else (
            {"max_cost_usd": float(budget)} if budget is not None else {}
        )
        max_cost = budget_dict.get("max_cost_usd", self.max_cost_usd)
        if max_cost is not None:
            max_cost = float(max_cost)
            budget_dict["max_cost_usd"] = max_cost
        agent_cap = min(int(budget_dict.get("max_agents", self.max_agents)), self.max_agents)
        if len(task_list) > agent_cap:
            raise CapExceeded(
                f"Requested {len(task_list)} agents exceeds cap of {agent_cap}",
                cap="max_agents",
                limit=agent_cap,
            )
        if any(t.depth > self.max_depth for t in task_list):
            raise CapExceeded(
                f"Task depth exceeds cap of {self.max_depth}", cap="max_depth",
                limit=self.max_depth,
            )
        est = sum(t.estimated_cost_usd for t in task_list)
        if max_cost is not None and est > max_cost:
            raise CapExceeded(
                f"Estimated cost {est} exceeds budget {max_cost}",
                cap="max_cost_usd", limit=max_cost,
            )

        parallel = normalized_mode != SINGLE
        ctx_meta = dict(context or {})
        judge_fn = kwargs.get("judge_fn") or ctx_meta.get("judge_fn") or self.judge_fn
        if judge_fn is not None and not callable(judge_fn):
            raise TypeError("judge_fn must be callable or None")
        evaluator = kwargs.get("evaluator") or ctx_meta.get("evaluator") or self.evaluator
        if evaluator is None and judge_fn is not None:
            evaluator = Evaluator(judge_fn=judge_fn)
        run_gain = kwargs.get("escalation_expected_gain", self.escalation_expected_gain)
        economics_enabled = bool(
            self._economics_enabled
            or evaluator is not None
            or judge_fn is not None
            or run_gain is not None
            or kwargs.get("escalation_latency_cost") is not None
        )
        # Plan revisions are bounded per run and reset for every dispatch.
        self._replans_by_task = {}
        self._revisions = []
        ctx = OrchestrationContext(
            mode=normalized_mode,
            tasks=task_list,
            parallel=parallel,
            model_policy="per_task" if normalized_mode == MULTI_MODEL_MULTI else "single",
            single_model=model_id or ctx_meta.get("model_id"),
            router=router or ctx_meta.get("router"),
            budget=budget_dict,
            artifacts=dict(self._shared_artifacts()) if self._shared_artifacts() is not None else {},
            checkpoints=dict(ctx_meta.get("checkpoints") or {}),
            deadline=time.monotonic() + self.max_duration_s,
            cancel_check=ctx_meta.get("cancel_check") or kwargs.get("cancel_check"),
            cancel_event=ctx_meta.get("cancel_event") or kwargs.get("cancel_event"),
            semaphore=asyncio.Semaphore(
                max(1, min(self.max_parallel, agent_cap))
            ),
            metadata=ctx_meta,
            evaluator=evaluator,
            judge_fn=judge_fn,
            economics_enabled=economics_enabled,
            escalation_expected_gain=(
                1.0 if run_gain is None else float(run_gain)
            ),
            escalation_latency_cost=max(
                0.0,
                float(
                    kwargs.get(
                        "escalation_latency_cost", self.escalation_latency_cost
                    )
                    or 0.0
                ),
            ),
            max_escalations=min(
                2, max(0, int(kwargs.get("max_escalations", self.max_escalations)))
            ),
        )
        # Adaptive re-planning is opt-in. ``adaptive=False`` (the default)
        # leaves the scheduler, events and revision caps untouched.
        adaptive = bool(kwargs.get("adaptive", ctx_meta.get("adaptive", False)))
        ctx.adaptive = adaptive
        if adaptive:
            controller = (
                kwargs.get("adaptive_controller")
                or ctx_meta.get("adaptive_controller")
                or self.adaptive_controller
            )
            if controller is None:
                from .adaptive_controller import AdaptiveController

                controller = AdaptiveController(
                    router=router or ctx_meta.get("router"),
                    budget_remaining=max_cost,
                )
            ctx.adaptive_controller = controller
            ctx.adaptive_lock = asyncio.Lock()
        # Restored checkpoints count as completed upstream work and are visible
        # to their declared dependents exactly like freshly produced outputs.
        for cp_task_id, checkpoint in ctx.checkpoints.items():
            if _field(checkpoint, "state", "status", default="") in ("COMPLETED", "completed"):
                ctx.outputs[str(cp_task_id)] = str(
                    _field(checkpoint, "output", "result", default="") or ""
                )
                ctx.task_status[str(cp_task_id)] = {
                    "status": "COMPLETED",
                    "validated": True,
                }
        started = time.monotonic()
        try:
            result = await asyncio.wait_for(
                self._execute(ctx), timeout=self.max_duration_s
            )
        except asyncio.TimeoutError as exc:
            self._emit(
                "run_failed",
                {"mode": normalized_mode, "reason": "max_duration_s exceeded"},
            )
            raise CapExceeded(
                f"Execution exceeded max duration of {self.max_duration_s}s",
                cap="max_duration_s", limit=self.max_duration_s,
            ) from exc
        result.duration_s = round(time.monotonic() - started, 4)
        # Keep caller-visible artifacts shared across runs.
        self._merge_artifacts(ctx.artifacts)
        self._emit(
            "run_completed",
            {
                "mode": normalized_mode,
                "status": result.status,
                "task_count": len(task_list),
                "cost_usd": result.total_cost_usd,
                "duration_s": result.duration_s,
            },
        )
        return result

    # Convenience aliases.

    def dispatch_sync(self, mode: Any = SINGLE, *args: Any, **kwargs: Any) -> OrchestrationResult:
        """Blocking wrapper for non-async callers (not usable inside a loop)."""
        return asyncio.run(self.dispatch(mode, *args, **kwargs))

    # ------------------------------------------------------------------
    # Scheduling
    # ------------------------------------------------------------------

    @staticmethod
    def _coerce_tasks(tasks: Any, prompt: Optional[str]) -> list[AgentTask]:
        if tasks is None:
            return [AgentTask(id=str(uuid.uuid4()), task=prompt or "")] if prompt else []
        if isinstance(tasks, (AgentTask, Mapping)) or (
            not isinstance(tasks, Sequence) and hasattr(tasks, "task")
        ):
            items = [tasks]
        else:
            items = list(tasks)
        result = [AgentTask.coerce(item) for item in items]
        if prompt and result and not result[0].task:
            result[0].task = prompt
        return result

    @staticmethod
    def _normalize_mode(mode: Any, tasks: Sequence[AgentTask]) -> str:
        raw = getattr(mode, "value", mode)
        name = str(raw or SINGLE).strip().upper()
        name = MODE_ALIASES.get(name, name)
        if name == AUTO:
            name = SINGLE if len(tasks) <= 1 else SAME_MODEL_MULTI
        if name not in (SINGLE, SAME_MODEL_MULTI, MULTI_MODEL_MULTI):
            raise OrchestrationError(f"Unknown execution mode: {mode}")
        return name

    @staticmethod
    def topological_batches(
        tasks: Sequence[AgentTask], *, completed: Optional[set[str]] = None
    ) -> list[list[AgentTask]]:
        """Kahn-style batches; tasks in a batch have no inter-dependencies.

        ``completed`` lets replan add a remediation task that depends on work
        already executed in an earlier batch without re-running that work.
        """
        by_id = {t.id: t for t in tasks}
        if len(by_id) != len(tasks):
            raise OrchestrationError("Duplicate task ids are not allowed")
        done_ids = set(completed or ())
        remaining = {
            t.id: set(t.depends_on) - done_ids
            for t in tasks
            if t.id not in done_ids
        }
        for tid, deps in remaining.items():
            unknown = deps - by_id.keys() - done_ids
            if unknown:
                raise OrchestrationError(
                    f"Task {tid} depends on unknown task(s): {sorted(unknown)}"
                )
        batches: list[list[AgentTask]] = []
        done: set[str] = set()
        while remaining:
            ready = [tid for tid, deps in remaining.items() if deps <= done]
            if not ready:
                raise OrchestrationError(
                    f"Dependency cycle detected among: {sorted(remaining)}"
                )
            batches.append([by_id[tid] for tid in ready])
            done.update(ready)
            for tid in ready:
                del remaining[tid]
        return batches

    async def _execute(self, ctx: OrchestrationContext) -> OrchestrationResult:
        initial_batches = self.topological_batches(ctx.tasks)
        if len(initial_batches) > self.max_depth:
            raise CapExceeded(
                f"Dependency depth {len(initial_batches)} exceeds cap {self.max_depth}",
                cap="max_depth", limit=self.max_depth,
            )
        self._emit(
            "run_started",
            {
                "mode": ctx.mode,
                "task_count": len(ctx.tasks),
                "batches": [[t.id for t in b] for b in initial_batches],
                "parallel": ctx.parallel,
            },
        )
        runs: dict[str, AgentRun] = {}
        pending: list[AgentTask] = list(ctx.tasks)
        index = 0
        while pending:
            if await self._cancelled(ctx):
                raise ExecutionCancelled("Cancellation requested before batch execution")
            # Recompute one ready batch per iteration: a validation failure may
            # append a single bounded remediation task to ``ctx.pending_tasks``.
            next_batches = self.topological_batches(pending, completed=set(runs))
            if index >= self.max_depth:
                raise CapExceeded(
                    f"Dependency depth {index + 1} exceeds cap {self.max_depth}",
                    cap="max_depth", limit=self.max_depth,
                )
            batch = next_batches[0]
            self._emit("batch_started", {"index": index, "task_ids": [t.id for t in batch]})
            for task in batch:
                enabled, reason = self._condition_holds(task, ctx)
                if not enabled:
                    skipped = AgentRun(
                        task_id=task.id,
                        role=task.role,
                        state=AgentState.SKIPPED,
                        error=reason,
                        started_at=datetime.now(timezone.utc).isoformat(),
                        finished_at=datetime.now(timezone.utc).isoformat(),
                    )
                    runs[task.id] = skipped
                    ctx.outputs[task.id] = ""
                    ctx.task_status[task.id] = {
                        "status": AgentState.SKIPPED.value,
                        "validated": False,
                        "condition": task.when,
                        "reason": reason,
                    }
                    self._emit(
                        "task_skipped",
                        {"task_id": task.id, "reason": reason, "when": task.when},
                    )
            runnable = [t for t in batch if t.id not in runs]
            if ctx.parallel and len(runnable) > 1:
                outcomes = await asyncio.gather(
                    *(self._run_one(task, ctx) for task in runnable),
                    return_exceptions=True,
                )
                for task, outcome in zip(runnable, outcomes):
                    if isinstance(outcome, BaseException):
                        if isinstance(outcome, (CapExceeded, ExecutionCancelled)):
                            raise outcome
                        runs[task.id] = AgentRun(
                            task_id=task.id, role=task.role, state=AgentState.FAILED,
                            error=str(outcome),
                        )
                    else:
                        runs[task.id] = outcome
            else:
                for task in runnable:
                    runs[task.id] = await self._run_one(task, ctx)
            # Publish the batch's *actual* outputs only after every member has
            # finished. Parallel peers therefore never see each other's output.
            for task in batch:
                run = runs[task.id]
                ctx.outputs[task.id] = run.output
                ctx.task_status.setdefault(task.id, {})["status"] = run.state.value
                ctx.task_status[task.id].setdefault(
                    "validated",
                    bool((run.validation or {}).get("valid"))
                    if run.state == AgentState.COMPLETED else False,
                )
            self._emit(
                "batch_completed",
                {
                    "index": index,
                    "states": {t.id: runs[t.id].state.value for t in batch},
                },
            )
            executed = {t.id for t in batch}
            pending = [t for t in pending if t.id not in executed]
            scheduled = {t.id for t in pending}
            scheduled.update(runs)
            added = ctx.pending_tasks
            ctx.pending_tasks = []
            for task in added:
                if task.id not in scheduled:
                    ctx.tasks.append(task)
                    pending.append(task)
                    scheduled.add(task.id)
            index += 1
            ctx.metadata["_batches_executed"] = index
        ordered = [runs[t.id] for t in ctx.tasks if t.id in runs]
        status = "COMPLETED"
        if any(r.state in (AgentState.FAILED, AgentState.ESCALATED) for r in ordered):
            status = "FAILED"
        partial = {
            r.task_id: r.output for r in ordered if r.output
        }
        if status == "FAILED":
            # Do not discard work that already succeeded because a later task
            # failed: emit artifacts for every preserved deliverable.
            for task_id, text in partial.items():
                ctx.artifacts.setdefault(f"task:{task_id}", text)
                ctx.artifacts[f"partial:{task_id}"] = text
        return OrchestrationResult(
            mode=ctx.mode,
            status=status,
            runs=ordered,
            outputs={
                r.task_id: r.output
                for r in ordered
                if r.state == AgentState.COMPLETED
            },
            partial_outputs=dict(partial),
            artifacts=dict(ctx.artifacts),
            total_cost_usd=round(ctx.spent_usd, 6),
            metadata={"batches": index, "revisions": list(self._revisions)},
        )

    # ------------------------------------------------------------------
    # Single agent lifecycle
    # ------------------------------------------------------------------

    async def _run_one(self, task: AgentTask, ctx: _RunContext) -> AgentRun:
        run = AgentRun(
            task_id=task.id,
            role=task.role,
            state=AgentState.QUEUED,
            started_at=datetime.now(timezone.utc).isoformat(),
        )
        checkpoint = ctx.checkpoints.get(task.id) or {}
        if _field(checkpoint, "state", "status", default="") in ("COMPLETED", "completed"):
            run.state = AgentState.COMPLETED
            run.output = str(_field(checkpoint, "output", "result", default="") or "")
            run.from_checkpoint = True
            run.finished_at = datetime.now(timezone.utc).isoformat()
            self._emit("task_skipped", {"task_id": task.id, "reason": "checkpoint"})
            return run
        try:
            self._transition(run, AgentState.PREPARING)
            model_id = await self._select_model(task, ctx)
            run.model_id = model_id
            # Handoff gate: declared handoff_in requirements must validate before
            # the task runs; failures are explicit (no silent proceed).
            handoff_ok, handoff_error = await self._handoff_gate(task, ctx)
            if not handoff_ok:
                self._mark_failed(run, handoff_error or "handoff validation failed")
                run.finished_at = datetime.now(timezone.utc).isoformat()
                self._emit(
                    "task_failed",
                    {"task_id": task.id, "state": run.state.value, "error": run.error},
                )
                await self._maybe_adapt(task, run, ctx, completed=False)
                return run
            messages = self._build_messages(task, ctx)
            run.messages = list(messages)
            max_attempts = min(max(0, task.max_retries), self.max_retries_cap) + 1
            attempt = 1
            while attempt <= max_attempts:
                if await self._cancelled(ctx):
                    self._transition(run, AgentState.CANCELLED)
                    raise ExecutionCancelled(f"Cancelled during task {task.id}")
                if time.monotonic() >= ctx.deadline:
                    raise CapExceeded(
                        f"Task {task.id} exceeded max duration", cap="max_duration_s",
                        limit=self.max_duration_s,
                    )
                if attempt > 1:
                    self._transition(run, AgentState.RETRYING)
                    self._transition(run, AgentState.PREPARING)
                self._transition(run, AgentState.RUNNING)
                self._emit(
                    "task_started",
                    {
                        "task_id": task.id,
                        "role": task.role,
                        "model_id": model_id,
                        "attempt": attempt,
                    },
                )
                try:
                    _md = task.metadata if isinstance(task.metadata, dict) else {}
                    if _md.get("asset_generation"):
                        # Capability-gated asset execution: NEVER route image
                        # generation through a text chat call or another model.
                        if self.image_fn is None:
                            self._emit(
                                "asset_capability_blocked",
                                {
                                    "task_id": task.id,
                                    "model_id": model_id,
                                    "reason": "no image-generation-capable provider is configured for this task; change execution mode or model with explicit approval",
                                },
                            )
                            raise RuntimeError(
                                "asset_capability_blocked: no image-generation-capable provider/model available "
                                f"for task {task.id} under model {model_id!r}; refusing to fabricate an image or "
                                "silently switch models — change execution mode or model with approval"
                            )
                        _prompt = str(
                            getattr(task, "task", "") or getattr(task, "description", "") or ""
                        )
                        _img = await _maybe_await(self.image_fn(task, model_id, _prompt))
                        _data = getattr(_img, "data", None)
                        _ctype = getattr(_img, "content_type", None) or "application/octet-stream"
                        if _data is None and isinstance(_img, Mapping):
                            _data = _img.get("data")
                            _ctype = _img.get("content_type") or _ctype
                        _data = bytes(_data or b"")
                        _magic_ok = (
                            _data[:4] == b"\x89PNG"
                            or _data[:3] == b"\xff\xd8\xff"
                            or (_data[:4] == b"RIFF" and _data[8:12] == b"WEBP")
                            or _data[:6] in (b"GIF87a", b"GIF89a")
                        )
                        if not _magic_ok:
                            raise RuntimeError(
                                f"asset_capability_blocked: provider returned non-image bytes for task {task.id} ({len(_data)} bytes)"
                            )
                        _ref = None
                        if self.asset_writer is not None:
                            _ref = await _maybe_await(self.asset_writer(task, _data, _ctype, ctx))
                        if not _ref:
                            _ref = f"asset:{task.id}"
                            ctx.artifacts[_ref] = _data
                        text = f"asset generated: {_ref} ({_ctype}, {len(_data)} bytes)"
                        response = {"content": text, "asset_refs": [_ref]}
                        cost, in_tok, out_tok = 0.0, None, None
                        self._account(task, run, ctx, cost, in_tok, out_tok)
                    else:
                        response = await _maybe_await(
                            self.chat_fn(task, model_id, self._with_run_context(messages, ctx))
                        )
                        text = self._extract_text(response)
                        cost, in_tok, out_tok = self._extract_usage(response)
                        self._account(task, run, ctx, cost, in_tok, out_tok)
                except (CapExceeded, ExecutionCancelled, asyncio.CancelledError):
                    self._mark_failed(run, "execution aborted")
                    raise
                except Exception as exc:  # provider error -> bounded retry
                    run.error = f"{type(exc).__name__}: {exc}"
                    self._emit(
                        "task_error",
                        {"task_id": task.id, "attempt": attempt, "error": run.error},
                    )
                    if attempt >= max_attempts:
                        model_id = await self._escalate(
                            task, run.error, ctx,
                            {"attempt": attempt, "terminal": True},
                        ) or model_id
                        self._transition(run, AgentState.FAILED)
                        break
                    attempt += 1
                    model_id = await self._reassign(task, run.error, ctx, model_id, attempt)
                    run.model_id = model_id
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                f"The previous attempt failed: {run.error}. "
                                "Produce a corrected final answer now."
                            ),
                        }
                    )
                    continue

                self._transition(run, AgentState.VALIDATING)
                valid, feedback = await self._validate(task, text, ctx)
                run.attempts = attempt
                run.output = text
                ctx.task_status[task.id] = {
                    "status": AgentState.VALIDATING.value,
                    "validated": bool(valid),
                    "feedback": str(feedback or ""),
                }
                if ctx.evaluator is not None or ctx.judge_fn is not None:
                    valid, feedback, validation_meta = await self._evaluate_output(
                        task, run, text, ctx, valid, feedback
                    )
                else:
                    validation_meta = {
                        "valid": bool(valid),
                        "feedback": str(feedback or ""),
                    }
                run.validation = validation_meta
                if valid:
                    run.error = None
                    self._transition(run, AgentState.COMPLETED)
                    ctx.artifacts[f"task:{task.id}"] = text
                    self._emit(
                        "task_completed",
                        {
                            "task_id": task.id,
                            "role": task.role,
                            "attempt": attempt,
                            "output": text[:2000],
                            "cost_usd": run.cost_usd,
                            "state": AgentState.COMPLETED.value,
                        },
                    )
                    run.finished_at = datetime.now(timezone.utc).isoformat()
                    await self._maybe_adapt(task, run, ctx, completed=True)
                    return run

                reason = str(feedback or "validation failed")
                run.validation = {
                    **(run.validation or {}),
                    "valid": False,
                    "feedback": reason,
                }
                run.error = reason
                self._emit(
                    "validation_failed",
                    {"task_id": task.id, "attempt": attempt, "feedback": reason},
                )
                if attempt >= max_attempts:
                    new_model = await self._escalate(
                        task, reason, ctx,
                        {
                            "attempt": attempt,
                            "output": text,
                            "terminal": True,
                            "validator_demands": True,
                        },
                    )
                    if new_model:
                        run.model_id = new_model
                    self._transition(run, AgentState.ESCALATED)
                    self._emit(
                        "task_escalated",
                        {"task_id": task.id, "reason": reason, "model_id": run.model_id},
                    )
                    # One bounded plan revision for a retryable validation
                    # failure. Never recurses: the new task is queued for a
                    # later batch and inherits all hard caps.
                    # Plan revisions belong to multi-agent/DAG runs; SINGLE
                    # mode stays a single-agent execution for compatibility.
                    if ctx.mode != SINGLE:
                        remediation = self.replan(task, reason, ctx=ctx)
                        if remediation is not None:
                            ctx.pending_tasks.append(remediation)
                    break
                attempt += 1
                model_id = await self._reassign(
                    task, reason, ctx, model_id, attempt, validator_demands=True
                )
                run.model_id = model_id
                messages.append(
                    {
                        "role": "user",
                        "content": f"Validation feedback: {reason}. Fix and try again.",
                    }
                )
        except (CapExceeded, ExecutionCancelled, asyncio.CancelledError):
            raise
        except Exception as exc:
            run.error = f"{type(exc).__name__}: {exc}"
            if run.state not in (
                AgentState.FAILED, AgentState.ESCALATED, AgentState.CANCELLED
            ):
                self._mark_failed(run, run.error)
        run.finished_at = datetime.now(timezone.utc).isoformat()
        self._emit(
            "task_failed",
            {"task_id": task.id, "state": run.state.value, "error": run.error},
        )
        await self._maybe_adapt(task, run, ctx, completed=False)
        return run

    # ------------------------------------------------------------------
    # Adaptive controller hook (opt-in)
    # ------------------------------------------------------------------

    async def _maybe_adapt(
        self, task: AgentTask, run: AgentRun, ctx: OrchestrationContext, *, completed: bool
    ) -> None:
        """Reassess the plan after a task outcome; apply bounded changes.

        Everything here is a no-op unless ``adaptive=True`` was requested.
        Cancellation is checked before *and* after the controller call, so a
        cancelled run never mutates its plan.
        """
        if not ctx.adaptive or ctx.adaptive_controller is None:
            return
        if await self._cancelled(ctx):
            return
        controller = ctx.adaptive_controller
        plan_tasks: list[dict] = []
        current_view: dict[str, Any] = {}
        for candidate in ctx.tasks:
            data = candidate.to_dict()
            status = str((ctx.task_status.get(candidate.id) or {}).get("status") or "QUEUED")
            if candidate.id == task.id:
                status = "COMPLETED" if completed else run.state.value
                data["status"] = status
                current_view = data
            else:
                data["status"] = status
            plan_tasks.append(data)
        if not current_view:
            current_view = next(
                (item for item in plan_tasks if item.get("id") == task.id), {}
            )
        plan = {
            "tasks": plan_tasks,
            "estimated_budget_usd": float(ctx.budget.get("max_cost_usd") or 0.0),
            "plan_version": int(ctx.metadata.get("plan_version", 1) or 1),
            "revisions": list(self._revisions),
        }
        validation = dict(run.validation or {})
        observation = {
            "error": run.error,
            "validation": validation,
            "output_tokens": run.output_tokens,
            "estimated_output_tokens": int(
                task.metadata.get("estimated_output_tokens", 0) or 0
            ),
            "needs_validation": bool(validation.get("valid") is False),
            "health": ctx.metadata.get("provider_health"),
        }
        max_cost = ctx.budget.get("max_cost_usd")
        remaining = (
            max(0.0, float(max_cost) - ctx.spent_usd) if max_cost is not None else None
        )
        try:
            revision = controller.reassess(
                plan=plan,
                task=current_view,
                observation=observation,
                remaining_budget=remaining,
            )
        except Exception as exc:
            self._emit(
                "adaptive_error",
                {"task_id": task.id, "error": f"{type(exc).__name__}: {exc}"},
            )
            return
        if await self._cancelled(ctx):
            return
        ctx.metadata["plan_version"] = int(plan.get("plan_version", 1) or 1)
        changes = list(revision.get("changes") or [])
        if not changes:
            return
        self._revisions.append(revision)
        self._emit(
            "plan_revision",
            {
                "task_id": task.id,
                "revision": revision.get("revision"),
                "reason": revision.get("reason"),
                "changes": [change.get("type") for change in changes],
                "requires_approval": bool(revision.get("requires_approval")),
            },
        )
        lock = ctx.adaptive_lock
        if lock is None:
            await self._apply_adaptive_changes(task, ctx, plan_tasks, changes)
            return
        async with lock:
            await self._apply_adaptive_changes(task, ctx, plan_tasks, changes)

    async def _apply_adaptive_changes(
        self,
        task: AgentTask,
        ctx: OrchestrationContext,
        plan_tasks: list[dict[str, Any]],
        changes: list[dict[str, Any]],
    ) -> None:
        by_id = {candidate.id: candidate for candidate in ctx.tasks}
        status_by_id = {str(item.get("id")): str(item.get("status") or "") for item in plan_tasks}
        terminal_states = {
            "completed", "failed", "skipped", "cancelled", "canceled", "escalated"
        }
        # Reroutes/dep-updates may target any task that has not completed yet,
        # not only tasks appended through ``ctx.pending_tasks``.
        pending_ids = {
            candidate.id
            for candidate in ctx.tasks
            if status_by_id.get(candidate.id, "").lower() not in terminal_states
        } | {candidate.id for candidate in ctx.pending_tasks}
        for change in changes:
            if await self._cancelled(ctx):
                return
            kind = str(change.get("type") or "")
            detail = change.get("detail") or {}
            if kind == "add_task":
                if len(ctx.tasks) + len(ctx.pending_tasks) >= self.max_agents:
                    continue
                template = dict(detail.get("task") or {})
                template.pop("status", None)
                if not template.get("id"):
                    continue
                if any(candidate.id == str(template["id"]) for candidate in ctx.tasks):
                    continue
                # Translate planner-style task fields to AgentTask field names.
                agent_template = {
                    "id": str(template["id"]),
                    "role": template.get("agent_role") or template.get("role") or "worker",
                    "task": template.get("description") or template.get("task") or "adaptive follow-up",
                    "depends_on": template.get("dependencies")
                    or template.get("depends_on")
                    or [],
                    "model_id": template.get("model_id"),
                    "tools_allowed": template.get("tools_allowed") or [],
                    "when": template.get("when"),
                    "max_retries": template.get("max_retries", 1),
                    "metadata": template.get("inputs") or {},
                    "estimated_cost_usd": template.get("budget", 0.0),
                }
                added = AgentTask.coerce(agent_template)
                added.depth = min(task.depth + 1, self.max_depth)
                ctx.pending_tasks.append(added)
                pending_ids.add(added.id)
            elif kind == "drop_task":
                target_id = str(detail.get("task_id") or "")
                if status_by_id.get(target_id, "").lower() in (
                    "completed", "failed", "skipped", "cancelled", "canceled", "escalated"
                ):
                    continue
                if target_id in pending_ids:
                    ctx.pending_tasks = [
                        candidate for candidate in ctx.pending_tasks if candidate.id != target_id
                    ]
                    pending_ids.discard(target_id)
                if target_id != task.id and any(c.id == target_id for c in ctx.tasks):
                    ctx.tasks = [c for c in ctx.tasks if c.id != target_id]
            elif kind == "update_deps":
                target_id = str(detail.get("task_id") or "")
                if target_id not in pending_ids:
                    continue
                target = by_id.get(target_id)
                if target is None:
                    target = next(
                        (c for c in ctx.pending_tasks if c.id == target_id), None
                    )
                if target is None:
                    continue
                deps = [str(dep) for dep in (detail.get("dependencies") or [])]
                target.depends_on = deps
            elif kind == "reroute":
                target_id = str(detail.get("task_id") or "")
                if target_id not in pending_ids:
                    continue
                target = by_id.get(target_id) or next(
                    (c for c in ctx.pending_tasks if c.id == target_id), None
                )
                if target is None:
                    continue
                model = str(detail.get("model_id") or "")
                if not model:
                    continue
                target.model_id = model
                self._emit(
                    "task_reassigned",
                    {
                        "task_id": target_id,
                        "model_id": model,
                        "reason": detail.get("reason"),
                        "source_task": task.id,
                    },
                )
        revision = self._revisions[-1] if self._revisions else {}
        if revision.get("requires_approval"):
            self._emit(
                "approval_required",
                {
                    "task_id": task.id,
                    "revision": revision.get("revision"),
                    "reason": revision.get("reason"),
                    "changes": [change.get("type") for change in changes],
                },
            )

    def _transition(self, run: AgentRun, state: AgentState) -> None:
        if state not in VALID_TRANSITIONS.get(run.state, set()):
            raise OrchestrationError(
                f"Invalid agent state transition {run.state.value} -> {state.value}"
            )
        run.state = state
        self._emit(
            "agent_state",
            {"task_id": run.task_id, "role": run.role, "state": state.value},
        )

    def _mark_failed(self, run: AgentRun, error: str) -> None:
        if run.state == AgentState.FAILED:
            return
        try:
            self._transition(run, AgentState.FAILED)
        except OrchestrationError:
            run.state = AgentState.FAILED
        run.error = error

    async def _select_model(self, task: AgentTask, ctx: _RunContext) -> Optional[str]:
        if ctx.model_policy == "single":
            return ctx.single_model or task.model_id
        if task.model_id:
            return task.model_id
        if ctx.router:
            try:
                result = await _call_flex(
                    ctx.router,
                    (task, {"mode": ctx.mode, "task_id": task.id}),
                    (task,),
                )
                # WV-B0: router callbacks may return a bare model id string.
                if isinstance(result, str) and result:
                    return result
                picked = _field(result, "model_id", "model", default=None)
                if picked:
                    return str(picked)
            except Exception as exc:
                # Router hooks may only implement the 3-arg escalation signature.
                self._emit(
                    "routing_skipped",
                    {"task_id": task.id, "error": f"{type(exc).__name__}: {exc}"},
                )
        return task.alternate_models[0] if task.alternate_models else None

    async def _reassign(
        self,
        task: AgentTask,
        reason: str,
        ctx: _RunContext,
        current: Optional[str],
        attempt: int,
        *,
        validator_demands: bool = False,
    ) -> Optional[str]:
        info = {
            "attempt": attempt,
            "reason": reason,
            "current_model_id": current,
            "terminal": False,
            "mode": ctx.mode,
            "validator_demands": bool(validator_demands),
        }
        # WV-A2: under a single-model policy the locked model never changes —
        # no escalation pick, no alternate model, on any retry path.
        if getattr(ctx, "model_policy", None) == "single":
            return current
        new_model = await self._escalate(task, reason, ctx, info)
        if new_model:
            return new_model
        for candidate in task.alternate_models:
            if candidate != current:
                return candidate
        return current

    def _escalation_decision(
        self, task: AgentTask, ctx: _RunContext, info: dict
    ) -> Optional[EscalationDecision]:
        """Bounded economics gate; ``None`` keeps the legacy (un-gated) path."""
        if not ctx.economics_enabled:
            return None
        max_cost = ctx.budget.get("max_cost_usd")
        remaining = (
            max(0.0, float(max_cost) - ctx.spent_usd)
            if max_cost is not None
            else 1_000_000_000.0
        )
        decision = escalate_to_stronger(
            ctx.escalation_expected_gain,
            remaining,
            ctx.escalation_latency_cost,
            escalations_used=ctx.escalations_by_task.get(task.id, 0),
            validator_demands=bool(info.get("validator_demands")),
            max_escalations=ctx.max_escalations,
        )
        self._emit(
            "escalation_decision",
            {"task_id": task.id, "allowed": decision.allowed, **decision.model_dump(mode="json")},
        )
        return decision

    async def _escalate(
        self, task: AgentTask, reason: str, ctx: _RunContext, info: dict
    ) -> Optional[str]:
        decision = self._escalation_decision(task, ctx, info)
        if decision is not None and not decision.allowed:
            self._emit(
                "escalation_blocked",
                {
                    "task_id": task.id,
                    "reason": reason,
                    "decision": decision.model_dump(mode="json"),
                },
            )
            return None
        hooks = [h for h in (ctx.router, self.escalation_callback) if h]
        if not hooks:
            return None
        for hook in hooks:
            try:
                result = await _call_flex(
                    hook,
                    (task, reason, dict(info)),
                    (task, reason),
                    (task,),
                )
            except Exception as exc:
                self._emit(
                    "escalation_error",
                    {"task_id": task.id, "error": f"{type(exc).__name__}: {exc}"},
                )
                continue
            picked = _field(result, "model_id", "model", "reassign_to", default=None)
            if isinstance(result, str) and result:
                picked = result
            if picked:
                used = ctx.escalations_by_task.get(task.id, 0) + 1
                ctx.escalations_by_task[task.id] = used
                if isinstance(info, dict):
                    info.setdefault("skipped_same", str(picked) != str(info.get("current_model_id")))
                self._emit(
                    "escalation",
                    {
                        "task_id": task.id,
                        "reason": reason,
                        "model_id": str(picked),
                        "terminal": bool(info.get("terminal")),
                        "escalations_used": used,
                        "skipped_same": bool(info.get("skipped_same")) if isinstance(info, dict) else False,
                    },
                )
                return str(picked)
        return None

    @staticmethod
    def _truncate_output(text: str) -> str:
        if len(text) <= UPSTREAM_OUTPUT_CHARS:
            return text
        return text[:UPSTREAM_OUTPUT_CHARS] + TRUNCATION_MARKER

    @staticmethod
    def _is_reviewer(task: AgentTask) -> bool:
        role = str(task.role or "").lower()
        return any(
            token in role
            for token in ("review", "validat", "verif", "critic", "qa", "check")
        ) or bool(task.metadata.get("verify") or task.metadata.get("is_validator"))

    async def _handoff_gate(self, task: AgentTask, ctx: OrchestrationContext) -> tuple[bool, Optional[str]]:
        md = task.metadata if isinstance(task.metadata, dict) else {}
        req = None
        for key in ("handoff_in", "handoff", "handoff_requirements", "handoff_in_requirements", "requires_handoff"):
            if key in md and md.get(key) is not None:
                req = md.get(key)
                break
        if req is None:
            return True, None
        # Upstream outputs already plumbed in orchestration context.
        upstream: dict[str, Any] = {}
        for dep_id in task.depends_on:
            upstream[str(dep_id)] = ctx.outputs.get(dep_id)
        if isinstance(req, (list, tuple)):
            for item in req:
                key_id = item
                if isinstance(item, Mapping):
                    key_id = _field(item, "task_id", "id", "from", "source")
                if key_id is not None and str(key_id) in ctx.outputs:
                    upstream.setdefault(str(key_id), ctx.outputs.get(str(key_id)))
        if isinstance(req, Mapping):
            for key_id in (req.get("upstream") or req.get("from") or req.get("tasks") or []):
                if isinstance(key_id, (list, tuple)):
                    continue
                if key_id is not None and str(key_id) in ctx.outputs:
                    upstream.setdefault(str(key_id), ctx.outputs.get(str(key_id)))
        # Defensive import of the handoff service being built in parallel.
        wh = None
        try:
            from . import workflow_handoffs as wh
        except Exception:
            try:
                import app.services.workflow_handoffs as wh  # type: ignore
            except Exception:
                wh = None
        if wh is None:
            return True, None
        build = getattr(wh, "build_handoff", None)
        validate = getattr(wh, "validate_handoff", None)
        summarize = getattr(wh, "summarize_for_prompt", None)
        # WV-H1/H3: call the REAL contract — build_handoff(task, upstream_list)
        # and validate_handoff(pkg, deliverable_kind).  The previous
        # signature-guessing bound the requirements dict as the task, so
        # objectives were always empty and complete handoffs false-blocked.
        pkg = None
        if callable(build):
            try:
                upstream_list = [
                    ({"task_id": _tid, "content": _val} if not isinstance(_val, Mapping) else {"task_id": _tid, **dict(_val)})
                    for _tid, _val in upstream.items()
                ]
                pkg = await _maybe_await(build(task, upstream_list))
            except Exception as exc:
                return False, f"handoff build failed: {type(exc).__name__}: {exc}"
        if pkg is None:
            pkg = {"handoff_in": req, "upstream_outputs": upstream, "task": task}
        # Derive deliverable kind: explicit metadata, else planner criteria
        # ("deliverable: software"), else development-workflow implement stages.
        _kind = md.get("deliverable_kind") or md.get("deliverable")
        if not _kind:
            for _crit in (getattr(task, "acceptance_criteria", None) or md.get("acceptance_criteria") or []):
                _txt = str(_crit)
                if _txt.startswith("deliverable:"):
                    _kind = _txt.split(":", 1)[1].strip()
                    break
        if not _kind and md.get("workflow") == "development":
            _kind = "software"
        # Validate.
        if callable(validate):
            try:
                result = validate(pkg, _kind)
                result = await _maybe_await(result)
            except Exception as exc:
                return False, f"handoff validation failed: {type(exc).__name__}: {exc}"
            errors: list[Any] = []
            if isinstance(result, (list, tuple, set)):
                errors = list(result)
            elif isinstance(result, Mapping):
                if result.get("valid") is False:
                    errors = result.get("errors") or result.get("issues") or [result.get("reason") or "invalid handoff"]
                else:
                    errors = result.get("errors") or result.get("issues") or []
            elif isinstance(result, bool):
                if not result:
                    errors = ["invalid handoff"]
            elif isinstance(result, str):
                if result.strip():
                    errors = [result]
            elif result is None:
                errors = []
            else:
                errors = []
            if errors:
                return False, "handoff validation failed: " + "; ".join(str(e) for e in errors)
        # Asset refs must resolve to real stored artifacts (never dangling).
        _validate_assets = getattr(wh, "validate_asset_refs", None) if wh is not None else None
        _asset_refs = getattr(pkg, "asset_refs", None)
        if _asset_refs is None and isinstance(pkg, Mapping):
            _asset_refs = pkg.get("asset_refs")
        if callable(_validate_assets) and _asset_refs:
            _exists_fn = ctx.metadata.get("asset_exists") if isinstance(getattr(ctx, "metadata", None), dict) else None

            def _ref_exists(ref: str) -> bool:
                if ref in getattr(ctx, "artifacts", {}):
                    return True
                if callable(_exists_fn):
                    try:
                        return bool(_exists_fn(ref))
                    except Exception:
                        return False
                return False

            try:
                _aerrs = _validate_assets(pkg, _ref_exists)
            except Exception as exc:
                return False, f"asset validation failed: {type(exc).__name__}: {exc}"
            if _aerrs:
                return False, "asset validation failed: " + "; ".join(str(e) for e in _aerrs)
        # Summarize and inject.
        supplement = None
        if callable(summarize):
            try:
                supplement = summarize(pkg)
                supplement = await _maybe_await(supplement)
            except Exception as exc:
                return False, f"handoff summary failed: {type(exc).__name__}: {exc}"
        if supplement is None:
            try:
                supplement = str(pkg)
            except Exception:
                supplement = ""
        if isinstance(task.metadata, dict):
            task.metadata["_handoff_supplement"] = supplement
        return True, None

    @staticmethod
    def _with_run_context(messages: list[dict], ctx: OrchestrationContext) -> list[dict]:
        """Add chat history and project material for the model call only.

        ``run.messages`` is stored with the run, so it stays free of them.
        """
        run_context = ctx.metadata.get("run_context")
        return run_context.apply(messages) if run_context is not None else list(messages)

    def _build_messages(self, task: AgentTask, ctx: OrchestrationContext) -> list[dict]:
        system = task.system_prompt or (
            f"You are the {task.role} agent. Complete the assigned task carefully "
            "and return a concise final answer."
        )
        if self.tools is not None:
            advertised = self.tools.list_tools()
            if advertised:
                simple = [
                    {
                        "name": spec["name"],
                        "description": spec["description"],
                        "untrusted": spec.get("untrusted", False),
                    }
                    for spec in advertised
                ]
                system += "\n\nAVAILABLE TOOLS:\n" + json.dumps(simple, ensure_ascii=False)
                system += "\n" + UNTRUSTED_WARNING
        if ctx.artifacts:
            keys = list(ctx.artifacts)[:20]
            system += "\nSHARED ARTIFACT KEYS: " + json.dumps(keys)
        user_text = task.task or str(task.metadata.get("prompt", ""))
        supplement = None
        if isinstance(task.metadata, dict):
            supplement = task.metadata.get("_handoff_supplement")
        if supplement is not None:
            user_text += "\\n\\nHANDOFF PACKAGE:\\n" + str(supplement)
        extra = ctx.metadata.get("context")
        if extra:
            user_text += "\n\nCONTEXT:\n" + (
                extra if isinstance(extra, str) else json.dumps(_jsonable(extra))
            )

        # Real inter-agent handoff: only declared dependencies are readable.
        by_id = {t.id: t for t in ctx.tasks}
        upstream: dict[str, str] = {}
        for dep_id in task.depends_on:
            dep = by_id.get(dep_id)
            label = f"{dep_id} ({dep.role})" if dep is not None else str(dep_id)
            text = ctx.outputs.get(dep_id)
            status = (ctx.task_status.get(dep_id) or {}).get("status", "")
            if text is None:
                upstream[label] = (
                    "[unavailable: dependency has not completed or was skipped]"
                )
            elif status == AgentState.SKIPPED.value:
                upstream[label] = "[unavailable: dependency was skipped]"
            else:
                upstream[label] = self._truncate_output(str(text))
        handoff = {
            "upstream_outputs": upstream,
            "shared_artifacts": {
                "count": len(ctx.artifacts),
                "keys": list(ctx.artifacts)[:20],
            },
            "scope": (
                "Only outputs of declared dependencies are included; agents in "
                "the same parallel batch cannot see each other's work."
            ),
            "truncation_marker": TRUNCATION_MARKER,
        }
        handoff_text = (
            "HANDOFF (real outputs from completed dependency tasks):\n"
            + json.dumps(handoff, ensure_ascii=False, indent=2)
        )
        if self._is_reviewer(task):
            handoff_text += (
                "\nREVIEWER INSTRUCTION: explicitly cross-check the upstream_outputs "
                "above against the acceptance criteria. Report any mismatch, missing "
                "citation, arithmetic error or placeholder instead of approving blindly."
            )
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user_text},
            {"role": "user", "content": handoff_text},
        ]

    async def _evaluate_output(
        self,
        task: AgentTask,
        run: AgentRun,
        output: str,
        ctx: _RunContext,
        valid: bool,
        feedback: Any,
    ) -> tuple[bool, Any, dict]:
        """Cross-check a worker result with the optional judge hook.

        Never changes the lifecycle: it only enriches ``run.validation`` with a
        disagreement flag/usage and can downgrade a positive deterministic
        result when the judge and worker conflict (which feeds the existing
        bounded retry path).
        """
        base = {"valid": bool(valid), "feedback": str(feedback or "")}
        evaluator = ctx.evaluator
        if evaluator is None:
            if ctx.judge_fn is None:
                return bool(valid), feedback, base
            evaluator = Evaluator(judge_fn=ctx.judge_fn)
        criteria = (
            task.metadata.get("acceptance_criteria")
            or ctx.metadata.get("acceptance_criteria")
            or task.task
        )
        try:
            evaluation = await evaluator.evaluate(
                output,
                criteria,
                worker_claim=bool(valid),
                context={"task": task.to_dict(), "mode": ctx.mode},
            )
        except Exception as exc:
            self._emit(
                "judge_evaluation_error",
                {"task_id": task.id, "error": f"{type(exc).__name__}: {exc}"},
            )
            return bool(valid), feedback, base

        usage = dict(evaluation.usage_breakdown or {})
        judge_cost = float(usage.get("judge_cost_usd") or 0.0)
        if judge_cost > 0:
            try:
                self._account(
                    task,
                    run,
                    ctx,
                    judge_cost,
                    int(usage.get("judge_input_tokens") or 0),
                    int(usage.get("judge_output_tokens") or 0),
                    kind="judge_evaluation",
                )
            except CapExceeded:
                self._mark_failed(run, "judge evaluation would exceed budget")
                raise

        effective_valid = bool(valid)
        effective_feedback = feedback
        if evaluation.disagreement and evaluation.status.value in ("UNVERIFIED", "FAILED"):
            effective_valid = False
            effective_feedback = "judge disagreement: " + "; ".join(evaluation.reasons)

        meta = {
            "valid": effective_valid,
            "feedback": str(effective_feedback or ""),
            "status": evaluation.status.value,
            "disagreement": evaluation.disagreement,
            "judge_used": evaluation.judge_used,
            "judge_verdict": (
                None
                if evaluation.judge is None or evaluation.judge.verdict is None
                else evaluation.judge.verdict
            ),
            "usage": usage,
            "verification": evaluation.verification.model_dump(mode="json"),
            "reasons": list(evaluation.reasons),
        }
        self._emit(
            "judge_evaluation",
            {
                "task_id": task.id,
                "status": evaluation.status.value,
                "disagreement": evaluation.disagreement,
                "judge_cost_usd": judge_cost,
                "usage": usage,
            },
        )
        return effective_valid, effective_feedback, meta

    async def _validate(
        self, task: AgentTask, output: str, ctx: _RunContext
    ) -> tuple[bool, str]:
        hook = task.validate or self.validator
        if hook is None:
            return True, ""
        try:
            result = await _maybe_await(hook(output, task))
        except TypeError:
            try:
                result = await _maybe_await(hook(output))
            except Exception as exc:
                return False, f"validation error: {exc}"
        except Exception as exc:
            return False, f"validation error: {exc}"
        if result is None or result is True:
            return True, ""
        if result is False:
            return False, "validation failed"
        if isinstance(result, str):
            return False, result
        valid = _field(result, "valid", "ok", "passed", default=True)
        feedback = _field(result, "feedback", "error", "message", default="validation failed")
        return bool(valid), str(feedback or "validation failed")

    # ------------------------------------------------------------------
    # Conditional execution and bounded plan revisions
    # ------------------------------------------------------------------

    _CONDITION_RE = re.compile(
        r"^\s*(?P<task>[A-Za-z0-9_.:-]+)\.(?P<field>status|state|validated|valid|output)"
        r"\s*(?P<op>==|!=|=)\s*(?P<value>.+?)\s*$",
        re.I,
    )
    _NON_RETRYABLE_MARKERS = (
        "budget", "max_cost", "cap exceeded", "cancel", "timeout", "max duration",
    )
    _RETRYABLE_MARKERS = (
        ("syntax_error", ("syntax error", "code_compiles", "python compile")),
        ("invalid_json", ("invalid json", "schema violation", "structured_output", "json parse")),
        ("incomplete_output", ("output is empty", "too short", "completeness", "placeholder")),
        ("missing_citations", ("citation", "source", "as an ai", "unsupported claim")),
        ("numeric_inconsistency", ("arithmetic", "total", "percent", "currency", "unit")),
        ("instruction_violation", ("max words", "required section", "jargon", "tone")),
        ("validation_failed", ("validation failed", "validation error")),
    )

    @classmethod
    def _retryable_category(cls, reason: Any) -> Optional[str]:
        text = str(reason or "").lower()
        if any(marker in text for marker in cls._NON_RETRYABLE_MARKERS):
            return None
        for category, markers in cls._RETRYABLE_MARKERS:
            if any(marker in text for marker in markers):
                return category
        return None

    def _condition_holds(
        self, task: AgentTask, ctx: OrchestrationContext
    ) -> tuple[bool, str]:
        """Evaluate a bounded ``when`` predicate against completed task state.

        Supported form: ``<task>.<status|validated|output> == <value>`` (also
        ``!=``), where ``<task>`` may be the literal ``dep`` meaning "any
        declared dependency". Conditions are never executed as Python: every
        token is parsed and compared as data.
        """
        expression = str(task.when or "").strip()
        if not expression:
            return True, "no condition"
        if expression.lower().startswith("not "):
            enabled, reason = self._condition_holds(
                AgentTask(id=task.id, when=expression[4:].strip()), ctx
            )
            return (not enabled), f"not ({reason})"
        match = self._CONDITION_RE.match(expression)
        if not match:
            self._emit(
                "condition_evaluated",
                {"task_id": task.id, "when": expression, "result": True, "error": "unparseable"},
            )
            return True, f"unparseable condition treated as true: {expression}"
        ref = match.group("task")
        field = match.group("field").lower()
        op = match.group("op")
        raw_value = match.group("value").strip().strip("'\"")
        expected: Any = raw_value
        if field in ("validated", "valid"):
            expected = raw_value.lower() in ("true", "1", "yes")
        elif field in ("status", "state"):
            expected = raw_value.lower()
        if ref.lower() == "dep":
            ids = [d for d in task.depends_on if d in ctx.task_status]
            if not ids:
                ids = list(ctx.task_status)
        elif ref in ctx.task_status:
            ids = [ref]
        else:
            ids = [tid for tid in ctx.task_status if tid.startswith(f"{ref}.")]
        observed = [self._condition_value(ctx.task_status[tid], field, ctx, tid) for tid in ids]
        def compare(value: Any) -> bool:
            if op in ("==", "="):
                return value == expected
            return value != expected
        enabled = any(compare(value) for value in observed) if observed else True
        reason = (
            f"{expression} (observed: {observed or 'no completed dependency state'})"
        )
        self._emit(
            "condition_evaluated",
            {"task_id": task.id, "when": expression, "result": enabled, "observed": observed},
        )
        return bool(enabled), reason

    @staticmethod
    def _condition_value(state: Mapping[str, Any], field: str, ctx: OrchestrationContext, task_id: str) -> Any:
        if field in ("validated", "valid"):
            return bool(state.get("validated"))
        if field in ("status", "state"):
            return str(state.get("status") or "UNKNOWN").lower()
        return str(ctx.outputs.get(task_id, ""))

    def replan(
        self,
        failed_task: Any,
        reason: Any,
        *,
        ctx: Optional[OrchestrationContext] = None,
    ) -> Optional[AgentTask]:
        """Add one bounded remediation task for a retryable validation failure.

        Hard caps: at most one revision per failed task and at most three per
        run. The returned task depends on the failed task and is scheduled in a
        later batch; this method never recurses or starts a nested run.
        """
        task = failed_task if isinstance(failed_task, AgentTask) else AgentTask.coerce(failed_task)
        category = self._retryable_category(reason)
        # A remediation of a remediation still counts against the *original*
        # task: this prevents an endless chain of "fix the fix" revisions.
        source_id = str(task.metadata.get("remediation_of") or task.id)
        new_id = f"{source_id}_remediation"
        if category is None:
            self._emit(
                "replan_blocked",
                {"task_id": source_id, "reason": str(reason), "cause": "non_retryable"},
            )
            return None
        if ctx is not None:
            used_batches = int(ctx.metadata.get("_batches_executed", 0))
            if used_batches + 1 > self.max_depth:
                self._emit(
                    "replan_blocked",
                    {"task_id": source_id, "reason": str(reason), "cause": "max_depth"},
                )
                return None
        if self._replans_by_task.get(source_id, 0) >= MAX_REPLANS_PER_TASK:
            self._emit(
                "replan_blocked",
                {"task_id": source_id, "reason": str(reason), "cause": "max_replans_per_task"},
            )
            return None
        if sum(self._replans_by_task.values()) >= MAX_REPLANS_PER_RUN:
            self._emit(
                "replan_blocked",
                {"task_id": source_id, "reason": str(reason), "cause": "max_replans_per_run"},
            )
            return None
        text = (
            f"REMEDIATION of task {source_id} ({task.role}): validation failed "
            f"({category}): {str(reason)[:500]}. Original instruction: {task.task}\n"
            "Use the upstream_outputs in the handoff message to correct exactly "
            "the failing aspect, and return a complete deliverable."
        )
        metadata = dict(task.metadata)
        metadata.update(
            {
                "remediation_of": source_id,
                "failure_category": category,
                "failure_reason": str(reason)[:500],
            }
        )
        remediation = AgentTask(
            id=new_id,
            role=task.role,
            task=text,
            system_prompt=task.system_prompt,
            model_id=task.model_id,
            tools_allowed=list(task.tools_allowed),
            depends_on=list(task.depends_on) + [source_id],
            when=None,
            max_retries=0,
            validate=task.validate,
            alternate_models=list(task.alternate_models),
            estimated_cost_usd=task.estimated_cost_usd,
            depth=min(task.depth + 1, self.max_depth),
            metadata=metadata,
        )
        self._replans_by_task[source_id] = self._replans_by_task.get(source_id, 0) + 1
        self._revisions.append(
            {
                "failed_task": source_id,
                "task_id": new_id,
                "reason": str(reason)[:500],
                "category": category,
            }
        )
        self._emit(
            "plan_revision",
            {
                "task_id": source_id,
                "new_task_id": new_id,
                "reason": str(reason)[:500],
                "category": category,
                "replans_used": sum(self._replans_by_task.values()),
            },
        )
        return remediation

    def _account(
        self,
        task: AgentTask,
        run: AgentRun,
        ctx: _RunContext,
        cost: float,
        input_tokens: Optional[int],
        output_tokens: Optional[int],
        *,
        kind: str = "agent_chat",
    ) -> None:
        cost = float(cost or 0.0)
        max_cost = ctx.budget.get("max_cost_usd")
        if max_cost is not None and ctx.spent_usd + cost > float(max_cost) + 1e-9:
            raise CapExceeded(
                f"Task {task.id} would exceed max cost ${float(max_cost)}",
                cap="max_cost_usd", limit=float(max_cost),
            )
        ctx.spent_usd += cost
        ctx.total_tokens += int(input_tokens or 0) + int(output_tokens or 0)
        run.cost_usd += cost
        run.input_tokens = input_tokens
        run.output_tokens = output_tokens
        if self.usage is not None:
            try:
                self.usage.record_usage(
                    session=ctx.metadata.get("db_session"),
                    org_id=ctx.metadata.get("org_id"),
                    user_id=ctx.metadata.get("user_id"),
                    provider=ctx.metadata.get("provider"),
                    model_id=run.model_id,
                    session_id=ctx.metadata.get("session_id"),
                    task_id=task.id,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cost_usd=cost,
                    kind=kind,
                )
            except Exception as exc:
                self._emit(
                    "usage_error",
                    {"task_id": task.id, "error": f"{type(exc).__name__}: {exc}"},
                )

    async def _cancelled(self, ctx: _RunContext) -> bool:
        if ctx.cancel_event is not None and ctx.cancel_event.is_set():
            return True
        if ctx.cancel_check is None:
            return False
        try:
            return bool(await _maybe_await(ctx.cancel_check()))
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Response / usage extraction (duck-typed: dict, object, pydantic)
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_text(response: Any) -> str:
        if response is None:
            return ""
        if hasattr(response, "model_dump"):
            response = response.model_dump()
        if isinstance(response, str):
            return response
        if isinstance(response, Mapping):
            for key in ("content", "text", "output", "result", "answer", "response"):
                if key in response and isinstance(response[key], str):
                    return response[key]
            choices = response.get("choices")
            if choices:
                first = choices[0]
                msg = _field(first, "message", default=first)
                return str(_field(msg, "content", "text", default="") or "")
            for key in ("content", "text", "output", "result"):
                if key in response:
                    return str(response[key])
            return str(response)
        for attr in ("content", "text", "output", "result", "answer"):
            if hasattr(response, attr):
                return str(getattr(response, attr))
        message = getattr(response, "message", None)
        if message is not None:
            return str(_field(message, "content", "text", default="") or "")
        choices = getattr(response, "choices", None)
        if choices:
            return str(_field(choices[0], "message", default=choices[0]))
        return str(response)

    @staticmethod
    def _extract_usage(response: Any) -> tuple[float, Optional[int], Optional[int]]:
        """Read usage from dicts, pydantic models and plain provider objects.

        Provider adapters (including MockProvider) expose token counts directly
        on the response object without a nested ``usage`` mapping. Those fields
        are part of the provider contract and must be accounted for, otherwise a
        successful chat would be billed as zero tokens. When a provider does not
        expose token counts, ``None`` is returned (never ``0``) so callers can
        distinguish "unknown" from "zero tokens".
        """
        direct_cost: Any = None
        direct_input: Any = None
        direct_output: Any = None
        direct_cached: Any = None
        if hasattr(response, "model_dump"):
            response = response.model_dump()
        if isinstance(response, Mapping):
            usage = response.get("usage") or response.get("meta") or {}
            direct_cost = _field(
                response, "cost_usd", "total_cost_usd", "cost", default=None
            )
            direct_input = _field(response, "input_tokens", "prompt_tokens", default=None)
            direct_output = _field(
                response, "output_tokens", "completion_tokens", default=None
            )
            direct_cached = _field(response, "cached_tokens", default=None)
        else:
            usage = getattr(response, "usage", None) or getattr(response, "meta", None) or {}
            direct_cost = getattr(response, "cost_usd", None)
            direct_input = getattr(response, "input_tokens", None)
            direct_output = getattr(response, "output_tokens", None)
            direct_cached = getattr(response, "cached_tokens", None)
        cost = _field(usage, "cost_usd", "total_cost", "cost", default=direct_cost)
        input_tokens = _field(
            usage, "input_tokens", "prompt_tokens", default=direct_input
        )
        output_tokens = _field(
            usage, "output_tokens", "completion_tokens", default=direct_output
        )
        # Cached tokens are accounted for in the usage record by callers that
        # expose them; keep them here for completeness of the extracted tuple.
        _field(usage, "cached_tokens", default=direct_cached)
        try:
            cost_val = float(cost) if cost is not None else 0.0
        except (TypeError, ValueError):
            cost_val = 0.0
        try:
            in_val = None if input_tokens is None else int(input_tokens)
        except (TypeError, ValueError):
            in_val = None
        try:
            out_val = None if output_tokens is None else int(output_tokens)
        except (TypeError, ValueError):
            out_val = None
        return cost_val, in_val, out_val

    # ------------------------------------------------------------------
    # Artifact sharing / progress
    # ------------------------------------------------------------------

    def _shared_artifacts(self) -> Optional[dict]:
        artifacts = getattr(self.tools, "artifacts", None)
        return artifacts if isinstance(artifacts, dict) else None

    def _merge_artifacts(self, artifacts: dict) -> None:
        shared = self._shared_artifacts()
        if shared is not None:
            shared.update(artifacts)

    def _emit(self, event_type: str, payload: Any) -> None:
        safe_payload = _jsonable(payload)
        self.events.append(
            {
                "event_type": event_type,
                "payload": safe_payload,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )
        emitters = [self.progress_callback, *_RUN_EMITTERS.get()]
        for emitter in emitters:
            if emitter is None:
                continue
            callback = getattr(emitter, "emit", emitter)
            try:
                result = callback(event_type, safe_payload)
                if inspect.isawaitable(result):
                    # Fire-and-forget async SSE bridges; failures are recorded.
                    task = asyncio.create_task(result)
                    task.add_done_callback(
                        lambda t: self.emit_errors.append(str(t.exception()))
                        if not t.cancelled() and t.exception()
                        else None
                    )
            except Exception as exc:
                self.emit_errors.append(f"{type(exc).__name__}: {exc}")


__all__ = [
    "AgentOrchestrator",
    "AgentTask",
    "AgentRun",
    "OrchestrationContext",
    "UPSTREAM_OUTPUT_CHARS",
    "TRUNCATION_MARKER",
    "MAX_REPLANS_PER_TASK",
    "MAX_REPLANS_PER_RUN",
    "AgentState",
    "OrchestrationResult",
    "OrchestrationError",
    "CapExceeded",
    "ExecutionCancelled",
    "VALID_TRANSITIONS",
    "MODE_ALIASES",
    "MAX_AGENTS",
    "MAX_DEPTH",
    "MAX_DURATION_S",
    "MAX_RETRIES_CAP",
    "DEFAULT_MAX_PARALLEL",
]
