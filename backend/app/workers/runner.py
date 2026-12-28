"""In-process execution worker (DB polling, no RQ/Celery dependency).

The worker never imports SQLAlchemy *models*; it talks to a duck-typed store
using SQL text statements against the tables owned by ``app.models``.  This
keeps the worker importable from API routes, tests and scripts without any
circular import.

Record shape returned by the store::

    execution: {
      "id", "status", "job_token", "prompt", "mode", "profile", "budget",
      "organization_id", "user_id", "total_cost", "error", "tasks",
      "created_at", "updated_at", "started_at", "finished_at"
    }
    execution_event: {"execution_id", "event_type", "payload", "sequence"}
    checkpoint: {"task_id", "state", "output", "error"}

Idempotency / concurrency: claiming is a compare-and-swap on
``(job_token, status='QUEUED')`` with a freshly generated token. Every later
write is guarded by the owned token, so a stale worker cannot overwrite a
reclaimed execution. Usage records are additionally de-duplicated by
``(execution_id, task_id, unit)`` so replaying the same job token never bills
twice. Cancel is detected from the live status on every progress event.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Iterator, Mapping, Optional, Sequence

from ..services.orchestration import (
    MULTI_MODEL_MULTI,
    SAME_MODEL_MULTI,
    SINGLE,
    AgentOrchestrator,
    ExecutionCancelled,
)

logger = logging.getLogger(__name__)

# Statuses considered "in flight" for crash recovery.
IN_FLIGHT_STATUSES: tuple[str, ...] = (
    "ANALYZING", "PLANNING", "ROUTING", "RUNNING", "VALIDATING",
)
LIFECYCLE: tuple[str, ...] = (
    "ANALYZING", "PLANNING", "ROUTING", "RUNNING", "VALIDATING",
    "COMPLETED", "FAILED", "CANCELLED",
)
TERMINAL_STATUSES: tuple[str, ...] = ("COMPLETED", "FAILED", "CANCELLED")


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
        k: v for k, v in kwargs.items() if k in sig.parameters or accepts_kwargs
    }
    return await _maybe_await(hook(*selected, **call_kwargs))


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
        try:
            return dict(value.model_dump(mode="json"))
        except TypeError:
            return dict(value.model_dump())
    if hasattr(value, "to_dict"):
        return dict(value.to_dict())
    if hasattr(value, "__dict__"):
        return {
            k: v for k, v in vars(value).items() if not k.startswith("_") and not callable(v)
        }
    return {"value": value}


def _result_error(result: Any) -> str:
    """Human-readable failure reason from an orchestration result."""
    explicit = _field(result, "error", default=None)
    if explicit:
        return str(explicit)
    for run in _field(result, "runs", default=[]) or []:
        error = _field(run, "error", default=None)
        if error:
            return f"{_field(run, 'task_id', default='task')}: {error}"
    return ""


def _validation_ok(validation: Any, result: Any) -> bool:
    if validation is None:
        status = _value(_field(result, "status", default="COMPLETED"))
        return status != "FAILED"
    if isinstance(validation, bool):
        return validation
    valid = _field(validation, "valid", "ok", "passed", default=True)
    return bool(valid)


# ---------------------------------------------------------------------------
# Stores (duck-typed)
# ---------------------------------------------------------------------------


class InMemoryExecutionStore:
    """Process-local store for tests / single-process MVP."""

    def __init__(self) -> None:
        self.executions: dict[str, dict] = {}
        self.events: list[dict] = []
        self.checkpoints: dict[str, dict[str, dict]] = {}
        self.artifacts: list[dict] = []
        self.routing: dict[str, dict] = {}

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

    def claim(self, execution_id: Any, expected_token: Any, new_token: str, worker_id: str) -> bool:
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
        if rec.get("status") == "CANCELLED" and status != "CANCELLED":
            return False
        rec["status"] = status
        rec["updated_at"] = _now()
        rec["heartbeat_at"] = _now()
        if patch:
            for key, value in patch.items():
                if key == "result":
                    self.add_event(execution_id, token, "RESULT", value)
                else:
                    rec[key] = value
        return True

    def is_cancelled(self, execution_id: Any, token: Any = None) -> bool:
        rec = self.executions.get(str(execution_id))
        return bool(rec and rec.get("status") == "CANCELLED")

    def add_event(self, execution_id: Any, token: Any, event_type: str, payload: Any) -> None:
        self.events.append(
            {
                "execution_id": str(execution_id),
                "event_type": event_type,
                "payload": payload,
                "sequence": len(self.events) + 1,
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

    def get_tasks(self, execution_id: Any) -> list[dict]:
        return list(self.executions.get(str(execution_id), {}).get("tasks") or [])

    def get_routing_decision(self, execution_id: Any) -> dict:
        return dict(self.routing.get(str(execution_id), {}))

    def has_artifact(self, execution_id: Any, name: str) -> bool:
        return any(
            a["execution_id"] == str(execution_id) and a["name"] == name
            for a in self.artifacts
        )

    def add_artifact(self, execution_id: Any, name: str, payload: Mapping[str, Any]) -> None:
        self.artifacts.append({"execution_id": str(execution_id), "name": name, **dict(payload)})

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
            rec["updated_at"] = _now()
            requeued.append(str(rec["id"]))
        return requeued


class SqlAlchemyExecutionStore:
    """SQL-text store over the concrete ``app.models`` schema.

    No model imports: statements are plain SQL and configurable. Worker
    ownership/heartbeat is recorded in ``execution_events`` (there is no
    dedicated worker column in the DB contract), and task checkpoints live in
    ``execution_tasks``.
    """

    SQL: dict[str, str] = {
        "fetch_queued": (
            "SELECT id, status, job_token, prompt, mode, profile, budget, "
            "organization_id, user_id, total_cost, error, created_at, updated_at, "
            "started_at, finished_at FROM executions WHERE status = 'QUEUED' "
            "ORDER BY created_at, id LIMIT :limit"
        ),
        "claim": (
            "UPDATE executions SET status='ANALYZING', job_token=:new_token, "
            "started_at=:now, updated_at=:now "
            "WHERE id=:id AND job_token=:expected AND status='QUEUED'"
        ),
        "get": "SELECT * FROM executions WHERE id=:id",
        "max_sequence": (
            "SELECT COALESCE(MAX(sequence), 0) FROM execution_events "
            "WHERE execution_id=:id"
        ),
        "add_event": (
            "INSERT INTO execution_events "
            "(execution_id, event_type, payload, sequence, created_at, updated_at) "
            "VALUES (:execution_id, :event_type, :payload, :sequence, :now, :now)"
        ),
        "last_claim": (
            "SELECT payload FROM execution_events "
            "WHERE execution_id=:id AND event_type IN ('CLAIMED', 'HEARTBEAT') "
            "ORDER BY sequence DESC LIMIT 1"
        ),
        "get_tasks": (
            "SELECT id, name, description, status, input, output, error, order_index "
            "FROM execution_tasks WHERE execution_id=:id ORDER BY order_index, id"
        ),
        "upsert_task": (
            "UPDATE execution_tasks SET status=:status, output=:output, error=:error, "
            "finished_at=:now, updated_at=:now "
            "WHERE execution_id=:execution_id AND name=:task_id"
        ),
        "add_task": (
            "INSERT INTO execution_tasks "
            "(execution_id, name, description, status, input, output, error, "
            "order_index, created_at, updated_at) "
            "VALUES (:execution_id, :task_id, :description, :status, :input, "
            ":output, :error, :order_index, :now, :now)"
        ),
        "get_routing": (
            "SELECT mode, profile, candidates, rationale, estimated_cost, "
            "selected_model_id FROM routing_decisions "
            "WHERE execution_id=:id ORDER BY id DESC LIMIT 1"
        ),
        "find_orphaned": (
            "SELECT id, job_token FROM executions WHERE status IN :statuses"
        ),
        "requeue": (
            "UPDATE executions SET status='QUEUED', updated_at=:now "
            "WHERE id=:id AND status IN :statuses AND job_token IS :token"
        ),
        "has_artifact": (
            "SELECT id FROM artifacts WHERE execution_id=:id AND name=:name LIMIT 1"
        ),
        "add_artifact": (
            "INSERT INTO artifacts (execution_id, name, kind, uri, content_type, "
            "size_bytes, extra, created_at, updated_at) "
            "VALUES (:execution_id, :name, :kind, :uri, :content_type, :size_bytes, "
            ":extra, :now, :now)"
        ),
    }
    PATCH_COLUMNS = frozenset({"error", "total_cost", "finished_at", "started_at"})

    def __init__(
        self,
        session_factory: Callable[[], Any],
        *,
        sql: Optional[Mapping[str, str]] = None,
    ) -> None:
        self.session_factory = session_factory
        self.sql = dict(self.SQL)
        self.sql.update(dict(sql or {}))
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
        for key in ("input", "output", "payload", "result", "candidates"):
            if key in data:
                data[key] = _parse(data[key], {})
        return data

    def fetch_queued(self, limit: int = 5) -> list[dict]:
        result = self._execute(self.sql["fetch_queued"], limit=int(limit))
        out: list[dict] = []
        for row in result.fetchall():
            record = self._decode(row)
            record["tasks"] = self.get_tasks(record["id"])
            out.append(record)
        return out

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
        ok = int(getattr(result, "rowcount", 0) or 0) > 0
        if ok:
            self.add_event(
                execution_id,
                new_token,
                "CLAIMED",
                {"worker_id": worker_id, "job_token": new_token, "heartbeat_at": _now()},
            )
        return ok

    def get(self, execution_id: Any) -> Optional[dict]:
        result = self._execute(self.sql["get"], id=str(execution_id))
        row = result.first()
        return self._decode(row) if row else None

    def set_status(
        self, execution_id: Any, token: Any, status: str, patch: Optional[dict] = None
    ) -> bool:
        from sqlalchemy import text

        columns: dict[str, str] = {"status": ":status", "updated_at": ":now"}
        params: dict[str, Any] = {
            "id": str(execution_id),
            "token": str(token or ""),
            "status": status,
            "now": _now(),
        }
        result_payload: Any = None
        for key, value in (patch or {}).items():
            if key == "result":
                result_payload = value
                continue
            if key not in self.PATCH_COLUMNS:
                continue
            columns[key] = f":{key}"
            params[key] = value
        assignments = ", ".join(f"{k}={v}" for k, v in columns.items())
        statement = (
            f"UPDATE executions SET {assignments} "
            "WHERE id=:id AND job_token=:token "
            "AND (status != 'CANCELLED' OR :status = 'CANCELLED')"
        )
        with self._session() as session:
            outcome = session.execute(text(statement), params)
            if hasattr(session, "commit"):
                session.commit()
            ok = int(getattr(outcome, "rowcount", 0) or 0) > 0
        if not ok:
            return False
        if result_payload is not None:
            self.add_event(execution_id, token, "RESULT", result_payload)
        self.add_event(execution_id, token, status, {"status": status})
        return True

    def is_cancelled(self, execution_id: Any, token: Any = None) -> bool:
        rec = self.get(execution_id)
        return bool(rec and _value(rec.get("status")) == "CANCELLED")

    def add_event(self, execution_id: Any, token: Any, event_type: str, payload: Any) -> None:
        try:
            row = self._execute(self.sql["max_sequence"], id=str(execution_id)).first()
            sequence = int(row[0] or 0) + 1 if row else 1
            self._execute(
                self.sql["add_event"],
                execution_id=str(execution_id),
                event_type=str(event_type),
                payload=payload if isinstance(payload, str) else _json(payload),
                sequence=sequence,
                now=_now(),
            )
        except Exception as exc:
            self.warnings.append(f"add_event failed: {type(exc).__name__}: {exc}")

    def get_tasks(self, execution_id: Any) -> list[dict]:
        try:
            rows = self._execute(self.sql["get_tasks"], id=str(execution_id)).fetchall()
        except Exception as exc:
            self.warnings.append(f"get_tasks failed: {type(exc).__name__}: {exc}")
            return []
        tasks: list[dict] = []
        for row in rows:
            data = self._decode(row)
            spec = data.get("input") if isinstance(data.get("input"), dict) else {}
            state = spec.get("agent_state") or _value(data.get("status"))
            output = data.get("output")
            if isinstance(output, dict) and "state" in output:
                state = output.get("state") or state
                checkpoint_output = output.get("output")
                checkpoint_error = output.get("error")
            else:
                checkpoint_output = output
                checkpoint_error = data.get("error")
            tasks.append(
                {
                    "id": str(data.get("name") or data.get("id") or ""),
                    "task_id": str(data.get("name") or data.get("id") or ""),
                    "role": spec.get("role") or "agent",
                    "task": data.get("description") or spec.get("task") or "",
                    "task_text": spec.get("task") or data.get("description") or "",
                    "depends_on": list(spec.get("depends_on") or []),
                    "max_retries": int(spec.get("max_retries") or 0),
                    "model_id": spec.get("model_id"),
                    "alternate_models": list(spec.get("alternate_models") or []),
                    "estimated_cost_usd": float(spec.get("estimated_cost_usd") or 0),
                    "depth": int(spec.get("depth") or 0),
                    "metadata": dict(spec.get("metadata") or {}),
                    "state": state,
                    "output": checkpoint_output,
                    "error": checkpoint_error,
                }
            )
        return tasks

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
            status_map = {
                "COMPLETED": "COMPLETED",
                "FAILED": "FAILED",
                "CANCELLED": "CANCELLED",
                "RETRYING": "RUNNING",
                "PREPARING": "RUNNING",
                "VALIDATING": "RUNNING",
                "ESCALATED": "RUNNING",
            }
            checkpoint = _json({"state": state, "output": output, "error": error})
            result = self._execute(
                self.sql["upsert_task"],
                execution_id=str(execution_id),
                task_id=str(task_id),
                status=status_map.get(_value(state), "RUNNING"),
                output=checkpoint,
                error=str(error or "") or None,
                now=now,
            )
            if not int(getattr(result, "rowcount", 0) or 0):
                self._execute(
                    self.sql["add_task"],
                    execution_id=str(execution_id),
                    task_id=str(task_id),
                    description=str(task_id),
                    status=status_map.get(_value(state), "RUNNING"),
                    input=_json({"agent_state": state}),
                    output=checkpoint,
                    error=str(error or "") or None,
                    order_index=999,
                    now=now,
                )
        except Exception as exc:
            self.warnings.append(f"save_checkpoint failed: {type(exc).__name__}: {exc}")

    def get_checkpoints(self, execution_id: Any) -> dict:
        out: dict[str, dict] = {}
        for task in self.get_tasks(execution_id):
            out[str(task.get("id") or task.get("task_id"))] = {
                "task_id": task.get("id"),
                "state": task.get("state") or "QUEUED",
                "output": task.get("output"),
                "error": task.get("error"),
            }
        return out

    def get_routing_decision(self, execution_id: Any) -> dict:
        try:
            row = self._execute(self.sql["get_routing"], id=str(execution_id)).first()
        except Exception as exc:
            self.warnings.append(f"get_routing_decision failed: {type(exc).__name__}: {exc}")
            return {}
        if not row:
            return {}
        data = self._decode(row)
        data["model_id"] = data.get("selected_model_id")
        return data

    def has_artifact(self, execution_id: Any, name: str) -> bool:
        try:
            return (
                self._execute(
                    self.sql["has_artifact"], id=str(execution_id), name=str(name)
                ).first()
                is not None
            )
        except Exception as exc:
            self.warnings.append(f"has_artifact failed: {type(exc).__name__}: {exc}")
            return False

    def add_artifact(self, execution_id: Any, name: str, payload: Mapping[str, Any]) -> None:
        content = str(payload.get("content") or "")
        try:
            self._execute(
                self.sql["add_artifact"],
                execution_id=str(execution_id),
                name=str(name),
                kind=payload.get("kind") or "deliverable",
                uri=payload.get("uri") or f"execution://{execution_id}/{name}",
                content_type=payload.get("content_type") or "text/markdown",
                size_bytes=len(content.encode("utf-8")),
                extra=_json(dict(payload)),
                now=_now(),
            )
        except Exception as exc:
            self.warnings.append(f"add_artifact failed: {type(exc).__name__}: {exc}")

    def requeue_orphaned(
        self,
        worker_id: str,
        stale_before: str,
        statuses: Sequence[str] = IN_FLIGHT_STATUSES,
    ) -> list[str]:
        found = self._execute(
            self.sql["find_orphaned"], statuses=tuple(statuses)
        ).fetchall()
        requeued: list[str] = []
        for row in found:
            data = self._decode(row)
            execution_id = str(data.get("id") or "")
            claim_row = self._execute(self.sql["last_claim"], id=execution_id).first()
            if claim_row:
                claim = _parse(claim_row[0], {}) or {}
                owner = claim.get("worker_id")
                heartbeat = str(claim.get("heartbeat_at") or claim.get("created_at") or "")
                if owner == worker_id and heartbeat >= stale_before:
                    continue
            outcome = self._execute(
                self.sql["requeue"],
                id=execution_id,
                statuses=tuple(statuses),
                token=data.get("job_token"),
                now=_now(),
            )
            if int(getattr(outcome, "rowcount", 0) or 0):
                requeued.append(execution_id)
                self.add_event(
                    execution_id,
                    data.get("job_token"),
                    "RECOVERED",
                    {
                        "reason": "orphaned in-flight execution requeued",
                        "previous_worker": worker_id,
                    },
                )
        return requeued


# ---------------------------------------------------------------------------
# Usage bridge: maps UsageTracker's duck-typed store to the real schema
# ---------------------------------------------------------------------------


class SqlAlchemyUsageBridge:
    """Adapter for :class:`app.services.usage.UsageTracker` store interface.

    ``UsageTracker`` is intentionally model-agnostic; this bridge maps its
    record shape onto ``usage_records`` / ``quota_reservations`` and enforces
    billing idempotency by de-duplicating on ``(execution_id, task_id, unit)``.
    """

    def __init__(self, session_factory: Callable[[], Any]) -> None:
        self.session_factory = session_factory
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
        from sqlalchemy import text

        with self._session() as session:
            result = session.execute(text(statement), params)
            if hasattr(session, "commit"):
                session.commit()
            return result

    @staticmethod
    def _execution_id(record: Mapping[str, Any]) -> Optional[int]:
        raw = record.get("execution_id") or record.get("session_id")
        try:
            return int(raw) if raw is not None else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _pk(session: Any, table: str, column: str, value: Any) -> Optional[int]:
        from sqlalchemy import text

        if value is None:
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            pass
        row = session.execute(
            text(f"SELECT id FROM {table} WHERE {column}=:value LIMIT 1"),
            {"value": str(value)},
        ).first()
        return int(row[0]) if row else None

    @staticmethod
    def _decode(row: Any) -> dict:
        if row is None:
            return {}
        data = dict(row._mapping) if hasattr(row, "_mapping") else dict(row)
        amount = data.get("amount")
        try:
            amount = float(amount) if amount is not None else 0.0
        except (TypeError, ValueError):
            amount = 0.0
        return {
            "id": str(data.get("id")),
            "session_id": str(data.get("execution_id")) if data.get("execution_id") else None,
            "org_id": data.get("organization_id"),
            "user_id": data.get("user_id"),
            "amount_usd": amount,
            "allowance_tokens": 0,
            "status": data.get("status"),
            "actual_tokens": 0,
            "actual_cost_usd": amount if data.get("status") == "RECONCILED" else 0.0,
            "metadata": {},
            "created_at": data.get("created_at"),
            "updated_at": data.get("updated_at"),
        }

    def add_record(self, session: Any, record: dict) -> dict:
        from sqlalchemy import text

        record = dict(record)
        eid = self._execution_id(record)
        now = _now()
        record.setdefault("id", str(uuid.uuid4()))
        record.setdefault("created_at", now)
        # Provenance + cost computation from model registry pricing.
        model_name = record.get("model_id")
        mid_lookup = None
        try:
            mid_lookup = self._pk(self._session().__enter__() if False else None, "models", "name", model_name) if False else None
        except Exception:
            mid_lookup = None
        # resolve mid via a fresh session
        try:
            with self._session() as _db:
                mid_lookup = self._pk(_db, "models", "name", model_name)
        except Exception:
            mid_lookup = None
        if mid_lookup is None:
            try:
                mid_lookup = int(model_name) if model_name is not None else None
            except (TypeError, ValueError):
                mid_lookup = None
        is_mock = False
        if isinstance(model_name, str) and model_name.startswith("mock-"):
            is_mock = True
        try:
            with self._session() as _db:
                if mid_lookup is not None:
                    row = _db.execute(
                        text("SELECT p.is_mock FROM providers p JOIN models m ON m.provider_id = p.id WHERE m.id=:mid LIMIT 1"),
                        {"mid": mid_lookup},
                    ).first() if False else None
        except Exception:
            pass
        # simpler is_mock query
        try:
            with self._session() as _db:
                if mid_lookup is not None:
                    r = _db.execute(text("SELECT p.is_mock FROM providers p JOIN models m ON m.provider_id=p.id WHERE m.id=:mid LIMIT 1"), {"mid": mid_lookup}).first()
                    if r is not None:
                        is_mock = bool(r[0])
                elif model_name is not None:
                    r = _db.execute(text("SELECT is_mock FROM providers WHERE name=:name LIMIT 1"), {"name": str(model_name)}).first()
                    if r is not None:
                        is_mock = bool(r[0])
        except Exception:
            pass
        cost = float(record.get("cost_usd") or 0)
        tokens = int(record.get("input_tokens") or 0) + int(record.get("output_tokens") or 0)
        computed = False
        estimated = True
        if cost == 0 and tokens > 0:
            price_row = None
            if mid_lookup is not None:
                try:
                    with self._session() as _db:
                        price_row = _db.execute(text("SELECT input_cost_per_1m, output_cost_per_1m FROM model_pricing WHERE model_id=:mid LIMIT 1"), {"mid": mid_lookup}).first()
                except Exception:
                    price_row = None
            if price_row is not None:
                try:
                    in_rate = float(price_row[0] or 0)
                    out_rate = float(price_row[1] or 0)
                    cost = (int(record.get("input_tokens") or 0) / 1e6) * in_rate + (int(record.get("output_tokens") or 0) / 1e6) * out_rate
                    computed = True
                    estimated = True
                except Exception:
                    cost = 0.0
                    computed = False
                    estimated = False
            else:
                cost = 0.0
                computed = False
                estimated = False
        meta = record.get("metadata")
        if not isinstance(meta, dict):
            meta = {} if meta is None else {"value": meta}
        meta = dict(meta)
        meta.setdefault("model_id_as_given", model_name)
        meta.setdefault("resolved_model_id", mid_lookup)
        meta.setdefault("is_mock", is_mock)
        meta.setdefault("cost_computed", computed)
        meta.setdefault("estimated", estimated)
        record["metadata"] = meta
        record["cost_usd"] = cost
        if computed:
            record["cost_source"] = "computed_from_registry"
        try:
            with self._session() as db:
                tid = self._pk(db, "execution_tasks", "name", record.get("task_id"))
                mid = self._pk(db, "models", "name", record.get("model_id"))
                pid = self._pk(db, "providers", "name", record.get("provider"))
                kind = str(record.get("kind") or "chat")
                if eid is not None:
                    existing = db.execute(
                        text(
                            "SELECT id FROM usage_records WHERE execution_id=:eid "
                            "AND task_id IS :tid AND unit=:kind LIMIT 1"
                        ),
                        {"eid": eid, "tid": tid, "kind": kind},
                    ).first()
                    if existing:
                        record["id"] = str(existing[0])
                        return record
                outcome = db.execute(
                    text(
                        "INSERT INTO usage_records (organization_id, user_id, "
                        "execution_id, task_id, provider_id, model_id, unit, "
                        "input_tokens, output_tokens, cached_tokens, cost_estimate, "
                        "created_at, updated_at) VALUES (:org, :user, :eid, :tid, "
                        ":pid, :mid, :kind, :tin, :tout, :tcached, :cost, :now, :now)"
                    ),
                    {
                        "org": record.get("org_id"),
                        "user": record.get("user_id"),
                        "eid": eid,
                        "tid": tid,
                        "pid": pid,
                        "mid": mid,
                        "kind": kind,
                        "tin": (None if record.get("input_tokens") is None else int(record.get("input_tokens"))),
                        "tout": (None if record.get("output_tokens") is None else int(record.get("output_tokens"))),
                        "tcached": int(record.get("cached_tokens") or 0),
                        "cost": float(record.get("cost_usd") or 0),
                        "now": now,
                    },
                )
                if hasattr(db, "commit"):
                    db.commit()
                # text() statements do not expose inserted_primary_key; the
                # de-duplication query below is the authoritative lookup.
                if eid is not None:
                    row = db.execute(
                        text(
                            "SELECT id FROM usage_records WHERE execution_id=:eid "
                            "AND task_id IS :tid AND unit=:kind ORDER BY id DESC LIMIT 1"
                        ),
                        {"eid": eid, "tid": tid, "kind": kind},
                    ).first()
                    if row and not isinstance(record.get("id"), int):
                        record["id"] = str(row[0])
        except Exception as exc:
            self.warnings.append(f"add_record failed: {type(exc).__name__}: {exc}")
        return record

    def add_reservation(self, session: Any, record: dict) -> dict:
        record = dict(record)
        eid = self._execution_id(record)
        now = _now()
        record.setdefault("id", str(uuid.uuid4()))
        record.setdefault("created_at", now)
        record.setdefault("updated_at", now)
        try:
            self._execute(
                "INSERT INTO quota_reservations (organization_id, user_id, "
                "execution_id, amount, status, created_at, updated_at) "
                "VALUES (:org, :user, :eid, :amount, :status, :now, :now)",
                org=record.get("org_id"),
                user=record.get("user_id"),
                eid=eid,
                amount=float(record.get("amount_usd") or 0),
                status=str(record.get("status") or "RESERVED"),
                now=now,
            )
            if eid is not None:
                row = self._execute(
                    "SELECT id FROM quota_reservations WHERE execution_id=:eid "
                    "ORDER BY id DESC LIMIT 1",
                    eid=eid,
                ).first()
                if row:
                    record["id"] = str(row[0])
        except Exception as exc:
            self.warnings.append(f"add_reservation failed: {type(exc).__name__}: {exc}")
        return record

    def get_reservation(self, session: Any, reservation_id: str) -> Optional[dict]:
        try:
            row = self._execute(
                "SELECT * FROM quota_reservations WHERE id=:id", id=str(reservation_id)
            ).first()
        except Exception as exc:
            self.warnings.append(f"get_reservation failed: {type(exc).__name__}: {exc}")
            return None
        return self._decode(row) if row else None

    def update_reservation(self, session: Any, reservation_id: str, patch: dict) -> dict:
        values: dict[str, Any] = {}
        if "status" in patch:
            values["status"] = str(patch["status"])
        if "amount_usd" in patch:
            values["amount"] = float(patch["amount_usd"] or 0)
        if "actual_cost_usd" in patch:
            values["amount"] = float(patch["actual_cost_usd"] or 0)
        values["updated_at"] = _now()
        assignments = ", ".join(f"{key}=:{key}" for key in values)
        try:
            self._execute(
                f"UPDATE quota_reservations SET {assignments} WHERE id=:id",
                id=str(reservation_id),
                **values,
            )
        except Exception as exc:
            self.warnings.append(f"update_reservation failed: {type(exc).__name__}: {exc}")
        updated = self.get_reservation(session, reservation_id)
        if updated is None:
            from app.services.usage import UsageError

            raise UsageError(f"Unknown reservation: {reservation_id}")
        return updated

    def list_records(self, session: Any, filters: Optional[dict] = None) -> list[dict]:
        columns = {
            "org_id": "organization_id",
            "user_id": "user_id",
            "execution_id": "execution_id",
            "provider": "provider_id",
            "model_id": "model_id",
            "kind": "unit",
            "session_id": "execution_id",
        }
        clauses: list[str] = []
        params: dict[str, Any] = {}
        for key, value in (filters or {}).items():
            if value is None or key not in columns:
                continue
            clauses.append(f"{columns[key]}=:{key}")
            params[key] = value
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        try:
            rows = self._execute("SELECT * FROM usage_records" + where, **params).fetchall()
        except Exception as exc:
            self.warnings.append(f"list_records failed: {type(exc).__name__}: {exc}")
            return []
        out = []
        for row in rows:
            data = dict(row._mapping) if hasattr(row, "_mapping") else dict(row)
            data.setdefault("cost_usd", data.get("cost_estimate"))
            data.setdefault("total_tokens", int(data.get("input_tokens") or 0) + int(data.get("output_tokens") or 0))
            out.append(data)
        return out

    def list_reservations(self, session: Any, filters: Optional[dict] = None) -> list[dict]:
        columns = {
            "org_id": "organization_id",
            "user_id": "user_id",
            "execution_id": "execution_id",
        }
        clauses: list[str] = []
        params: dict[str, Any] = {}
        for key, value in (filters or {}).items():
            if value is None or key not in columns:
                continue
            clauses.append(f"{columns[key]}=:{key}")
            params[key] = value
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        try:
            rows = self._execute("SELECT * FROM quota_reservations" + where, **params).fetchall()
        except Exception as exc:
            self.warnings.append(f"list_reservations failed: {type(exc).__name__}: {exc}")
            return []
        return [self._decode(row) for row in rows]


# ---------------------------------------------------------------------------
# Worker configuration / implementation
# ---------------------------------------------------------------------------


@dataclass
class WorkerConfig:
    worker_id: str = field(default_factory=lambda: f"worker-{uuid.uuid4().hex[:8]}")
    poll_interval_s: float = 0.5
    batch_size: int = 5
    stale_after_s: float = 120.0
    provider_timeout_s: float = 30.0
    max_duration_s: float = 600.0

    def __post_init__(self) -> None:
        self.poll_interval_s = max(0.01, float(self.poll_interval_s))
        self.batch_size = max(1, min(int(self.batch_size), 50))
        self.stale_after_s = max(1.0, float(self.stale_after_s))
        self.provider_timeout_s = max(0.001, float(self.provider_timeout_s))
        self.max_duration_s = max(0.1, float(self.max_duration_s))


def _default_mock_chat_fn(provider: Any, timeout_s: float):
    """Wrap a provider adapter in the orchestrator's ``chat_fn`` contract."""

    async def chat_fn(task: Any, model_id: Any, messages: Any) -> Any:
        from ..services.providers.base import ChatRequest

        # WV-A1: this prod-adjacent chat path bypasses ProviderGateway.chat
        # (direct adapter), so enforce the execution model lock here too —
        # the boundary is wherever model calls actually happen.
        try:
            from ..services.providers.gateway import ModelLockViolation, get_model_lock

            _lock = get_model_lock()
            if _lock is not None:
                _lock_model = _lock[1] if len(_lock) > 1 else None
                if _lock_model and str(model_id or "mock-echo").strip().casefold() != str(_lock_model).strip().casefold():
                    raise ModelLockViolation(
                        f"model lock violation: locked to {_lock_model!r}, got {model_id!r}"
                    )
        except Exception as _exc:
            from ..services.providers.gateway import ModelLockViolation as _MLV

            if isinstance(_exc, _MLV):
                raise
        request = ChatRequest(
            messages=list(messages), model=str(model_id or "mock-echo")
        )
        call = provider.chat(request)
        if timeout_s and timeout_s > 0:
            call = asyncio.wait_for(call, timeout=float(timeout_s))
        return await call

    return chat_fn


