"""In-process execution worker (DB polling, no RQ/Celery dependency).

The worker never imports SQLAlchemy models. It talks to a duck-typed *store*
whose record shapes are::

    execution: {
      "id", "status", "job_token", "worker_id", "prompt",
      "payload": {...}, "plan": {...}, "result": {...}, "error",
      "attempts", "created_at", "updated_at", "heartbeat_at"
    }
    execution_event: {"id", "execution_id", "event_type", "payload", "created_at"}
    checkpoint: {"task_id", "state", "output", "error"}

Default :class:`SqlAlchemyExecutionStore` uses SQL text statements so it does
not depend on ``app.models``; table names / statements are configurable to
match the DB subagent's schema.

Idempotency / concurrency: claiming is a compare-and-swap on
``(job_token, status='QUEUED')``; a new token is written atomically. Every
subsequent write is guarded by the owned token, so a stale worker cannot
overwrite a reclaimed execution. Cancel is detected from the current status.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Iterator, Mapping, Optional, Sequence

from ..services.orchestration import (
    ExecutionCancelled,
    MULTI_MODEL_MULTI,
    SAME_MODEL_MULTI,
    SINGLE,
    AgentOrchestrator,
)

# Statuses considered "in flight" for crash recovery.
IN_FLIGHT_STATUSES: tuple[str, ...] = (
    "ANALYZING", "PLANNING", "ROUTING", "RUNNING", "VALIDATING",
)
LIFECYCLE: tuple[str, ...] = (
    "ANALYZING", "PLANNING", "ROUTING", "RUNNING", "VALIDATING",
    "COMPLETED", "FAILED", "CANCELLED",
)


class WorkerError(Exception):
    """Base worker error."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _value(value: Any) -> str:
    raw = getattr(value, "value", value)
    return str(raw or "").strip().upper()


def _json(value: Any) -> str:
    def default(obj: Any) -> str:
        return str(obj)

    return json.dumps(value, default=default, ensure_ascii=False)


def _parse(value: Any, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (ValueError, TypeError):
            return value
    return value


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


async def _call_hook(hook: Optional[Callable[..., Any]], *args: Any, **kwargs: Any) -> Any:
    """Call a service hook with only the positional/keyword params it accepts."""
    if hook is None:
        return None
    try:
        sig = inspect.signature(hook)
    except (TypeError, ValueError):
        return await _maybe_await(hook(*args, **kwargs))
    params = list(sig.parameters.values())
    accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params)
    selected = []
    for value, param in zip(args, params):
        if param.kind == inspect.Parameter.VAR_KEYWORD:
            break
        selected.append(value)
    call_kwargs = {
        k: v
        for k, v in kwargs.items()
        if k in sig.parameters or accepts_kwargs
    }
    return await _maybe_await(hook(*selected, **call_kwargs))


# ---------------------------------------------------------------------------
# Stores (duck-typed)
# ---------------------------------------------------------------------------


