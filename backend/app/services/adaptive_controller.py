"""Bounded, auditable adaptive re-planning controller.

The controller observes one completed/failed task and may revise the *pending*
part of a plan.  Completed (more generally terminal) tasks are immutable.  All
actions are bounded: at most ``max_replans`` revisions, at most
``max_added_tasks`` added tasks, and rerouting only goes through the injected
router/ranker callable.  A single lock makes the revision counter and the
attached revision history safe under concurrent reassessment.
"""

from __future__ import annotations

import re
import threading
from typing import Any, Callable, Mapping, TypedDict

from .planner import TERMINAL_TASK_STATUSES, validate_dag

DEGRADED_HEALTH = frozenset({"degraded", "down", "unhealthy", "failed", "error", "stalled"})
PENDING_STATUSES = frozenset({"", "queued", "pending", "preparing", "running", "retrying"})


class Revision(TypedDict):
    """Frozen-shape revision record attached to ``plan["revisions"]``."""

    revision: int
    changes: list[dict[str, Any]]
    requires_approval: bool
    reason: str


def _field(obj: Any, names: tuple[str, ...], default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        for name in names:
            if name in obj and obj[name] is not None:
                return obj[name]
        return default
    for name in names:
        value = getattr(obj, name, None)
        if value is not None:
            return value
    return default


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and number not in (float("inf"), float("-inf")) else None


def _task_dict(task: Any) -> dict[str, Any]:
    if isinstance(task, Mapping):
        return dict(task)
    if hasattr(task, "model_dump"):
        return dict(task.model_dump())
    if hasattr(task, "to_dict"):
        return dict(task.to_dict())
    return dict(getattr(task, "__dict__", {}))


def _status(task: Mapping[str, Any]) -> str:
    return str(task.get("status") or task.get("state") or "").strip().lower()


def _is_terminal(task: Mapping[str, Any]) -> bool:
    return _status(task) in TERMINAL_TASK_STATUSES


def _is_pending(task: Mapping[str, Any]) -> bool:
    return (not _is_terminal(task)) and _status(task) in PENDING_STATUSES


def _task_id(task: Mapping[str, Any]) -> str:
    return str(task.get("id") or task.get("task_id") or "")


_SLUG_RE = re.compile(r"[^a-z0-9]+")


class AdaptiveController:
    """Reassess a plan after a task observation and return a bounded revision."""

    def __init__(
        self,
        *,
        max_replans: int = 3,
        max_added_tasks: int = 2,
        budget_remaining: float | None = None,
        router: Callable[..., Any] | None = None,
        estimator: Any | None = None,
    ) -> None:
        self.max_replans = max(0, int(max_replans))
        self.max_added_tasks = max(0, int(max_added_tasks))
        self.initial_budget = _number(budget_remaining)
        self.router = router
        self.estimator = estimator
        self._lock = threading.Lock()
        self._revision_count = 0
        self._added_count = 0

    @property
    def revision_count(self) -> int:
        with self._lock:
            return self._revision_count

    @property
    def added_task_count(self) -> int:
        with self._lock:
            return self._added_count

    # -- trigger detection -------------------------------------------------- #

    @staticmethod
    def _triggers(observation: Mapping[str, Any]) -> list[str]:
        found: list[str] = []
        error = str(observation.get("error") or "").lower()
        validation = observation.get("validation") or {}
        if not isinstance(validation, Mapping):
            validation = {"feedback": str(validation)}
        feedback = str(
            _field(validation, ("feedback", "message", "reason", "error"), "") or ""
        ).lower()
        status = str(_field(validation, ("status", "state"), "") or "").upper()
        combined = f"{error} {feedback}"

        missing_markers = (
            "missing capability",
            "missing_capability",
            "no capability",
            "capability not found",
            "unsupported capability",
            "does not support",
            "unknown capability",
        )
        if any(marker in combined for marker in missing_markers) or bool(
            observation.get("missing_capability")
        ):
            found.append("missing_capability")

        if status == "FAILED" and (
            bool(validation.get("hard_checks"))
            or bool(validation.get("hard"))
            or bool(validation.get("fundamental"))
            or any(
                marker in combined
                for marker in ("fundamental", "hard check", "unrecoverable", "irreconcilable")
            )
        ):
            found.append("validation_fundamental")

        health = _field(observation, ("health", "provider_health"), None)
        if (
            health is False
            or str(health or "").strip().lower() in DEGRADED_HEALTH
            or bool(observation.get("provider_degraded"))
        ):
            found.append("provider_degraded")

        if bool(observation.get("budget_changed")):
            found.append("budget_changed")

        estimated = _number(
            _field(observation, ("estimated_output_tokens", "expected_output_tokens"), None)
        )
        actual = _number(observation.get("output_tokens"))
        if estimated is not None and actual is not None and estimated > 0 and actual > 1.5 * estimated:
            found.append("unexpected_complexity")
        elif bool(observation.get("unexpected_complexity")):
            found.append("unexpected_complexity")

        if bool(observation.get("new_dependency")) or "new dependency" in combined:
            found.append("new_dependency")

        if (
            bool(observation.get("tool_surprise"))
            or "unexpected tool" in combined
            or "tool_surprise" in combined
        ):
            found.append("tool_surprise")
        return found

    # -- routing ------------------------------------------------------------ #

    def _route(self, task: Mapping[str, Any], reason: str) -> str | None:
        """Call the injected router only; never invent a destination itself."""
        if self.router is None:
            return None
        info = {
            "reason": reason,
            "task_id": _task_id(task),
            "role": _field(task, ("agent_role", "role"), "worker"),
        }
        result: Any = None
        last_error: BaseException | None = None
        for args in ((task, reason, info), (task, reason), (task,)):
            try:
                result = self.router(*args)
                break
            except TypeError as exc:
                last_error = exc
        if last_error is not None and result is None:
            return None
        if isinstance(result, str):
            return result or None
        if isinstance(result, Mapping):
            for key in ("model_id", "reassign_to", "model", "target"):
                value = result.get(key)
                if isinstance(value, str) and value:
                    return value
        return None

    # -- plan helpers ------------------------------------------------------- #

    @staticmethod
    def _plan_view(plan: Any) -> dict[str, Any]:
        if isinstance(plan, Mapping):
            return dict(plan)
        if hasattr(plan, "model_dump"):
            return dict(plan.model_dump())
        return dict(getattr(plan, "__dict__", {}))

    @staticmethod
    def _attach(plan: Any, view: dict[str, Any]) -> None:
        """Keep ``plan["revisions"]`` / version visible on the caller's plan."""
        if isinstance(plan, dict):
            plan["revisions"] = list(view.get("revisions") or [])
            plan["plan_version"] = int(view.get("plan_version", 1) or 1)
            return
        for key in ("revisions", "plan_version"):
            if hasattr(plan, key):
                try:
                    setattr(plan, key, view.get(key))
                except Exception:
                    pass

    @staticmethod
    def _would_cycle(tasks: list[dict[str, Any]], task_id: str, deps: list[str]) -> bool:
        probe: list[dict[str, Any]] = []
        for task in tasks:
            item = dict(task)
            if str(item.get("id")) == task_id:
                item["dependencies"] = list(deps)
                item["depends_on"] = list(deps)
            probe.append(item)
        try:
            validate_dag(probe)
        except ValueError:
            return True
        return False

    @staticmethod
    def _duplicates(pending: list[dict[str, Any]]) -> list[str]:
        seen: dict[tuple[Any, ...], str] = {}
        duplicates: list[str] = []
        for task in pending:
            key = (
                str(_field(task, ("description", "task"), "") or "").strip().lower(),
                str(_field(task, ("agent_role", "role"), "") or "").strip().lower(),
                tuple(sorted(str(cap) for cap in (_field(task, ("capabilities",), []) or []))),
            )
            if key in seen:
                duplicates.append(_task_id(task))
            else:
                seen[key] = _task_id(task)
        return [task_id for task_id in duplicates if task_id]

    def _new_task(
        self,
        *,
        observation: Mapping[str, Any],
        task: Mapping[str, Any],
        triggers: list[str],
        number: int,
        added: int,
    ) -> dict[str, Any]:
        template = _field(observation, ("add_task", "new_task", "remediation_task"), None)
        data = dict(template) if isinstance(template, Mapping) else {}
        error = str(observation.get("error") or "")
        feedback = str(_field(observation.get("validation") or {}, ("feedback", "message"), "") or "")
        reason = (error or feedback or ", ".join(triggers) or "adaptive follow-up")[:400]
        capability = str(observation.get("missing_capability") or "").strip()
        slug = _SLUG_RE.sub("_", (capability or triggers[0] if triggers else "adaptive")).strip("_")
        generated_id = f"adaptive_{number}_{slug}_{added + 1}"
        budget = _number(data.get("budget")) or _number(observation.get("added_cost_usd")) or 0.01
        data.setdefault("id", generated_id)
        data.setdefault(
            "description",
            f"Adaptive follow-up for {_task_id(task) or 'the current task'}: {reason}",
        )
        data.setdefault("capabilities", [capability] if capability else [])
        data.setdefault("agent_role", "worker")
        data.setdefault("dependencies", [_task_id(task)] if _task_id(task) else [])
        data.setdefault("inputs", {})
        data.setdefault("expected_output", "adaptive remediation deliverable")
        data.setdefault("acceptance_criteria", [])
        data.setdefault("budget", max(0.01, budget))
        data.setdefault("timeout_s", 120)
        data.setdefault("status", "PENDING")
        data["id"] = str(data["id"])
        return data

    # -- public API --------------------------------------------------------- #

    def reassess(
        self,
        *,
        plan: Any,
        task: Any,
        observation: Mapping[str, Any] | None,
        remaining_budget: float | None,
    ) -> Revision:
        """Assess ``observation`` and return a bounded revision record.

        The returned record is also appended to ``plan["revisions"]`` and the
        plan version is incremented.  With no actionable trigger this is a
        no-op revision (empty ``changes``, counter unchanged).
        """
        observation = dict(observation or {})
        view = self._plan_view(plan)
        tasks = [_task_dict(item) for item in (view.get("tasks") or [])]
        current = _task_dict(task)
        current_id = _task_id(current)
        pending = [item for item in tasks if _is_pending(item)]
        terminal_ids = {_task_id(item) for item in tasks if _is_terminal(item)}
        if current_id and not _is_terminal(current):
            terminal_ids.add(current_id)
        pending = [item for item in pending if _task_id(item) not in terminal_ids]

        triggers = self._triggers(observation)
        reference_budget = (
            self.initial_budget
            or _number(view.get("estimated_budget_usd"))
            or _number(view.get("budget"))
            or _number(observation.get("budget"))
        )
        remaining = _number(remaining_budget)
        if (
            reference_budget
            and reference_budget > 0
            and remaining is not None
            and remaining < 0.30 * reference_budget
        ):
            if "budget_changed" not in triggers:
                triggers.append("budget_changed")

        changes: list[dict[str, Any]] = []
        scope_change = False
        added_cost_total = 0.0

        with self._lock:
            used = self._revision_count
            added = self._added_count
            number = used + 1
            add_slots = max(0, self.max_added_tasks - added)

            if "missing_capability" in triggers or "unexpected_complexity" in triggers or "validation_fundamental" in triggers:
                if add_slots > 0:
                    new_task = self._new_task(
                        observation=observation,
                        task=current,
                        triggers=triggers,
                        number=number,
                        added=added,
                    )
                    changes.append(
                        {"type": "add_task", "detail": {"task": new_task, "triggers": triggers}}
                    )
                    added_cost_total += float(new_task.get("budget") or 0.0)
                    add_slots -= 1
                    if "validation_fundamental" in triggers:
                        scope_change = True

            reroute_reason = ", ".join(
                trigger for trigger in ("provider_degraded", "tool_surprise") if trigger in triggers
            )
            if reroute_reason:
                for pending_task in pending:
                    model = self._route(pending_task, reroute_reason)
                    if model:
                        changes.append(
                            {
                                "type": "reroute",
                                "detail": {
                                    "task_id": _task_id(pending_task),
                                    "model_id": model,
                                    "reason": reroute_reason,
                                },
                            }
                        )

            if "new_dependency" in triggers:
                updates = observation.get("update_deps") or {}
                if isinstance(updates, Mapping):
                    for target_id, raw_deps in updates.items():
                        target_id = str(target_id)
                        if target_id in terminal_ids:
                            continue
                        deps = [str(dep) for dep in (list(raw_deps) if isinstance(raw_deps, (list, tuple)) else [raw_deps])]
                        if self._would_cycle(tasks, target_id, deps):
                            changes.append(
                                {
                                    "type": "note",
                                    "detail": {
                                        "task_id": target_id,
                                        "reason": "cycle rejected: dependency update skipped",
                                    },
                                }
                            )
                            continue
                        changes.append(
                            {
                                "type": "update_deps",
                                "detail": {"task_id": target_id, "dependencies": deps},
                            }
                        )
                        scope_change = True

            # Deduplication is always safe (pending tasks only).
            for duplicate_id in self._duplicates(pending):
                changes.append(
                    {
                        "type": "drop_task",
                        "detail": {
                            "task_id": duplicate_id,
                            "reason": "redundant pending duplicate",
                        },
                    }
                )

            if not changes:
                revision: Revision = {
                    "revision": used,
                    "changes": [],
                    "requires_approval": False,
                    "reason": "no adaptation required",
                }
                return revision

            if used >= self.max_replans:
                revision: Revision = {
                    "revision": used,
                    "changes": [],
                    "requires_approval": False,
                    "reason": f"max_replans cap reached ({self.max_replans})",
                }
                return revision

            added_cost = _number(observation.get("added_cost_usd"))
            if added_cost is None:
                added_cost = added_cost_total
            requires_approval = bool(scope_change) or bool(
                reference_budget
                and reference_budget > 0
                and added_cost > 0.10 * reference_budget
            )

            self._revision_count = number
            self._added_count = added + (1 if any(c["type"] == "add_task" for c in changes) else 0)

        reason_summary = ", ".join(triggers) if triggers else "adaptive"
        action_summary = ", ".join(
            f"{change['type']}:{_task_id(change.get('detail') or {}) or 'n/a'}"
            for change in changes
        )
        revision = {
            "revision": number,
            "changes": changes,
            "requires_approval": requires_approval,
            "reason": f"{reason_summary} -> {action_summary}",
        }
        history = list(view.get("revisions") or [])
        history.append(revision)
        view["revisions"] = history
        view["plan_version"] = int(view.get("plan_version", 1) or 1) + 1
        self._attach(plan, view)
        return revision


__all__ = ["AdaptiveController", "Revision", "DEGRADED_HEALTH", "PENDING_STATUSES"]