class _ApprovalAwareController:
    """Delegating controller applying the call-time approval-cost threshold.

    The frozen ``AdaptiveController`` stays untouched; this wrapper only
    strengthens ``requires_approval`` when the configured percentage of the
    worker's remaining reservation would be exceeded.
    """

    def __init__(self, inner: Any, *, budget_remaining: float | None) -> None:
        self._inner = inner
        self.budget_remaining = budget_remaining
        self.last_revision: dict[str, Any] = {}

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def reassess(
        self,
        *,
        plan: Any,
        task: Any,
        observation: Any,
        remaining_budget: float | None,
    ) -> dict[str, Any]:
        raw = self._inner.reassess(
            plan=plan, task=task, observation=observation, remaining_budget=remaining_budget
        )
        revision = dict(raw) if isinstance(raw, Mapping) else {}
        try:
            from ..core.config import skept_require_approval_on_cost_increase_pct

            pct = skept_require_approval_on_cost_increase_pct()
            added = 0.0
            for change in revision.get("changes") or []:
                detail = change.get("detail") if isinstance(change, Mapping) else {}
                detail = detail if isinstance(detail, Mapping) else {}
                if change.get("type") == "add_task":
                    template = detail.get("task") or {}
                    if isinstance(template, Mapping):
                        added += float(template.get("budget") or 0.0)
            reference = float(
                remaining_budget if remaining_budget is not None else (self.budget_remaining or 0.0)
            )
            if (
                not revision.get("requires_approval")
                and added > 0
                and reference > 0
                and added > (pct / 100.0) * reference
            ):
                revision["requires_approval"] = True
        except Exception:
            pass
        self.last_revision = revision
        return revision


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
        chat_fn: Optional[Callable[..., Any]] = None,
        provider: Optional[Any] = None,
        adaptive_controller: Optional[Any] = None,
    ) -> None:
        if store is None and db_session_factory is None:
            raise WorkerError("Provide a store or a db_session_factory")
        from ..services.providers.mock_provider import MockProvider

        self.db_session_factory = db_session_factory
        self.store = store or SqlAlchemyExecutionStore(db_session_factory)
        self.config = config or WorkerConfig()
        self.analyzer = analyzer
        self.planner = planner
        self.router = router
        self.validator = validator
        # Optional injected adaptive controller (tests/operators). When absent
        # a bounded AdaptiveController is created per adaptive execution.
        self.adaptive_controller = adaptive_controller
        self.provider = provider or MockProvider()
        self.answers_are_simulated = chat_fn is None and bool(getattr(self.provider, "is_mock", False))
        self.chat_fn = chat_fn or _default_mock_chat_fn(
            self.provider, self.config.provider_timeout_s
        )
        self.image_fn = self._make_image_fn()
        if orchestrator is None:
            from ..services.usage import InMemoryUsageStore, UsageTracker

            usage_store = (
                SqlAlchemyUsageBridge(self.store.session_factory)
                if hasattr(self.store, "session_factory")
                else InMemoryUsageStore()
            )
            orchestrator = AgentOrchestrator(
                chat_fn=self.chat_fn,
                usage=UsageTracker(store=usage_store),
                validator=validator,
                max_duration_s=self.config.max_duration_s,
                image_fn=self.image_fn,
                asset_writer=self._asset_writer,
            )
        else:
            try:
                if getattr(orchestrator, "image_fn", None) is None:
                    orchestrator.image_fn = self.image_fn
                if getattr(orchestrator, "asset_writer", None) is None:
                    orchestrator.asset_writer = self._asset_writer
            except Exception:
                pass
        self.orchestrator = orchestrator
        self.stop_requested = False

    def _make_image_fn(self):
        """Image-generation callable iff the configured provider supports it.

        Returns None otherwise — asset tasks then fail explicitly at the
        orchestration boundary instead of fabricating images via chat.
        """
        prov = self.provider
        gen = getattr(prov, "generate_image", None)
        if not callable(gen):
            return None
        try:
            if not prov.supports_image_generation():
                return None
        except Exception:
            return None

        async def image_fn(task: Any, model_id: Any, prompt: Any) -> Any:
            from ..services.providers.base import ImageRequest
            from ..services.providers.gateway import ModelLockViolation, get_model_lock

            _lock = get_model_lock()
            if _lock is not None:
                _lock_model = _lock[1] if len(_lock) > 1 else None
                if _lock_model and str(model_id or "").strip().casefold() != str(_lock_model).strip().casefold():
                    raise ModelLockViolation(
                        f"model lock violation: locked to {_lock_model!r}, got {model_id!r}"
                    )
            return await gen(ImageRequest(prompt=prompt, model=str(model_id)))

        return image_fn

    async def _asset_writer(self, task: Any, data: bytes, content_type: str, ctx: Any) -> str | None:
        """Persist generated asset bytes into the project tree (versioned)."""
        try:
            from types import SimpleNamespace

            from sqlalchemy import text

            meta = getattr(ctx, "metadata", {}) or {}
            project_id = meta.get("project_id")
            execution_id = meta.get("execution_id")
            with self.store._session() as db:
                if project_id is None and execution_id is not None:
                    _row = db.execute(
                        text("SELECT project_id, organization_id FROM executions WHERE id=:id"),
                        {"id": execution_id},
                    ).first()
                    if _row:
                        project_id, _org = _row[0], _row[1]
                    else:
                        return None
                else:
                    _org = meta.get("org_id")
                if project_id is None:
                    return None
                from app.services import project_files as pf

                _ext = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}.get(
                    str(content_type or "").lower(), "bin"
                )
                _task_id = str(getattr(task, "id", "asset") or "asset")
                _row = pf.put_file_versioned(
                    db,
                    project=SimpleNamespace(id=project_id, organization_id=_org),
                    user=None,
                    folder="assets",
                    name=f"{_task_id}.{_ext}",
                    data=data,
                    content_type=content_type,
                    execution_id=execution_id,
                )
                return _row.get("storage_key") if isinstance(_row, Mapping) else None
        except Exception:
            return None

    def _asset_exists(self, ref: str) -> bool:
        try:
            from app.services.storage import get_storage

            get_storage().get(ref)
            return True
        except Exception:
            return False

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

    def _progress_handler(
        self,
        record: dict,
        cancel_event: asyncio.Event,
        adaptive_state: Optional[dict[str, Any]] = None,
    ):
        adaptive_state_ref = adaptive_state if adaptive_state is not None else {}

        def handler(event_type: str, payload: Any) -> None:
            execution_id = record.get("id")
            token = record.get("job_token")
            # Preserve the legacy "agent:" event stream verbatim.
            self.store.add_event(execution_id, token, f"agent:{event_type}", payload)
            # Adaptive lifecycle events are also persisted under their own
            # names so a reviewer can find plan versions and approval pauses
            # without parsing agent-prefixed payloads.
            if event_type in {
                "plan_revision", "approval_required", "task_reassigned", "adaptive_error"
            }:
                mirrored = dict(payload) if isinstance(payload, Mapping) else {"value": payload}
                if event_type == "plan_revision":
                    adaptive_state_ref["plan_version"] = (
                        int(adaptive_state_ref.get("plan_version", 1) or 1) + 1
                    )
                    mirrored["plan_version"] = adaptive_state_ref["plan_version"]
                    adaptive_state_ref["last_revision"] = mirrored
                elif event_type == "approval_required":
                    adaptive_state_ref["approval_required"] = mirrored
                    # Halt further task execution: adaptive changes that need
                    # approval are never spent without a tenant decision.
                    cancel_event.set()
                elif event_type == "task_reassigned":
                    adaptive_state_ref.setdefault("reassigned", []).append(mirrored)
                self.store.add_event(execution_id, token, event_type, mirrored)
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

    def _make_usage(self, record: dict):
        from ..services.usage import InMemoryUsageStore, UsageTracker

        execution_id = str(record.get("id"))
        if hasattr(self.store, "session_factory"):
            bridge: Any = SqlAlchemyUsageBridge(self.store.session_factory)
        else:
            bridge = InMemoryUsageStore()
        tracker = UsageTracker(store=bridge, session_id=execution_id)
        return tracker, bridge, execution_id

    def _persist_tasks(self, execution_id: Any, tasks: Sequence[dict]) -> None:
        from sqlalchemy import text

        if not hasattr(self.store, "session_factory"):
            return
        with self.store._session() as db:
            for index, task in enumerate(tasks):
                task_id = str(_field(task, "id", "task_id", default=f"t{index + 1}"))
                spec: dict[str, Any] = {
                    "role": _field(task, "role", default="agent"),
                    "task": _field(task, "task", "description", default=""),
                    "depends_on": list(_field(task, "depends_on", "dependencies", default=[]) or []),
                    "max_retries": int(_field(task, "max_retries", default=0) or 0),
                    "model_id": _field(task, "model_id", default=None),
                    "alternate_models": list(_field(task, "alternate_models", default=[]) or []),
                    "estimated_cost_usd": float(_field(task, "estimated_cost_usd", default=0) or 0),
                }
                db.execute(
                    text(
                        "INSERT INTO execution_tasks (execution_id, name, description, "
                        "status, input, output, order_index, created_at, updated_at) "
                        "VALUES (:eid, :name, :description, 'QUEUED', :input, :output, "
                        ":idx, :now, :now)"
                    ),
                    {
                        "eid": str(execution_id),
                        "name": task_id,
                        "description": str(spec["task"])[:4000],
                        "input": _json(spec),
                        "output": _json({"state": "QUEUED"}),
                        "idx": index,
                        "now": _now(),
                    },
                )
            db.commit()

    def _persist_assigned_models(self, execution_id: Any, result: Any) -> None:
        from sqlalchemy import text

        if not hasattr(self.store, "session_factory"):
            return
        runs = _field(result, "runs", default=[]) or []
        if not runs:
            return
        try:
            with self.store._session() as db:
                for run in runs:
                    task_id = str(_field(run, "task_id", default="") or "")
                    model_name = _field(run, "model_id", default=None)
                    if not task_id or model_name is None:
                        continue
                    # WV-R1: resolve numeric model id locally (no _pk helper
                    # exists on ExecutionWorker).
                    mid = None
                    try:
                        _row = db.execute(
                            text("SELECT id FROM models WHERE name=:name LIMIT 1"),
                            {"name": str(model_name)},
                        ).first()
                        mid = int(_row[0]) if _row else None
                    except Exception:
                        mid = None
                    if mid is None:
                        try:
                            mid = int(model_name)
                        except (TypeError, ValueError):
                            mid = None
                    if mid is None:
                        continue
                    # Tasks persist the spec id inside the input JSON; match
                    # on that first, then the legacy name column.
                    _cur = db.execute(
                        text(
                            "UPDATE execution_tasks SET assigned_model_id=:mid "
                            "WHERE execution_id=:eid AND json_extract(input, '$.id')=:tid"
                        ),
                        {"mid": mid, "eid": str(execution_id), "tid": task_id},
                    )
                    if not getattr(_cur, "rowcount", 0):
                        db.execute(
                            text(
                                "UPDATE execution_tasks SET assigned_model_id=:mid "
                                "WHERE execution_id=:eid AND name=:name"
                            ),
                            {"mid": mid, "eid": str(execution_id), "name": task_id},
                        )
                db.commit()
        except Exception:
            pass

    def _default_validator(self, result: Any) -> dict:
        runs = _field(result, "runs", default=[]) or []
        failures = [
            f"{_field(run, 'task_id', default='?')}: {_field(run, 'error', default='failed')}"
            for run in runs
            if _value(_field(run, "state", default="")) not in ("COMPLETED", "")
        ]
        return {
            "valid": not failures and _value(_field(result, "status", default="")) != "FAILED",
            "failures": failures,
            "checks": ["all_agents_terminal"],
        }

    def _settle_reservation(
        self, tracker: Any, reservation: Optional[dict], final: str, result: Any
    ) -> None:
        if not reservation or tracker is None:
            return
        rid = reservation.get("id")
        if not rid:
            return
        cost = float(_field(result, "total_cost_usd", default=0) or 0)
        tokens = int(_field(result, "total_tokens", default=0) or 0)
        try:
            if final == "CANCELLED":
                tracker.store.update_reservation(None, rid, {"status": "RELEASED"})
            else:
                tracker.reconcile(
                    rid, actual_tokens=tokens, actual_cost_usd=cost, session=None
                )
        except Exception as exc:
            self.store.add_event(
                result.get("execution_id") if isinstance(result, dict) else None,
                None,
                "USAGE_RECONCILIATION_ERROR",
                {"error": f"{type(exc).__name__}: {exc}"},
            )

    def _make_adaptive_controller(
        self,
        record: dict,
        request_meta: Mapping[str, Any],
        budget_remaining: float | None,
        escalation: Optional[Callable[..., Any]],
    ) -> Optional[_ApprovalAwareController]:
        """Build a bounded controller from the reservation and call-time config."""
        from ..core.config import (
            skept_adaptive_enabled,
            skept_max_adaptive_revisions,
            skept_require_approval_on_cost_increase_pct,
        )

        if not (bool(request_meta.get("adaptive")) and skept_adaptive_enabled()):
            return None
        controller = self.adaptive_controller
        if controller is None:
            from ..services.adaptive_controller import AdaptiveController

            controller = AdaptiveController(
                router=escalation,
                budget_remaining=budget_remaining,
                max_replans=skept_max_adaptive_revisions(),
            )
        else:
            try:
                if getattr(controller, "initial_budget", None) is None:
                    controller.initial_budget = budget_remaining
                if getattr(controller, "router", None) is None and escalation is not None:
                    controller.router = escalation
            except Exception:
                pass
        wrapped = _ApprovalAwareController(controller, budget_remaining=budget_remaining)
        self.store.add_event(
            record.get("id"),
            record.get("job_token"),
            "ADAPTIVE_CONFIG",
            {
                "adaptive": True,
                "budget_remaining": budget_remaining,
                "max_replans": skept_max_adaptive_revisions(),
                "requires_approval_pct": skept_require_approval_on_cost_increase_pct(),
                "chosen_mode": request_meta.get("chosen_mode"),
            },
        )
        return wrapped

    def _pause_for_approval(
        self,
        record: dict,
        tracker: Any,
        reservation: Optional[dict],
        adaptive_state: Mapping[str, Any],
        approval: Any,
    ) -> str:
        """Pause a paused-by-approval run without recording any spend."""
        summary = dict(approval) if isinstance(approval, Mapping) else {"value": approval}
        summary.update(
            {
                "status": "AWAITING_APPROVAL",
                "plan_version": adaptive_state.get("plan_version", 1),
                "reason": summary.get("reason") or "adaptive revision requires approval",
                "changes": summary.get("changes") or [],
            }
        )
        # Release the reservation: no tokens are billed while awaiting a tenant
        # decision. Approve re-queues with a fresh token; reject cancels.
        self._settle_reservation(tracker, reservation, "CANCELLED", {})
        self._transition(record, "AWAITING_APPROVAL", summary)
        self.store.add_event(
            record.get("id"), record.get("job_token"), "approval_required", summary
        )
        return "AWAITING_APPROVAL"

    async def _run_execution(self, record: dict) -> str:
        execution_id = record.get("id")
        token = record.get("job_token")
        store = self.store
        cancel_event = asyncio.Event()
        adaptive_state: dict[str, Any] = {}
        progress = self._progress_handler(record, cancel_event, adaptive_state)

        def cancel_check() -> bool:
            return self._is_cancelled(record) or cancel_event.is_set()

        tasks = store.get_tasks(execution_id) or []
        has_plan = bool(tasks)
        tracker: Any = None
        reservation: Optional[dict] = None
        result_dict: dict = {}
        prompt = str(record.get("prompt") or "")
        try:
            if not has_plan:
                if not self._transition(
                    record, "ANALYZING", {"prompt_preview": prompt[:500]}
                ):
                    return "CANCELLED"
                analysis = _as_dict(
                    await _call_hook(self.analyzer, prompt, {}) or {"prompt": prompt}
                )
                store.add_event(execution_id, token, "ANALYSIS", analysis)
                if cancel_check():
                    return self._finalize(record, "CANCELLED", {"reason": "cancelled"})
                if not self._transition(
                    record, "PLANNING", {"analysis_keys": sorted(analysis)}
                ):
                    return "CANCELLED"
                plan = _as_dict(await _call_hook(self.planner, analysis) or {})
                tasks = self._extract_tasks(plan, record, prompt)
                self._persist_tasks(execution_id, tasks)
                store.add_event(
                    execution_id,
                    token,
                    "PLAN",
                    {"task_ids": [_field(t, "id", default="") for t in tasks]},
                )
                if cancel_check():
                    return self._finalize(record, "CANCELLED", {"reason": "cancelled"})
                if not self._transition(record, "ROUTING", {"task_count": len(tasks)}):
                    return "CANCELLED"
                budget = record.get("budget")
                decision = _as_dict(
                    await _call_hook(self.router, analysis, tasks, None, budget) or {}
                )
                store.add_event(execution_id, token, "ROUTE_DECISION", decision)

            if cancel_check():
                return self._finalize(record, "CANCELLED", {"reason": "cancelled"})

            decision = store.get_routing_decision(execution_id) or {}
            mode = _value(_field(decision, "mode", "execution_mode", default=None)) or _value(
                record.get("mode")
            ) or SINGLE
            model_id = _field(decision, "model_id", "selected_model_id", default=None)
            budget = record.get("budget")
            candidates = list(_field(decision, "candidates", default=[]) or [])

            tracker, _bridge, _sid = self._make_usage(record)
            reserve_amount = float(budget) if budget is not None else 0.05
            already_settled = False
            try:
                existing = tracker.store.list_reservations(
                    None, {"execution_id": execution_id}
                )
            except Exception:
                existing = []
            if existing:
                # Same job token replayed: never reserve or bill twice.
                reservation = existing[-1]
                already_settled = _value(reservation.get("status")) in (
                    "RECONCILED", "RELEASED"
                )
                if already_settled:
                    reservation = None  # settlement already happened; no new charge
            else:
                try:
                    reservation = tracker.reserve(
                        session=None,
                        org_id=record.get("organization_id"),
                        user_id=record.get("user_id"),
                        amount_usd=reserve_amount,
                        session_id=str(execution_id),
                        provider="mock",
                        model_id=str(model_id) if model_id else None,
                        check_limits=False,
                        metadata={"execution_id": str(execution_id), "mode": mode},
                    )
                except Exception as exc:
                    store.add_event(
                        execution_id, token, "USAGE_RESERVATION_ERROR",
                        {"error": f"{type(exc).__name__}: {exc}"},
                    )

            if not self._transition(
                record,
                "RUNNING",
                {"mode": mode, "model_id": model_id, "task_count": len(tasks)},
            ):
                final = "CANCELLED"
                self._settle_reservation(tracker, reservation, final, {})
                return self._finalize(record, final, {"reason": "cancelled"})

            # Per-task canonical routing for MULTI_MODEL_MULTI. Fresh evidence per
            # task (no cross-task cache); escalation reuses the canonical candidate
            # order captured for that task.
            _org_id = record.get("organization_id")
            try:
                _org_id = int(_org_id) if _org_id is not None else None
            except (TypeError, ValueError):
                _org_id = None
            _user_id = record.get("user_id")
            try:
                _user_id = int(_user_id) if _user_id is not None else None
            except (TypeError, ValueError):
                _user_id = None
            _budget = budget
            try:
                _budget = float(_budget) if _budget is not None else None
            except (TypeError, ValueError):
                _budget = None
            _db_factory = getattr(self.store, "session_factory", None) or self.db_session_factory
            _task_candidates: dict[Any, list[str]] = {}

            def _role_category(task: Any) -> str:
                role = str(_field(task, "role", default="") or "").lower()
                md = _field(task, "metadata", default={}) or {}
                if isinstance(md, Mapping) and md.get("task_category"):
                    return str(md.get("task_category"))
                if "research" in role:
                    return "knowledge"
                if "plan" in role:
                    return "general"
                if "develop" in role or "execut" in role or "code" in role or "implement" in role:
                    return "coding"
                if "review" in role or "validat" in role or "reason" in role or "critic" in role:
                    return "reasoning"
                if "analy" in role:
                    return "analysis"
                return "general"

            def _profile_to_candidate(profile: Any, snap: Any, category: str = "general") -> dict:
                cand: dict[str, Any] = {
                    "model_id": str(getattr(profile, "name", "")),
                    "id": str(getattr(profile, "name", "")),
                    "enabled": bool(getattr(profile, "enabled", False)),
                    "provider": {
                        "enabled": bool((getattr(profile, "extra", {}) or {}).get("provider_enabled", True)),
                        "healthy": bool((getattr(profile, "extra", {}) or {}).get("provider_healthy", True)),
                    },
                    "capabilities": list(getattr(profile, "capabilities", []) or []),
                    "context_window": int(getattr(profile, "context_window", 0) or 0),
                    "supports_tools": bool(getattr(profile, "supports_tools", False)),
                    "_model_db_id": getattr(profile, "model_id", None),
                    "system_load": snap,
                    "is_mock": bool((getattr(profile, "extra", {}) or {}).get("is_mock", False)),
                }
                in_cost = getattr(profile, "input_cost", None)
                out_cost = getattr(profile, "output_cost", None)
                if in_cost is not None:
                    cand["input_price"] = float(in_cost)
                    cand["input_cost_per_1m"] = float(in_cost)
                    cand["input_cost_per_1k_tokens"] = float(in_cost) / 1000.0
                if out_cost is not None:
                    cand["output_price"] = float(out_cost)
                    cand["output_cost_per_1m"] = float(out_cost)
                    cand["output_cost_per_1k_tokens"] = float(out_cost) / 1000.0
                bench = getattr(profile, "benchmark", None) or {}
                if isinstance(bench, Mapping) and bench:
                    # WV-B1: domain-specific benchmark first, not first value.
                    _keys = [category, "code" if category == "coding" else category,
                             "coding" if category == "code" else category,
                             "overall", "general", "quality"]
                    _picked = None
                    for _k in _keys:
                        if _k in bench and bench.get(_k) is not None:
                            _picked = bench.get(_k)
                            break
                    if _picked is None:
                        _vals = [v for v in bench.values() if isinstance(v, (int, float))]
                        _picked = (sum(_vals) / len(_vals)) if _vals else None
                    if _picked is not None:
                        try:
                            cand["bench_score"] = float(_picked)
                        except Exception:
                            pass
                return cand

            async def canonical_router(task: Any, *extra: Any, **kw: Any) -> Any:
                # Escalation path: second positional is a reason string.
                task_id = _field(task, "id", "task_id", default=None)
                if task_id is None and isinstance(task, Mapping):
                    task_id = task.get("id") or task.get("task_id")
                task_key = str(task_id) if task_id is not None else None
                is_escalation = len(extra) >= 1 and isinstance(extra[0], str)
                if is_escalation:
                    reason = extra[0]
                    info = extra[1] if len(extra) > 1 and isinstance(extra[1], Mapping) else {}
                    current = info.get("current_model_id") if isinstance(info, Mapping) else None
                    cands = _task_candidates.get(task_key, [])
                    for picked in cands:
                        if picked and str(picked) != str(current):
                            if isinstance(info, dict):
                                info["skipped_same"] = True
                            return str(picked)
                    if isinstance(info, dict):
                        info["skipped_same"] = False
                    return None
                # Routing path.
                category = _role_category(task)
                md = _field(task, "metadata", default={}) or {}
                if not isinstance(md, Mapping):
                    md = {}
                caps = list(md.get("capabilities") or [])
                # WV-B3: planner stage capabilities (validation/summarization)
                # are not TaskAnalysis capabilities — filter to the known
                # vocabulary instead of failing route() validation outright.
                try:
                    from app.services.analyzer import KNOWN_CAPABILITIES as _KC

                    caps = [c for c in caps if c in _KC]
                except Exception:
                    pass
                prompt_text = str(_field(task, "task", "description", default="") or record.get("prompt") or "")
                analysis = {
                    "intent": prompt_text[:200],
                    "task_category": category,
                    "complexity": int(md.get("complexity") or 3),
                    "required_capabilities": caps,
                    "required_tools": list(md.get("required_tools") or []),
                    "expected_deliverable": "complete written response",
                    "context_tokens_estimate": int(md.get("context_tokens_estimate") or max(1, len(prompt_text) // 4)),
                    "execution_budget_usd": float(_budget or 0.05),
                    "needs_clarification": False,
                    "recommended_mode": "MULTI_MODEL_MULTI",
                }
                session = None
                try:
                    if callable(_db_factory):
                        session = _db_factory()
                except Exception:
                    session = None
                profiles = []
                try:
                    from app.services.model_profile import build_profiles

                    profiles = build_profiles(session, _org_id) if session is not None else []
                except Exception:
                    profiles = []
                snaps: dict = {}
                try:
                    if session is not None:
                        from app.services.system_load import snapshot_from_db

                        snaps = snapshot_from_db(session, [p.model_id for p in profiles]) or {}
                except Exception:
                    snaps = {}
                cand_list = [_profile_to_candidate(p, snaps.get(p.model_id), category) for p in profiles]
                # Filter to enabled/healthy by leaving router to filter; but ensure non-empty.
                if not cand_list:
                    # Fall back to static candidates already on the decision (best-effort).
                    cand_list = list(candidates or [])
                user_strategy = None
                try:
                    user_strategy = (record.get("metadata") or {}).get("strategy") if isinstance(record.get("metadata"), Mapping) else None
                except Exception:
                    user_strategy = None
                strategy = user_strategy or _field(record, "strategy", default=None)
                try:
                    from app.services.router import ModelRouter

                    decision = ModelRouter().route(
                        analysis,
                        [task],
                        "BALANCED",
                        _budget,
                        cand_list,
                        strategy=strategy if strategy else None,
                        organization_id=_org_id,
                        db_session=session,
                        user_id=_user_id,
                    )
                except Exception:
                    try:
                        if session is not None:
                            session.close()
                    except Exception:
                        pass
                    return None
                try:
                    if session is not None:
                        session.close()
                except Exception:
                    pass
                selected = getattr(decision, "selected_model_id", None) or getattr(decision, "model_id", None)
                cand_ids = []
                for c in getattr(decision, "candidates", []) or []:
                    mid = getattr(c, "model_id", None)
                    if mid is None and isinstance(c, Mapping):
                        mid = c.get("model_id") or c.get("id")
                    if mid is not None:
                        cand_ids.append(str(mid))
                if not cand_ids and selected is not None:
                    cand_ids = [str(selected)]
                if task_key is not None:
                    _task_candidates[task_key] = cand_ids
                return str(selected) if selected is not None else None

            # Mode-aware wiring: SAME has no escalation/model-switch; MULTI uses canonical.
            _mode_str = str(mode).strip().upper()
            if _mode_str in ("SAME_MODEL_MULTI", "MULTI_SAME_MODEL", "B"):
                canonical = None
                escalation_callback_arg = None
                router_arg = None if model_id is not None else (self.router if candidates else None)
            elif _mode_str in ("MULTI_MODEL_MULTI", "MULTI_MODEL", "C"):
                canonical = canonical_router
                escalation_callback_arg = canonical_router
                router_arg = canonical_router
            else:
                canonical = None
                escalation_callback_arg = (escalation_cb if False else (self.router if candidates else None))
                # keep legacy heuristic for unknown/single? single uses model_id
                router_arg = self.router if candidates else None

            # legacy heuristic escalation (kept for non-multi modes only if candidates)
            def _legacy_escalation(task: Any, reason: str, info: dict) -> Optional[str]:
                current = info.get("current_model_id") if isinstance(info, dict) else None
                for candidate in candidates:
                    picked = _field(candidate, "model_id", "model", default=None)
                    if picked and str(picked) != str(current):
                        if isinstance(info, dict):
                            info["skipped_same"] = True
                        return str(picked)
                if isinstance(info, dict):
                    info["skipped_same"] = False
                if candidates:
                    picked = _field(candidates[0], "model_id", "model", default=None)
                    if picked:
                        return str(picked)
                return None

            if _mode_str not in ("MULTI_MODEL_MULTI", "MULTI_MODEL", "C", "SAME_MODEL_MULTI", "MULTI_SAME_MODEL", "B"):
                escalation_callback_arg = _legacy_escalation if candidates else None
                router_arg = self.router if candidates else None

            validator = self.validator or self._default_validator

            # Adaptive dispatch is opt-in via request metadata and the call-time
            # config switch. The controller's remaining budget comes from the
            # worker's own reservation, not from an invented number.
            request_meta = self._request_metadata(record, tasks)
            from ..core.config import skept_adaptive_enabled

            adaptive_requested = bool(request_meta.get("adaptive")) and skept_adaptive_enabled()
            reservation_amount = (
                _field(reservation, "amount_usd", "amount", default=None)
                if isinstance(reservation, Mapping)
                else None
            )
            try:
                spent = float(_field(tracker, "spent_usd", default=0.0) or 0.0)
            except (TypeError, ValueError):
                spent = 0.0
            try:
                budget_remaining = max(
                    0.0,
                    float(
                        reservation_amount if reservation_amount is not None else reserve_amount
                    )
                    - spent,
                )
            except (TypeError, ValueError):
                budget_remaining = float(reserve_amount or 0.0)
            controller = (
                self._make_adaptive_controller(
                    record, request_meta, budget_remaining, escalation_callback_arg
                )
                if adaptive_requested
                else None
            )
            run_context = self._load_run_context(execution_id, token)
            result = await self.orchestrator.dispatch(
                mode,
                tasks,
                budget={"max_cost_usd": float(budget)} if budget is not None else None,
                model_id=model_id,
                router=router_arg if (mode == MULTI_MODEL_MULTI or model_id is None) else None,
                escalation_callback=escalation_callback_arg,
                progress_callback=progress,
                adaptive=adaptive_requested,
                adaptive_controller=controller,
                context={
                    "provider_health": request_meta.get("provider_health"),
                    "adaptive": adaptive_requested,
                    "adaptive_request_metadata": request_meta,
                    "checkpoints": store.get_checkpoints(execution_id),
                    "cancel_event": cancel_event,
                    "cancel_check": cancel_check,
                    "prompt": prompt,
                    "run_context": run_context,
                    "org_id": record.get("organization_id"),
                    "user_id": record.get("user_id"),
                    "project_id": record.get("project_id"),
                    "asset_exists": self._asset_exists,
                    "provider": "mock",
                    "session_id": str(execution_id),
                    "db_session": None,
                    "execution_id": str(execution_id),
                },
            )
            # Persist resolved per-task model ids (best-effort).
            try:
                self._persist_assigned_models(execution_id, result)
            except Exception:
                pass
            approval = adaptive_state.get("approval_required")
            if approval is None and controller is not None:
                last = getattr(controller, "last_revision", None)
                if isinstance(last, Mapping) and last.get("requires_approval"):
                    approval = dict(last)
            if approval:
                # Material scope/budget change: pause without spending. Only a
                # tenant approval can re-queue the job (never auto-approved).
                return self._pause_for_approval(
                    record, tracker, reservation, adaptive_state, approval
                )
            if cancel_check():
                final = "CANCELLED"
                self._settle_reservation(tracker, reservation, final, result)
                return self._finalize(
                    record, final, {"reason": "cancelled during run"}, result=_as_dict(result)
                )

            if not self._transition(
                record, "VALIDATING", {"status": _value(_field(result, "status", default=""))}
            ):
                final = "CANCELLED"
                self._settle_reservation(tracker, reservation, final, result)
                return self._finalize(record, final, {"reason": "cancelled"})

            validation = await _call_hook(validator, result) if self.validator else validator(result)
            ok = _validation_ok(validation, result)
            run_status = _value(_field(result, "status", default="COMPLETED"))
            final = "COMPLETED" if ok and run_status != "FAILED" else "FAILED"
            error = None if final == "COMPLETED" else (
                _result_error(result)
                or ("validation failed" if not ok else "orchestration failed")
            )
            payload = {
                "status": run_status,
                "duration_s": _field(result, "duration_s", default=None),
                "total_cost_usd": _field(result, "total_cost_usd", default=None),
                # True when the stand-in wrote the answer, whichever model was picked.
                "simulated": self.answers_are_simulated,
            }
            if validation is not None:
                payload["validation"] = _as_dict(validation)
            result_dict = _as_dict(result)
            self._settle_reservation(tracker, reservation, final, result)
            return self._finalize(
                record, final, payload, result=result_dict, error=error
            )
        except ExecutionCancelled:
            approval = adaptive_state.get("approval_required")
            if approval:
                return self._pause_for_approval(
                    record, tracker, reservation, adaptive_state, approval
                )
            self._settle_reservation(tracker, reservation, "CANCELLED", result_dict)
            return self._finalize(record, "CANCELLED", {"reason": "cancelled"})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            approval = adaptive_state.get("approval_required")
            if approval:
                return self._pause_for_approval(
                    record, tracker, reservation, adaptive_state, approval
                )
            error = f"{type(exc).__name__}: {exc}"
            if self._is_cancelled(record):
                final = "CANCELLED"
                self._settle_reservation(tracker, reservation, final, result_dict)
                return self._finalize(record, final, {"reason": "cancelled"}, error=error)
            self._settle_reservation(tracker, reservation, "FAILED", result_dict)
            return self._finalize(
                record, "FAILED", {"error": error}, error=error
            )

    def _load_run_context(self, execution_id: Any, token: Any) -> Any:
        """Earlier chat messages and project material for this run, or None."""
        if not hasattr(self.store, "session_factory"):
            return None
        try:
            from ..models import Execution
            from ..services.run_context import build_run_context

            with self.store._session() as db:
                execution = db.get(Execution, int(execution_id))
                if execution is None or (
                    execution.conversation_id is None and execution.project_id is None
                ):
                    return None
                run_context = build_run_context(db, execution)
        except Exception as exc:
            self.store.add_event(
                execution_id, token, "CONTEXT_SKIPPED", {"error": f"{type(exc).__name__}: {exc}"}
            )
            return None
        self.store.add_event(execution_id, token, "CONTEXT", run_context.summary())
        return run_context

    def _save_to_chat(self, execution_id: Any, status: str, outputs: Mapping[str, Any]) -> bool:
        """Save the answer to the run's chat. True when the run belongs to one."""
        if not hasattr(self.store, "session_factory"):
            return False
        try:
            from ..models import Execution
            from ..services.run_context import FAILED_NOTE, NOTE_ROLE, record_message

            with self.store._session() as db:
                execution = db.get(Execution, int(execution_id))
                if execution is None or execution.conversation_id is None:
                    return False
                if status == "COMPLETED":
                    texts = [str(text) for text in outputs.values() if str(text or "").strip()]
                    record_message(db, execution, "assistant", "\n\n".join(texts))
                elif status == "FAILED":
                    record_message(db, execution, NOTE_ROLE, FAILED_NOTE)
                db.commit()
                return True
        except Exception as exc:
            logger.warning("chat reply was not saved: %s", type(exc).__name__)
            return False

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
        if isinstance(result, Mapping):
            cost = _field(result, "total_cost_usd", default=None)
            if cost is not None:
                patch["total_cost"] = float(cost or 0)
        saved = self.store.set_status(
            record.get("id"), record.get("job_token"), status, patch
        )
        in_chat = False
        if saved:
            in_chat = self._save_to_chat(
                record.get("id"), status, _field(result, "outputs", default={}) or {}
            )
        self.store.add_event(
            record.get("id"), record.get("job_token"), status, payload or {}
        )
        if status == "FAILED" and error:
            self.store.add_event(
                record.get("id"),
                record.get("job_token"),
                "EXECUTION_ERROR",
                {"error": error},
            )
        if status == "COMPLETED" and result is not None:
            outputs = _field(result, "outputs", default={}) or {}
            content = "\n\n".join(
                f"## {task_id}\n{output}" for task_id, output in outputs.items()
            ) or str(_field(result, "artifacts", default={}) or "")
            name = f"deliverable-{record.get('id')}.md"
            if not self.store.has_artifact(record.get("id"), name):
                self.store.add_artifact(
                    record.get("id"),
                    name,
                    {
                        "content": content,
                        "kind": "deliverable",
                        "uri": f"execution://{record.get('id')}/{name}",
                        "content_type": "text/markdown",
                    },
                )
            # WV-E1 continuity: project-scoped executions also update the
            # project's stable deliverable.md file in place (same file id),
            # so a follow-up modification evolves the existing artifact
            # instead of orphaning per-execution copies.
            try:
                from sqlalchemy import text as _sa_text

                with self.store._session() as _db:
                    _row = _db.execute(
                        _sa_text("SELECT project_id, organization_id FROM executions WHERE id=:id"),
                        {"id": record.get("id")},
                    ).first()
                    _pid = _row[0] if _row else None
                    _org = _row[1] if _row else None
                    try:
                        _exec_id = int(record.get("id"))
                    except (TypeError, ValueError):
                        _exec_id = record.get("id")

                    class _Proj:
                        pass

                    class _User:
                        pass

                    _proj = _Proj()
                    _proj.id = _pid
                    _proj.organization_id = _org
                    _user = _User()
                    _user.id = None
                    _user.organization_id = _org

                    # A chat reply lives in its chat; it isn't a project file.
                    if _pid is not None and content and not in_chat:
                        from app.services import project_files as pf

                        try:
                            pf.put_file_versioned(
                                _db,
                                project=_proj,
                                user=_user,
                                folder="",
                                name="deliverable.md",
                                data=content.encode("utf-8"),
                                content_type="text/markdown",
                                execution_id=_exec_id,
                            )
                        except Exception:
                            pass

                    # Per-task output_files sync (COMPLETED gate above).
                    if _pid is not None:
                        from app.services import project_files as pf
                        from pathlib import PurePosixPath

                        _outputs = outputs or {}
                        _tasks = []
                        try:
                            _tasks = self.store.get_tasks(record.get("id")) or []
                        except Exception:
                            _tasks = []
                        for _t in _tasks:
                            try:
                                _meta = _t.get("metadata") if isinstance(_t, dict) else {}
                                if not isinstance(_meta, dict):
                                    _meta = {}
                                _of = _meta.get("output_files")
                                if not isinstance(_of, list):
                                    _req = _meta.get("request")
                                    if isinstance(_req, dict):
                                        _of = _req.get("output_files")
                                if not isinstance(_of, list):
                                    _raw = _meta.get("metadata")
                                    if isinstance(_raw, dict):
                                        _of = _raw.get("output_files")
                                if not isinstance(_of, list) or not _of:
                                    continue
                                _path = str(_of[0])
                                _pp = PurePosixPath(_path)
                                _name = _pp.name
                                _folder = str(_pp.parent)
                                if _folder in ("", "."):
                                    _folder = ""
                                if not _name:
                                    continue
                                _tid = _t.get("id")
                                if _tid is None:
                                    _tid = _t.get("task_id")
                                _text = _outputs.get(_tid)
                                if _text is None and _tid is not None:
                                    _text = _outputs.get(str(_tid))
                                if not isinstance(_text, str):
                                    if _text is None:
                                        continue
                                    _text = str(_text)
                                if not _text:
                                    continue
                                try:
                                    pf.put_file_versioned(
                                        _db,
                                        project=_proj,
                                        user=_user,
                                        folder=_folder,
                                        name=_name,
                                        data=_text.encode("utf-8"),
                                        content_type="text/markdown",
                                        execution_id=_exec_id,
                                    )
                                except Exception:
                                    pass
                            except Exception:
                                pass
                        try:
                            _db.commit()
                        except Exception:
                            pass
            except Exception:
                pass
        return status

    @staticmethod
    def _payload(record: Mapping[str, Any]) -> dict:
        for key in ("payload", "request", "input"):
            value = _parse(record.get(key), {})
            if isinstance(value, dict) and value:
                return value
        return {}

    @staticmethod
    def _request_metadata(record: Mapping[str, Any], tasks: Sequence[Mapping[str, Any]]) -> dict:
        """Read the execution metadata persisted on the record/task specs.

        The API writes request flags into each task spec's ``metadata`` during
        enqueue; in-memory callers may set them directly on the record. Only
        the known dispatch keys are surfaced so task capability metadata is
        never mistaken for request metadata.
        """
        keys = {
            "adaptive", "hard_budget", "strategy", "chosen_mode", "strategy_estimates",
            "classification", "plan_version", "provider_health", "request",
        }
        out: dict[str, Any] = {}
        for source in (record, *(list(tasks or []))):
            if not isinstance(source, Mapping):
                continue
            meta = source.get("metadata")
            if isinstance(meta, str):
                meta = _parse(meta, {})
            if not isinstance(meta, Mapping):
                continue
            for key in keys:
                if key in meta and key not in out:
                    out[key] = meta[key]
        nested = out.get("request")
        if isinstance(nested, Mapping):
            merged = dict(nested)
            merged.update({k: v for k, v in out.items() if k != "request"})
            out = merged
        return out

    @staticmethod
    def _extract_tasks(plan: Mapping[str, Any], record: Mapping[str, Any], prompt: str) -> list:
        for source in (plan, record):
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
            raise RuntimeError(
                "run_once() cannot be called inside an event loop; use run_once_async()"
            )
        claimed = self.poll_db_for_queued()
        for record in claimed:
            asyncio.run(self._run_execution(record))
        return len(claimed)

    async def run_once_async(self, limit: Optional[int] = None) -> int:
        claimed = self.poll_db_for_queued(limit)
        for record in claimed:
            await self._run_execution(record)
        return len(claimed)

    def run_by_id(self, execution_id: Any) -> bool:
        """Claim one specific execution (API dev endpoint)."""
        record = self.store.get(execution_id)
        if not record or _value(record.get("status")) != "QUEUED":
            return False
        expected = record.get("job_token")
        new_token = str(uuid.uuid4())
        if not self.store.claim(execution_id, expected, new_token, self.config.worker_id):
            return False
        record["job_token"] = new_token
        record["status"] = "ANALYZING"
        record["tasks"] = self.store.get_tasks(execution_id)
        asyncio.run(self._run_execution(record))
        return True

    def _deliver_chat_app_replies(self) -> None:
        """Send finished answers back to connected chat apps, such as Telegram."""
        try:
            from ..services.integrations.service import deliver_pending_replies

            with self.store._session() as db:
                deliver_pending_replies(db)
        except Exception as exc:
            logger.warning("chat app replies were not delivered: %s", type(exc).__name__)

    def loop_forever(self, *, recover_on_start: bool = True) -> None:
        """In-process polling loop. Ctrl-C / stop_requested exits cleanly."""
        if recover_on_start:
            self.recovery_on_startup()
        while not self.stop_requested:
            try:
                processed = self.run_once()
                self._deliver_chat_app_replies()
            except KeyboardInterrupt:
                break
            if processed == 0:
                time.sleep(self.config.poll_interval_s)


# ---------------------------------------------------------------------------
# Module-level helpers (requested API surface)
# ---------------------------------------------------------------------------


def poll_db_for_queued(
    store: Any, *, worker_id: Optional[str] = None, limit: int = 5
) -> list[dict]:
    """Claim QUEUED executions using a CAS on ``job_token``."""
    worker = ExecutionWorker(
        store=store,
        config=WorkerConfig(worker_id=worker_id or "worker-poll", batch_size=limit),
    )
    return worker.poll_db_for_queued(limit)


def recovery_on_startup(
    store: Any, *, worker_id: Optional[str] = None, stale_after_s: float = 120.0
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
    "SqlAlchemyUsageBridge",
    "WorkerError",
    "IN_FLIGHT_STATUSES",
    "LIFECYCLE",
    "TERMINAL_STATUSES",
    "poll_db_for_queued",
    "recovery_on_startup",
    "run_once",
    "loop_forever",
]