class InMemoryExecutionStore:
    """Process-local store for tests / single-process MVP."""

    def __init__(self) -> None:
        self.executions: dict[str, dict] = {}
        self.events: list[dict] = []
        self.checkpoints: dict[str, dict[str, dict]] = {}

    def seed(self, execution: Mapping[str, Any]) -> dict:
        record = dict(execution)
        record.setdefault("status", "QUEUED")
        record.setdefault("job_token", str(uuid.uuid4()))
        record.setdefault("created_at", _now())
        self.executions[str(record["id"])] = record
        return dict(record)

    def fetch_queued(self, limit: int = 5) -> list[dict]:
        rows = [r for r in self.executions.values() if r.get("status") == "QUEUED"]
        rows.sort(key=lambda r: (str(r.get("created_at")), str(r.get("id"))))
        return [dict(r) for r in rows[:limit]]

    def claim(
        self, execution_id: Any, expected_token: Any, new_token: str, worker_id: str
    ) -> bool:
        rec = self.executions.get(str(execution_id))
        if not rec or rec.get("status") != "QUEUED":
            return False
        if str(rec.get("job_token") or "") != str(expected_token or ""):
            return False
        rec.update(
            {
                "status": "ANALYZING",
                "job_token": new_token,
                "worker_id": worker_id,
                "heartbeat_at": _now(),
                "updated_at": _now(),
            }
        )
        return True

    def get(self, execution_id: Any) -> Optional[dict]:
        rec = self.executions.get(str(execution_id))
        return dict(rec) if rec else None

    def set_status(
        self, execution_id: Any, token: Any, status: str, patch: Optional[dict] = None
    ) -> bool:
        rec = self.executions.get(str(execution_id))
        if not rec or str(rec.get("job_token") or "") != str(token or ""):
            return False
        if rec.get("status") == "CANCELLED":
            return False
        rec["status"] = status
        rec["updated_at"] = _now()
        rec["heartbeat_at"] = _now()
        if patch:
            rec.update(patch)
        return True

    def is_cancelled(self, execution_id: Any, token: Any = None) -> bool:
        rec = self.executions.get(str(execution_id))
        return bool(rec and rec.get("status") == "CANCELLED")

    def add_event(
        self, execution_id: Any, token: Any, event_type: str, payload: Any
    ) -> None:
        self.events.append(
            {
                "id": str(uuid.uuid4()),
                "execution_id": str(execution_id),
                "event_type": event_type,
                "payload": payload,
                "created_at": _now(),
            }
        )

    def save_checkpoint(
        self,
        execution_id: Any,
        token: Any,
        task_id: str,
        state: str,
        output: Any = None,
        error: Any = None,
    ) -> None:
        per_exec = self.checkpoints.setdefault(str(execution_id), {})
        per_exec[str(task_id)] = {
            "task_id": str(task_id),
            "state": state,
            "output": output,
            "error": error,
            "updated_at": _now(),
        }

    def get_checkpoints(self, execution_id: Any) -> dict:
        return dict(self.checkpoints.get(str(execution_id), {}))

    def requeue_orphaned(
        self,
        worker_id: str,
        stale_before: str,
        statuses: Sequence[str] = IN_FLIGHT_STATUSES,
    ) -> list[str]:
        requeued: list[str] = []
        for rec in self.executions.values():
            if rec.get("status") not in statuses:
                continue
            owner = rec.get("worker_id")
            heartbeat = str(rec.get("heartbeat_at") or "")
            if owner and owner == worker_id and heartbeat >= stale_before:
                continue
            rec["status"] = "QUEUED"
            rec["worker_id"] = None
            rec["attempts"] = int(rec.get("attempts") or 0) + 1
            rec["updated_at"] = _now()
            requeued.append(str(rec["id"]))
        return requeued


