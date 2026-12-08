"""Rolling *observed* performance statistics — strictly read-only.

The router may blend measured history into its ranking, but it must never
invent performance data.  This module derives aggregates exclusively from rows
that actually exist in the database:

* ``usage_records``  — measured cost, tokens and (where present) success/latency
* ``executions``     — terminal status and wall-clock duration
* ``benchmark_results`` — measured pass/fail, latency and cost

Queries use SQLAlchemy Core against *reflected* tables, so alternative table
or column names (``usage``, ``bench_results``, ``cost_usd`` vs
``cost_estimate`` ...) are tolerated.  Nothing is written and no missing value
is zero-filled: a metric with no observed samples stays ``None``.  A sample
count below ``min_samples`` (default 5) yields ``stats is None`` and the
explicit reason ``"insufficient history"``.
"""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Mapping, Sequence

try:  # package import (normal application path)
    from .analyzer import detect_category
except ImportError:  # direct-file import in unit tests
    from analyzer import detect_category  # type: ignore

DEFAULT_MIN_SAMPLES = 5
DEFAULT_WINDOW = 200

#: Environment override for the sample-count gate (parsed defensively).
def _env_int(name: str, default: int) -> int:
    try:
        value = int(str(os.getenv(name, "")).strip() or default)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


MODEL_ID_KEYS = ("model_id", "model", "model_name", "model_name_or_id", "modelid", "model_key")
CATEGORY_KEYS = ("task_category", "category", "task_type", "domain", "benchmark_category", "suite_category")
SUCCESS_KEYS = ("success", "passed", "is_success", "succeeded", "successful")
STATUS_KEYS = ("status", "state", "execution_status", "result", "outcome")
LATENCY_KEYS = ("latency_ms", "avg_latency_ms", "duration_ms", "elapsed_ms", "response_ms")
COST_KEYS = ("cost_usd", "cost_estimate", "estimated_cost_usd", "actual_cost_usd", "total_cost", "cost")
PROMPT_KEYS = ("prompt", "task", "description", "input", "text", "name")
START_KEYS = ("started_at", "created_at", "timestamp", "date", "begin_at")
# ``updated_at`` is metadata bookkeeping, never a measured completion time.
END_KEYS = ("finished_at", "completed_at", "ended_at", "end_at")
JSON_KEYS = ("metadata", "extra", "details", "summary", "input", "context", "payload", "attributes")
NAME_KEYS = ("name", "model_name", "display_name", "slug")

_CATEGORY_ALIASES = {
    "code": "coding",
    "code_generation": "coding",
    "software_engineering": "coding",
    "qa": "knowledge",
    "question_answering": "knowledge",
    "math": "math",
    "overall": "general",
    "average": "general",
    "all": "general",
    "chat": "chat",
}

_SUCCESS_STATUS = {"completed", "success", "succeeded", "passed", "ok", "true", "1", "healthy"}
_FAILURE_STATUS = {"failed", "error", "cancelled", "canceled", "timeout", "timed_out", "broken", "false", "0", "blocked"}


# --------------------------------------------------------------------------- #
# Contracts
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class ObservedStats:
    """Aggregates computed from measured rows only (``None`` = unmeasured)."""

    model_id: str
    task_category: str
    success_rate: float | None
    avg_latency_ms: float | None
    avg_cost_usd: float | None
    n_samples: int
    min_samples: int
    sources: tuple[str, ...] = ()

    @property
    def sufficient(self) -> bool:
        return self.n_samples >= self.min_samples

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "task_category": self.task_category,
            "success_rate": self.success_rate,
            "avg_latency_ms": self.avg_latency_ms,
            "avg_cost_usd": self.avg_cost_usd,
            "n_samples": self.n_samples,
            "min_samples": self.min_samples,
            "sources": list(self.sources),
        }


@dataclass(frozen=True)
class Observation:
    """Result of a history lookup: either measured stats or an explicit reason."""

    stats: ObservedStats | None
    reason: str = ""

    @property
    def sufficient(self) -> bool:
        return self.stats is not None and self.stats.sufficient

    def to_dict(self) -> dict[str, Any]:
        return {
            "stats": self.stats.to_dict() if self.stats else None,
            "reason": self.reason,
        }


# --------------------------------------------------------------------------- #
# Pure normalization helpers
# --------------------------------------------------------------------------- #


def _as_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "_mapping"):  # SQLAlchemy Row
        try:
            return dict(value._mapping)
        except Exception:
            pass
    if hasattr(value, "model_dump"):
        try:
            return dict(value.model_dump())
        except Exception:
            pass
    try:
        return {k: v for k, v in vars(value).items() if not k.startswith("_")}
    except TypeError:
        return {}


def _first(data: Mapping[str, Any], keys: Sequence[str], default: Any = None) -> Any:
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    return default


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _as_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in _SUCCESS_STATUS:
        return True
    if text in _FAILURE_STATUS:
        return False
    return None


def _canonical_category(value: Any) -> str | None:
    if value is None:
        return None
    token = re.sub(r"[^a-z0-9_]", "_", str(value).strip().lower()).strip("_")
    if not token:
        return None
    return _CATEGORY_ALIASES.get(token, token)


def _json_object(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return dict(parsed) if isinstance(parsed, Mapping) else {}
    return {}


def _model_alias(key: Any) -> str | None:
    if key is None:
        return None
    text = str(key).strip()
    return text or None


def _duration_ms(row: Mapping[str, Any]) -> float | None:
    start = _first(row, START_KEYS)
    end = _first(row, END_KEYS)
    if start is None or end is None or isinstance(start, bool) or isinstance(end, bool):
        return None
    if isinstance(start, datetime) and isinstance(end, datetime):
        try:
            seconds = (end - start).total_seconds()
        except Exception:
            return None
        return seconds * 1000.0 if seconds >= 0 else None
    if isinstance(start, (int, float)) and isinstance(end, (int, float)):
        seconds = float(end) - float(start)
        # Epoch timestamps; bare durations are covered by LATENCY_KEYS.
        if start > 10_000_000_000 and seconds >= 0:
            return seconds * 1000.0
    return None


def _normalize_observation(row: Mapping[str, Any], source: str) -> dict[str, Any] | None:
    """Turn one measured row into signals; drop rows with no usable signal."""
    data = _as_mapping(row)
    model = _model_alias(_first(data, MODEL_ID_KEYS))
    if model is None:
        return None

    category = _canonical_category(_first(data, CATEGORY_KEYS))
    if category is None:
        for key in JSON_KEYS:
            nested = _json_object(data.get(key))
            category = _canonical_category(_first(nested, CATEGORY_KEYS))
            if category:
                break
    if category is None:
        prompt = _first(data, PROMPT_KEYS)
        if prompt is not None:
            category = detect_category(str(prompt)) if str(prompt).strip() else None
    category = category or "general"

    success = _as_bool(_first(data, SUCCESS_KEYS))
    if success is None:
        status = _first(data, STATUS_KEYS)
        if status is not None:
            success = _as_bool(status)
    if success is None and _first(data, ("error", "error_message")) is not None:
        success = False

    latency = _to_float(_first(data, LATENCY_KEYS))
    if latency is None:
        latency = _duration_ms(data)

    cost = _to_float(_first(data, COST_KEYS))
    if cost is None:
        for key in JSON_KEYS:
            cost = _to_float(_first(_json_object(data.get(key)), COST_KEYS))
            if cost is not None:
                break
    if cost is not None:
        cost = max(0.0, cost)

    if success is None and latency is None and cost is None:
        return None
    return {
        "model": model,
        "model_variants": {model},
        "category": category,
        "success": success,
        "latency_ms": latency,
        "cost_usd": cost,
        "source": source,
    }


def _aggregate(
    model_id: str,
    task_category: str,
    rows: Iterable[Mapping[str, Any]],
    min_samples: int,
) -> Observation:
    successes: list[bool] = []
    latencies: list[float] = []
    costs: list[float] = []
    sources: set[str] = set()
    n_samples = 0
    for row in rows:
        n_samples += 1
        if row.get("source"):
            sources.add(str(row["source"]))
        if row.get("success") is not None:
            successes.append(bool(row["success"]))
        if row.get("latency_ms") is not None:
            latencies.append(float(row["latency_ms"]))
        if row.get("cost_usd") is not None:
            costs.append(float(row["cost_usd"]))

    if n_samples < min_samples:
        return Observation(
            None,
            f"insufficient history ({n_samples} samples < {min_samples} required)",
        )

    stats = ObservedStats(
        model_id=model_id,
        task_category=task_category,
        success_rate=round(sum(successes) / len(successes), 6) if successes else None,
        avg_latency_ms=round(sum(latencies) / len(latencies), 3) if latencies else None,
        avg_cost_usd=round(sum(costs) / len(costs), 6) if costs else None,
        n_samples=n_samples,
        min_samples=min_samples,
        sources=tuple(sorted(sources)),
    )
    return Observation(stats, "")


# --------------------------------------------------------------------------- #
# Read-only database access
# --------------------------------------------------------------------------- #


def _table_kind(name: str) -> str | None:
    lowered = name.lower()
    if "usage" in lowered:
        return "usage"
    if "benchmark" in lowered and "result" in lowered:
        return "benchmark_result"
    if "execution" in lowered and "task" in lowered:
        return "execution_task"
    if re.fullmatch(r"executions?|execution_history|execution_records?", lowered):
        return "execution"
    return None


def _model_alias_map(session: Any) -> dict[str, str]:
    aliases: dict[str, str] = {}
    try:
        from sqlalchemy import MetaData, Table, select

        bind = session.get_bind() if hasattr(session, "get_bind") else getattr(session, "bind", None)
        if bind is None:
            return aliases
        from sqlalchemy import inspect

        for table_name in inspect(bind).get_table_names():
            if table_name.lower() not in {"models", "model", "model_registry", "registered_models"}:
                continue
            table = Table(table_name, MetaData(), autoload_with=bind)
            columns = set(table.columns.keys())
            id_col = next((c for c in ("id", "model_id") if c in columns), None)
            name_col = next((c for c in NAME_KEYS if c in columns), None)
            if not id_col or not name_col:
                continue
            rows = session.execute(select(table.c[id_col], table.c[name_col])).all()
            for raw_id, raw_name in rows:
                if raw_id is not None and raw_name is not None:
                    aliases[str(raw_id)] = str(raw_name)
            break
    except Exception:
        return aliases
    return aliases


def _relation_maps(session: Any) -> dict[str, dict[str, Any]]:
    """Read-only lookups for model/category fields stored in related tables."""
    maps: dict[str, dict[str, Any]] = {
        "run_model": {},
        "run_suite": {},
        "suite_category": {},
        "case_suite": {},
        "exec_prompt": {},
        "exec_model": {},
    }
    try:
        from sqlalchemy import MetaData, Table, inspect, select

        bind = session.get_bind() if hasattr(session, "get_bind") else getattr(session, "bind", None)
        if bind is None:
            return maps
        names = inspect(bind).get_table_names()

        def first_table(hints: tuple[str, ...]) -> Table | None:
            for name in names:
                lowered = name.lower()
                if all(hint in lowered for hint in hints):
                    try:
                        return Table(name, MetaData(), autoload_with=bind)
                    except Exception:
                        return None
            return None

        def pairs(table: Table | None, left: str, right: str) -> list[tuple[Any, Any]]:
            if table is None or left not in table.columns or right not in table.columns:
                return []
            try:
                return list(session.execute(select(table.c[left], table.c[right])).all())
            except Exception:
                return []

        for key, value in pairs(first_table(("benchmark", "run")), "id", "model_id"):
            if key is not None and value is not None:
                maps["run_model"][str(key)] = value
        for key, value in pairs(first_table(("benchmark", "run")), "id", "suite_id"):
            if key is not None and value is not None:
                maps["run_suite"][str(key)] = value
        for key, value in pairs(first_table(("benchmark", "suite")), "id", "category"):
            if key is not None and value is not None:
                maps["suite_category"][str(key)] = value
        for key, value in pairs(first_table(("benchmark", "case")), "id", "suite_id"):
            if key is not None and value is not None:
                maps["case_suite"][str(key)] = value
        for key, value in pairs(first_table(("executions",)), "id", "prompt"):
            if key is not None and value is not None:
                maps["exec_prompt"][str(key)] = value
        for key, value in pairs(first_table(("routing", "decision")), "execution_id", "selected_model_id"):
            if key is not None and value is not None:
                maps["exec_model"][str(key)] = value
        for key, value in pairs(first_table(("execution", "task")), "execution_id", "assigned_model_id"):
            if key is not None and value is not None:
                maps["exec_model"].setdefault(str(key), value)
    except Exception:
        return maps
    return maps


def _enrich_row(data: dict[str, Any], kind: str, maps: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Attach model/category context from related rows without inventing metrics."""
    if data.get("model_id") is None:
        if kind == "benchmark_result":
            run_id = str(_first(data, ("run_id", "benchmark_run_id"), "") or "")
            model = maps["run_model"].get(run_id)
        else:
            exec_id = str(
                data.get("id") if kind == "execution"
                else _first(data, ("execution_id", "exec_id"), "") or ""
            )
            model = maps["exec_model"].get(exec_id)
        if model is not None:
            data["model_id"] = model
    if data.get("category") is None:
        if kind == "benchmark_result":
            run_id = str(_first(data, ("run_id", "benchmark_run_id"), "") or "")
            suite_id = maps["run_suite"].get(run_id)
            if suite_id is None:
                case_id = str(_first(data, ("case_id",), "") or "")
                suite_id = maps["case_suite"].get(case_id)
            category = maps["suite_category"].get(str(suite_id))
            if category is not None:
                data["category"] = category
        elif kind in {"usage", "execution"}:
            exec_id = str(data.get("id") if kind == "execution" else _first(data, ("execution_id",), "") or "")
            prompt = maps["exec_prompt"].get(exec_id)
            if prompt:
                data["prompt"] = prompt
    return data


def _rows_from_session(session: Any, window: int) -> list[dict[str, Any]]:
    """Reflect known measurement tables and SELECT a bounded number of rows."""
    try:
        from sqlalchemy import MetaData, Table, desc, inspect, select

        bind = session.get_bind() if hasattr(session, "get_bind") else getattr(session, "bind", None)
        if bind is None:
            return []
        inspector = inspect(bind)
        aliases = _model_alias_map(session)
        relations = _relation_maps(session)
        out: list[dict[str, Any]] = []
        for table_name in inspector.get_table_names():
            kind = _table_kind(table_name)
            if kind is None:
                continue
            try:
                table = Table(table_name, MetaData(), autoload_with=bind)
                cols = set(table.columns.keys())
                order_col = next((c for c in ("created_at", "started_at", "id") if c in cols), None)
                stmt = select(table)
                if order_col:
                    stmt = stmt.order_by(desc(table.c[order_col]))
                stmt = stmt.limit(max(1, window))
                for row in session.execute(stmt).mappings().all():
                    data = _enrich_row(_as_mapping(row), kind, relations)
                    normalized = _normalize_observation(data, kind)
                    if normalized is not None:
                        raw_model = _first(data, MODEL_ID_KEYS)
                        mapped = aliases.get(str(raw_model)) if raw_model is not None else None
                        if mapped:
                            # Keep both spellings: the router may key on either.
                            normalized["model_variants"].add(mapped)
                        out.append(normalized)
            except Exception:
                # A differently-shaped table must not break history lookups.
                continue
        return out
    except Exception:
        return []


def _matches_model(row: Mapping[str, Any], requested: str, aliases: dict[str, str]) -> bool:
    variants = set(row.get("model_variants") or ()) | {str(row["model"])}
    for key, value in aliases.items():
        if key in variants or value in variants:
            variants.update({key, value})
    return requested in variants


# --------------------------------------------------------------------------- #
# Service
# --------------------------------------------------------------------------- #


class HistoryStore:
    """Look up measured stats for a ``(model_id, task_category)`` pair."""

    def observe(
        self,
        model_id: str | int,
        task_category: str,
        *,
        session: Any = None,
        records: Sequence[Mapping[str, Any]] | None = None,
        model_aliases: Mapping[str, str] | None = None,
        min_samples: int | None = None,
        window: int = DEFAULT_WINDOW,
    ) -> Observation:
        gate = _env_int("ROUTER_MIN_SAMPLES", DEFAULT_MIN_SAMPLES) if min_samples is None else int(min_samples)
        gate = max(1, gate)
        requested = str(model_id).strip()
        category = _canonical_category(task_category) or "general"
        aliases = dict(model_aliases or {})

        if records is not None:
            rows: list[dict[str, Any]] = []
            for raw in records[: max(1, window)]:
                normalized = _normalize_observation(raw, "provided")
                if normalized is None:
                    continue
                raw_model = _model_alias(_first(_as_mapping(raw), MODEL_ID_KEYS))
                mapped = aliases.get(str(raw_model)) if raw_model else None
                if mapped:
                    normalized["model_variants"].add(mapped)
                rows.append(normalized)
        elif session is not None:
            rows = _rows_from_session(session, window)
        else:
            rows = []

        model_rows = [row for row in rows if _matches_model(row, requested, aliases)]
        exact = [row for row in model_rows if row["category"] == category]
        # Only an explicit "general" request may use category-less observations.
        matches = exact if exact or category != "general" else model_rows
        return _aggregate(requested, category, matches, gate)

    def observe_many(
        self,
        model_ids: Iterable[str | int],
        task_category: str,
        **kwargs: Any,
    ) -> dict[str, Observation]:
        return {str(model_id): self.observe(model_id, task_category, **kwargs) for model_id in model_ids}


_default_store = HistoryStore()


def observe(model_id: str | int, task_category: str, **kwargs: Any) -> Observation:
    """Module-level shorthand for :meth:`HistoryStore.observe`."""
    return _default_store.observe(model_id, task_category, **kwargs)


__all__ = [
    "DEFAULT_MIN_SAMPLES",
    "DEFAULT_WINDOW",
    "HistoryStore",
    "ObservedStats",
    "Observation",
    "observe",
]