class SqlAlchemyExecutionStore:
    """SQL-text store. No model imports; statements/names are configurable."""

    DEFAULT_SQL: dict[str, str] = {
        "fetch_queued": (
            "SELECT id, status, job_token, worker_id, prompt, payload, plan, "
            "result, error, attempts, created_at, updated_at, heartbeat_at "
            "FROM executions WHERE status = 'QUEUED' "
            "ORDER BY created_at, id LIMIT :limit"
        ),
        "claim": (
            "UPDATE executions SET status='ANALYZING', worker_id=:worker_id, "
            "job_token=:new_token, heartbeat_at=:now, updated_at=:now "
            "WHERE id=:id AND job_token=:expected AND status='QUEUED'"
        ),
        "get": "SELECT * FROM executions WHERE id=:id",
        "add_event": (
            "INSERT INTO execution_events "
            "(id, execution_id, event_type, payload, created_at) "
            "VALUES (:id, :execution_id, :event_type, :payload, :created_at)"
        ),
        "get_checkpoints": (
            "SELECT task_id, state, output, error FROM execution_checkpoints "
            "WHERE execution_id=:id"
        ),
        "add_checkpoint": (
            "INSERT INTO execution_checkpoints "
            "(id, execution_id, task_id, state, output, error, updated_at) "
            "VALUES (:id, :execution_id, :task_id, :state, :output, :error, :updated_at)"
        ),
        "upsert_checkpoint": (
            "UPDATE execution_checkpoints SET state=:state, output=:output, "
            "error=:error, updated_at=:updated_at "
            "WHERE execution_id=:execution_id AND task_id=:task_id"
        ),
        "find_orphaned": (
            "SELECT id, job_token FROM executions WHERE status IN :statuses "
            "AND (worker_id IS NULL OR worker_id != :worker_id "
            "OR heartbeat_at IS NULL OR heartbeat_at < :stale_before)"
        ),
        "requeue": (
            "UPDATE executions SET status='QUEUED', worker_id=NULL, "
            "attempts=COALESCE(attempts, 0) + 1, updated_at=:now "
            "WHERE id IN :ids AND status IN :statuses"
        ),
    }
    PATCH_COLUMNS = frozenset(
        {"result", "error", "finished_at", "payload", "plan", "attempts", "worker_id"}
    )

    def __init__(
        self,
        session_factory: Callable[[], Any],
        *,
        sql: Optional[Mapping[str, str]] = None,
        json_columns: Sequence[str] = ("payload", "plan", "result"),
    ) -> None:
        self.session_factory = session_factory
        self.sql = dict(self.DEFAULT_SQL)
        self.sql.update(dict(sql or {}))
        self.json_columns = set(json_columns)
        self.warnings: list[str] = []

    @contextmanager
    def _session(self) -> Iterator[Any]:
        session = self.session_factory()
        try:
            yield session
        finally:
            close = getattr(session, "close", None)
            if close:
                close()

    def _execute(self, statement: str, **params: Any) -> Any:
        from sqlalchemy import bindparam, text

        compiled = text(statement)
        # SQLAlchemy text() does not expand sequences in IN :param automatically.
        for name in ("statuses", "ids"):
            if f":{name}" in statement:
                compiled = compiled.bindparams(bindparam(name, expanding=True))
        with self._session() as session:
            result = session.execute(compiled, params)
            if hasattr(session, "commit"):
                session.commit()
            return result

    @staticmethod
    def _decode(row: Any) -> dict:
        if row is None:
            return {}
        data = dict(row._mapping) if hasattr(row, "_mapping") else dict(row)
        for key in ("payload", "plan", "result"):
            if key in data:
                data[key] = _parse(data[key], {})
        return data

    def fetch_queued(self, limit: int = 5) -> list[dict]:
        result = self._execute(self.sql["fetch_queued"], limit=int(limit))
        return [self._decode(row) for row in result.fetchall()]

    def claim(
        self, execution_id: Any, expected_token: Any, new_token: str, worker_id: str
    ) -> bool:
        result = self._execute(
            self.sql["claim"],
            id=str(execution_id),
            expected=str(expected_token or ""),
            new_token=new_token,
            worker_id=worker_id,
            now=_now(),
        )
        return int(getattr(result, "rowcount", 0) or 0) > 0

    def get(self, execution_id: Any) -> Optional[dict]:
        result = self._execute(self.sql["get"], id=str(execution_id))
        row = result.first()
        return self._decode(row) if row else None

    def set_status(
        self, execution_id: Any, token: Any, status: str, patch: Optional[dict] = None
    ) -> bool:
        from sqlalchemy import text

        columns = {"status": ":status", "updated_at": ":now", "heartbeat_at": ":now"}
        params: dict[str, Any] = {
            "id": str(execution_id),
            "token": str(token or ""),
            "status": status,
            "now": _now(),
        }
        for key, value in (patch or {}).items():
            if key not in self.PATCH_COLUMNS:
                continue
            columns[key] = f":{key}"
            params[key] = _json(value) if (
                key in self.json_columns and not isinstance(value, (str, int, float))
            ) else value
        assignments = ", ".join(f"{k}={v}" for k, v in columns.items())
        statement = (
            f"UPDATE executions SET {assignments} "
            "WHERE id=:id AND job_token=:token AND status != 'CANCELLED'"
        )
        with self._session() as session:
            result = session.execute(text(statement), params)
            if hasattr(session, "commit"):
                session.commit()
            return int(getattr(result, "rowcount", 0) or 0) > 0

    def is_cancelled(self, execution_id: Any, token: Any = None) -> bool:
        rec = self.get(execution_id)
        return bool(rec and rec.get("status") == "CANCELLED")

    def add_event(
        self, execution_id: Any, token: Any, event_type: str, payload: Any
    ) -> None:
        try:
            self._execute(
                self.sql["add_event"],
                id=str(uuid.uuid4()),
                execution_id=str(execution_id),
                event_type=event_type,
                payload=_json(payload) if not isinstance(payload, str) else payload,
                created_at=_now(),
            )
        except Exception as exc:
            self.warnings.append(f"add_event failed: {type(exc).__name__}: {exc}")

    def save_checkpoint(
        self,
        execution_id: Any,
        token: Any,
        task_id: str,
        state: str,
        output: Any = None,
        error: Any = None,
    ) -> None:
        try:
            now = _now()
            self._execute(
                self.sql["upsert_checkpoint"],
                execution_id=str(execution_id),
                task_id=str(task_id),
                state=state,
                output=output if isinstance(output, str) else _json(output),
                error=error if isinstance(error, str) else (error or ""),
                updated_at=now,
            )
            result = self._execute(
                self.sql["get_checkpoints"], id=str(execution_id)
            )
            if not any(row._mapping["task_id"] == str(task_id) for row in result.fetchall()):
                self._execute(
                    self.sql["add_checkpoint"],
                    id=str(uuid.uuid4()),
                    execution_id=str(execution_id),
                    task_id=str(task_id),
                    state=state,
                    output=output if isinstance(output, str) else _json(output),
                    error=error if isinstance(error, str) else (error or ""),
                    updated_at=now,
                )
        except Exception as exc:
            # Checkpoint table is optional in some deployments; never fail a run.
            self.warnings.append(f"save_checkpoint failed: {type(exc).__name__}: {exc}")

    def get_checkpoints(self, execution_id: Any) -> dict:
        try:
            result = self._execute(self.sql["get_checkpoints"], id=str(execution_id))
            out: dict[str, dict] = {}
            for row in result.fetchall():
                data = dict(row._mapping)
                out[str(data["task_id"])] = data
            return out
        except Exception as exc:
            self.warnings.append(f"get_checkpoints failed: {type(exc).__name__}: {exc}")
            return {}

    def requeue_orphaned(
        self,
        worker_id: str,
        stale_before: str,
        statuses: Sequence[str] = IN_FLIGHT_STATUSES,
    ) -> list[str]:
        found = self._execute(
            self.sql["find_orphaned"],
            statuses=tuple(statuses),
            worker_id=worker_id,
            stale_before=stale_before,
        ).fetchall()
        ids = [str(row._mapping["id"]) for row in found]
        if ids:
            self._execute(
                self.sql["requeue"],
                ids=tuple(ids),
                statuses=tuple(statuses),
                now=_now(),
            )
        return ids


@dataclass
class WorkerConfig:
    worker_id: str = field(default_factory=lambda: f"worker-{uuid.uuid4().hex[:8]}")
    poll_interval_s: float = 0.5
    batch_size: int = 5
    stale_after_s: float = 120.0

    def __post_init__(self) -> None:
        self.poll_interval_s = max(0.01, float(self.poll_interval_s))
        self.batch_size = max(1, min(int(self.batch_size), 50))
        self.stale_after_s = max(1.0, float(self.stale_after_s))


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------


class ExecutionWorker:
    """Polls, claims, runs and checkpoints executions in-process."""

    def __init__(
        self,
        db_session_factory: Optional[Callable[[], Any]] = None,
        orchestrator: Optional[AgentOrchestrator] = None,
        *,
        store: Optional[Any] = None,
        config: Optional[WorkerConfig] = None,
        analyzer: Optional[Callable[..., Any]] = None,
        planner: Optional[Callable[..., Any]] = None,
        router: Optional[Callable[..., Any]] = None,
        validator: Optional[Callable[..., Any]] = None,
    ) -> None:
        if store is None and db_session_factory is None:
            raise WorkerError("Provide a store or a db_session_factory")
        self.db_session_factory = db_session_factory
        self.orchestrator = orchestrator
        self.store = store or SqlAlchemyExecutionStore(db_session_factory)
        self.config = config or WorkerConfig()
        self.analyzer = analyzer
        self.planner = planner
        self.router = router
        self.validator = validator
        self.stop_requested = False

    # -- discovery / claim ---------------------------------------------------

    def poll_db_for_queued(self, limit: Optional[int] = None) -> list[dict]:
        """Fetch QUEUED rows and CAS-claim them with a fresh job token."""
        records = self.store.fetch_queued(limit or self.config.batch_size)
        claimed: list[dict] = []
        for record in records:
            expected = record.get("job_token")
            new_token = str(uuid.uuid4())
            execution_id = record.get("id")
            if not execution_id:
                continue
            if self.store.claim(
                execution_id, expected, new_token, self.config.worker_id
            ):
                updated = dict(record)
                updated["job_token"] = new_token
                updated["status"] = "ANALYZING"
                self.store.add_event(
                    execution_id,
                    new_token,
                    "CLAIMED",
                    {"worker_id": self.config.worker_id, "job_token": new_token},
                )
                claimed.append(updated)
        return claimed

    def recovery_on_startup(self) -> list[str]:
        """Requeue orphaned RUNNING/in-flight executions (keeps their token)."""
        cutoff = time.time() - self.config.stale_after_s
        stale_before = datetime.fromtimestamp(cutoff, timezone.utc).isoformat()
        ids = self.store.requeue_orphaned(
            self.config.worker_id, stale_before, IN_FLIGHT_STATUSES
        )
        for execution_id in ids:
            self.store.add_event(
                execution_id,
                None,
                "RECOVERED",
                {
                    "reason": "orphaned in-flight execution requeued",
                    "previous_worker": self.config.worker_id,
                },
            )
        return ids

    # -- lifecycle -----------------------------------------------------------

    def _is_cancelled(self, record: dict) -> bool:
        return self.store.is_cancelled(record.get("id"), record.get("job_token"))

    def _transition(
        self, record: dict, status: str, payload: Optional[dict] = None,
        patch: Optional[dict] = None,
    ) -> bool:
        execution_id = record.get("id")
        token = record.get("job_token")
        if self._is_cancelled(record):
            self.store.add_event(
                execution_id, token, "CANCELLED",
                {"reason": "cancel flag observed", "at_status": status},
            )
            return False
        ok = self.store.set_status(execution_id, token, status, patch)
        if ok:
            self.store.add_event(
                execution_id, token, status, payload or {"status": status}
            )
        return ok

    def _progress_handler(self, record: dict, cancel_event: asyncio.Event):
        def handler(event_type: str, payload: Any) -> None:
            execution_id = record.get("id")
            token = record.get("job_token")
            self.store.add_event(execution_id, token, f"agent:{event_type}", payload)
            if self._is_cancelled(record):
                cancel_event.set()
                return
            task_id = payload.get("task_id") if isinstance(payload, Mapping) else None
            if not task_id:
                return
            state = {
                "task_started": "RUNNING",
                "task_completed": "COMPLETED",
                "task_failed": "FAILED",
                "task_escalated": "ESCALATED",
                "task_skipped": "COMPLETED",
            }.get(event_type)
            if state is None and isinstance(payload, Mapping):
                state = payload.get("state")
            if state:
                self.store.save_checkpoint(
                    execution_id, token, task_id, str(state),
                    output=payload.get("output"),
                    error=payload.get("error"),
                )

        return handler

    async def _run_execution(self, record: dict) -> str:
        execution_id = record.get("id")
        token = record.get("job_token")
        checkpoints = self.store.get_checkpoints(execution_id) or {}
        source = self._payload(record)
        prompt = str(
            record.get("prompt")
            or _field(source, "prompt", "task", "request", default="")
            or ""
        )
        context = dict(_field(record, "plan", default={}) or {})
        cancel_event = asyncio.Event()
        progress = self._progress_handler(record, cancel_event)
        cancel_check = lambda: self._is_cancelled(record) or cancel_event.is_set()

        try:
            if not self._transition(
                record, "ANALYZING", {"prompt_preview": prompt[:500]}
            ):
                return "CANCELLED"
            analysis = await _call_hook(
                self.analyzer, prompt, context
            ) or {"prompt": prompt, "context": context}
            analysis = _as_dict(analysis)
            if self._is_cancelled(record):
                return self._finalize(record, "CANCELLED", {"reason": "cancelled"})

            if not self._transition(
                record, "PLANNING", {"analysis_keys": sorted(analysis)}
            ):
                return "CANCELLED"
            plan = _as_dict(await _call_hook(self.planner, analysis) or {})
            tasks = self._extract_tasks(plan, record, prompt)
            if self._is_cancelled(record):
                return self._finalize(record, "CANCELLED", {"reason": "cancelled"})

            if not self._transition(
                record, "ROUTING", {"task_count": len(tasks)}
            ):
                return "CANCELLED"
            policy = _field(source, "policy", "optimization_profile", default=None)
            budget = _field(source, "budget", default=None)
            if budget is None:
                budget = _field(record, "budget", default=None)
            decision = _as_dict(
                await _call_hook(self.router, analysis, tasks, policy, budget) or {}
            )
            mode = _value(_field(decision, "mode", "execution_mode", default=None)) or SINGLE
            model_id = _field(decision, "model_id", "model", default=None)
            tier = _field(decision, "tier", "entitlement_tier", default=None)
            budget = _field(decision, "budget", default=budget)
            escalation = (
                _field(decision, "escalation_callback", "router", default=None)
                or self.router
            )

            if not self._transition(
                record, "RUNNING",
                {"mode": mode, "model_id": model_id, "task_count": len(tasks)},
            ):
                return "CANCELLED"
            if self.orchestrator is None:
                raise WorkerError("orchestrator is required to RUN an execution")
            result = await self.orchestrator.dispatch(
                mode,
                tasks,
                budget=budget,
                tier=tier,
                model_id=model_id,
                router=escalation if mode == MULTI_MODEL_MULTI or model_id is None else None,
                progress_callback=progress,
                context={
                    "checkpoints": checkpoints,
                    "cancel_event": cancel_event,
                    "cancel_check": cancel_check,
                    "prompt": prompt,
                    "org_id": record.get("org_id"),
                    "user_id": record.get("user_id"),
                    "provider": record.get("provider"),
                    "session_id": execution_id,
                    "db_session": None,
                },
            )
            if self._is_cancelled(record) or cancel_event.is_set():
                return self._finalize(record, "CANCELLED", {"reason": "cancelled during run"})
            if not self._transition(
                record, "VALIDATING", {"status": getattr(result, "status", None)}
            ):
                return "CANCELLED"
            validation = await _call_hook(self.validator, result)
            ok = _validation_ok(validation, result)
            final = "COMPLETED" if ok else "FAILED"
            payload = {
                "status": getattr(result, "status", None),
                "duration_s": getattr(result, "duration_s", None),
                "total_cost_usd": getattr(result, "total_cost_usd", None),
            }
            if validation is not None:
                payload["validation"] = _as_dict(validation)
            return self._finalize(
                record, final, payload,
                result=_as_dict(result),
                error=None if ok else "validation failed",
            )
        except ExecutionCancelled:
            return self._finalize(record, "CANCELLED", {"reason": "cancelled"})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            self.store.add_event(
                execution_id, token, "EXECUTION_ERROR", {"error": error}
            )
            if self._is_cancelled(record):
                return self._finalize(record, "CANCELLED", {"reason": "cancelled"})
            return self._finalize(record, "FAILED", {"error": error}, error=error)

    def _finalize(
        self,
        record: dict,
        status: str,
        payload: Optional[dict] = None,
        *,
        result: Any = None,
        error: Optional[str] = None,
    ) -> str:
        patch: dict[str, Any] = {"finished_at": _now()}
        if result is not None:
            patch["result"] = result
        if error is not None:
            patch["error"] = error
        self.store.set_status(
            record.get("id"), record.get("job_token"), status, patch
        )
        self.store.add_event(
            record.get("id"), record.get("job_token"), status, payload or {}
        )
        return status

    @staticmethod
    def _payload(record: Mapping[str, Any]) -> dict:
        for key in ("payload", "request", "input"):
            value = _parse(record.get(key), {})
            if isinstance(value, dict) and value:
                return value
        return {}

    @staticmethod
    def _extract_tasks(plan: Mapping[str, Any], record: Mapping[str, Any], prompt: str) -> list:
        for source in (plan, record, SqlAlchemyExecutionStore._decode(record)):
            for key in ("tasks", "nodes", "items", "task_list"):
                tasks = source.get(key)
                if isinstance(tasks, (list, tuple)) and tasks:
                    return list(tasks)
        if prompt:
            return [{"id": "task-1", "role": "agent", "task": prompt}]
        return []

    # -- run entry points ----------------------------------------------------

    def run_once(self) -> int:
        """Claim and execute one batch synchronously (no running event loop)."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise RuntimeError("run_once() cannot be called inside an event loop; use run_once_async()")
        claimed = self.poll_db_for_queued()
        for record in claimed:
            asyncio.run(self._run_execution(record))
        return len(claimed)

    async def run_once_async(self, limit: Optional[int] = None) -> int:
        claimed = self.poll_db_for_queued(limit)
        for record in claimed:
            await self._run_execution(record)
        return len(claimed)

    def loop_forever(self, *, recover_on_start: bool = True) -> None:
        """In-process polling loop. Ctrl-C / stop_requested exits cleanly."""
        if recover_on_start:
            self.recovery_on_startup()
        while not self.stop_requested:
            try:
                processed = self.run_once()
            except KeyboardInterrupt:
                break
            if processed == 0:
                time.sleep(self.config.poll_interval_s)


# ---------------------------------------------------------------------------
# Module-level helpers (requested API surface)
# ---------------------------------------------------------------------------


def poll_db_for_queued(
    store: Any,
    *,
    worker_id: Optional[str] = None,
    limit: int = 5,
) -> list[dict]:
    """Claim QUEUED executions using a CAS on ``job_token``."""
    worker = ExecutionWorker(
        store=store, config=WorkerConfig(worker_id=worker_id or "worker-poll", batch_size=limit)
    )
    return worker.poll_db_for_queued(limit)


def recovery_on_startup(
    store: Any,
    *,
    worker_id: Optional[str] = None,
    stale_after_s: float = 120.0,
) -> list[str]:
    """Requeue orphaned RUNNING/in-flight executions -> QUEUED."""
    worker = ExecutionWorker(
        store=store,
        config=WorkerConfig(
            worker_id=worker_id or "worker-recovery", stale_after_s=stale_after_s
        ),
    )
    return worker.recovery_on_startup()


def run_once(
    db_session_factory: Optional[Callable[[], Any]],
    orchestrator: AgentOrchestrator,
    *,
    store: Optional[Any] = None,
    config: Optional[WorkerConfig] = None,
) -> int:
    """Process one batch; returns the number of claimed executions."""
    return ExecutionWorker(
        db_session_factory, orchestrator, store=store, config=config
    ).run_once()


def loop_forever(
    db_session_factory: Optional[Callable[[], Any]],
    orchestrator: AgentOrchestrator,
    *,
    store: Optional[Any] = None,
    config: Optional[WorkerConfig] = None,
    recover_on_start: bool = True,
) -> None:
    """Run the in-process worker loop until interrupted."""
    ExecutionWorker(
        db_session_factory, orchestrator, store=store, config=config
    ).loop_forever(recover_on_start=recover_on_start)


def _field(obj: Any, *names: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        for name in names:
            if name in obj:
                return obj[name]
        return default
    for name in names:
        if hasattr(obj, name):
            return getattr(obj, name)
    return default


def _as_dict(value: Any) -> dict:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "model_dump"):
        return dict(value.model_dump())
    if hasattr(value, "to_dict"):
        return dict(value.to_dict())
    if hasattr(value, "__dict__"):
        return {
            k: v
            for k, v in vars(value).items()
            if not k.startswith("_") and not callable(v)
        }
    return {"value": value}


def _validation_ok(validation: Any, result: Any) -> bool:
    if validation is None:
        status = _value(_field(result, "status", default="COMPLETED"))
        return status != "FAILED"
    if isinstance(validation, bool):
        return validation
    valid = _field(validation, "valid", "ok", "passed", default=True)
    return bool(valid)


# Friendly aliases for callers with different naming conventions.
Worker = ExecutionWorker
ExecutionRunner = ExecutionWorker
Runner = ExecutionWorker

__all__ = [
    "ExecutionWorker",
    "Worker",
    "ExecutionRunner",
    "Runner",
    "WorkerConfig",
    "InMemoryExecutionStore",
    "SqlAlchemyExecutionStore",
    "WorkerError",
    "IN_FLIGHT_STATUSES",
    "LIFECYCLE",
    "poll_db_for_queued",
    "recovery_on_startup",
    "run_once",
    "loop_forever",
]
