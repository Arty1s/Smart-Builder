"""Real-time system load signals for routing decisions.

Before this module existed, routing only saw static health flags
(enabled / healthy / lifecycle status) -- a model could be "healthy" while
carrying twenty running tasks and a drained quota.  This module derives a
per-model, per-provider load snapshot from live persisted state:

* **in-flight tasks** -- ``execution_tasks`` assigned to the model whose
  status is RUNNING or VALIDATING (authoritative across the API and worker
  processes because it is read from the database, not process memory);
* **queued tasks** -- assigned tasks in CREATED/QUEUED status;
* **recent throughput** -- ``model_outcomes`` rows inside a rolling window
  (requests/minute).  Token throughput is *not* reported: outcomes do not
  store token counts, and inventing them would be fabrication;
* **provider totals** -- the same counts aggregated over every model of the
  provider;
* **explicit provider signals** -- ``rate_limited`` / ``quota_remaining`` /
  ``circuit_state`` are only ever carried through from data the caller
  already supplied; they are ``None`` (unknown) when nobody supplied them.

Everything here is fail-soft: a missing table, a broken session, or load
collection being disabled yields "no evidence", and callers must then behave
exactly as they did before load awareness existed.

Configuration (env, read at call time so tests/deployments can override):

* ``SKEPT_LOAD_ENABLED`` -- ``true`` (default) / ``false``
* ``SKEPT_LOAD_MAX_INFLIGHT_PER_MODEL`` -- default 20 (``<=0`` disables the cap)
* ``SKEPT_LOAD_MAX_INFLIGHT_PER_PROVIDER`` -- default 100 (``<=0`` disables)
* ``SKEPT_LOAD_MAX_RPM_PER_MODEL`` -- default 120 req/min (``<=0`` disables)
* ``SKEPT_LOAD_RECENT_WINDOW_S`` -- default 60 seconds

Scoring is deliberately simple and documented: each dimension contributes a
pressure ``min(1, value / cap)`` (queued tasks count half), the model
pressure is the *maximum* dimension pressure (the bottleneck dimension --
a drained quota is not compensated by an idle queue), and
``load_score = 1 - pressure`` in ``0..1`` (1 = idle).
"""

from __future__ import annotations

import math
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping

__all__ = [
    "load_config",
    "compute_load_score",
    "latency_inflation",
    "snapshot_from_db",
    "global_counts",
    "enrich_profiles",
    "candidate_load_score",
]

_INFLIGHT_STATUSES = ("RUNNING", "VALIDATING")
_QUEUED_STATUSES = ("CREATED", "QUEUED")


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


def load_config() -> dict[str, Any]:
    """Current load configuration (env read at call time)."""
    return {
        "enabled": _env_bool("SKEPT_LOAD_ENABLED", True),
        "max_inflight_per_model": _env_float("SKEPT_LOAD_MAX_INFLIGHT_PER_MODEL", 20.0),
        "max_inflight_per_provider": _env_float("SKEPT_LOAD_MAX_INFLIGHT_PER_PROVIDER", 100.0),
        "max_rpm_per_model": _env_float("SKEPT_LOAD_MAX_RPM_PER_MODEL", 120.0),
        "window_s": max(1.0, _env_float("SKEPT_LOAD_RECENT_WINDOW_S", 60.0)),
    }


def _nonneg(value: Any) -> float:
    if value is None or isinstance(value, bool):
        return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(number) or number < 0:
        return 0.0
    return number


def _pressure(value: float, cap: float) -> float:
    if cap <= 0:
        return 0.0
    return min(1.0, value / cap)


def compute_load_score(snapshot: Mapping[str, Any] | None, config: Mapping[str, Any] | None = None) -> float | None:
    """Map a load snapshot to ``0..1`` (1 = idle); ``None`` means no evidence."""
    if not isinstance(snapshot, Mapping):
        return None
    cfg = config if isinstance(config, Mapping) else load_config()
    if not cfg.get("enabled", True):
        return None
    if snapshot.get("load_score") is not None:
        raw = _nonneg(snapshot.get("load_score"))
        return max(0.0, min(1.0, raw))

    in_flight = _nonneg(snapshot.get("in_flight"))
    queued = _nonneg(snapshot.get("queued"))
    provider_in_flight = _nonneg(snapshot.get("provider_in_flight"))
    recent_rpm = _nonneg(snapshot.get("recent_rpm"))

    pressures = [
        _pressure(in_flight + 0.5 * queued, float(cfg.get("max_inflight_per_model", 20.0) or 0.0)),
        _pressure(provider_in_flight, float(cfg.get("max_inflight_per_provider", 100.0) or 0.0)),
        _pressure(recent_rpm, float(cfg.get("max_rpm_per_model", 120.0) or 0.0)),
    ]
    # Explicit exhaustion signals are a hard bottleneck regardless of counts.
    quota = snapshot.get("quota_remaining")
    if snapshot.get("rate_limited") is True or (quota is not None and _nonneg(quota) <= 0 and isinstance(quota, (int, float))):
        pressures.append(1.0)
    circuit = str(snapshot.get("circuit_state") or "").strip().lower()
    if circuit == "open":
        pressures.append(1.0)
    elif circuit == "half_open":
        pressures.append(max(pressures + [0.7]))

    pressure = max(pressures) if pressures else 0.0
    return round(max(0.0, min(1.0, 1.0 - pressure)), 10)


def latency_inflation(load_score: float | None) -> float:
    """Multiplicative latency inflation from queueing (1x idle .. 3x saturated)."""
    if load_score is None:
        return 1.0
    score = max(0.0, min(1.0, float(load_score)))
    return 1.0 + 2.0 * (1.0 - score)


def _is_saturated(snapshot: Mapping[str, Any], config: Mapping[str, Any]) -> bool:
    cfg = config
    model_cap = float(cfg.get("max_inflight_per_model", 20.0) or 0.0)
    provider_cap = float(cfg.get("max_inflight_per_provider", 100.0) or 0.0)
    rpm_cap = float(cfg.get("max_rpm_per_model", 120.0) or 0.0)
    if model_cap > 0 and _nonneg(snapshot.get("in_flight")) >= model_cap:
        return True
    if provider_cap > 0 and _nonneg(snapshot.get("provider_in_flight")) >= provider_cap:
        return True
    if rpm_cap > 0 and _nonneg(snapshot.get("recent_rpm")) >= rpm_cap:
        return True
    return compute_load_score(snapshot, cfg) == 0.0


def _status_text(value: Any) -> str:
    return str(getattr(value, "value", value) or "").strip().upper()


# --------------------------------------------------------------------------- #
# Worker heartbeats (shared DB state — multi-process correctness)
# --------------------------------------------------------------------------- #
try:  # share Base.metadata so create_all/drop_all lifecycles include the table
    from ..models import Base as _Base

    _hb_metadata = _Base.metadata
except Exception:  # pragma: no cover - direct-file import in unit tests
    from sqlalchemy import MetaData as _MetaData

    _hb_metadata = _MetaData()

from sqlalchemy import Column as _Column
from sqlalchemy import DateTime as _DateTime
from sqlalchemy import Integer as _Integer
from sqlalchemy import String as _String
from sqlalchemy import Table as _Table

worker_heartbeats = _Table(
    "worker_heartbeats",
    _hb_metadata,
    _Column("id", _Integer, primary_key=True, autoincrement=True),
    _Column("worker_id", _String(256), nullable=False),
    _Column("beat_at", _DateTime(timezone=True), nullable=False),
    extend_existing=True,
)


def ensure_heartbeat_table(db: Any) -> None:
    try:
        bind = db.get_bind() if hasattr(db, "get_bind") else getattr(db, "bind", None)
        if bind is not None:
            worker_heartbeats.create(bind=bind, checkfirst=True)
    except Exception:
        pass


_WORKER_ID_RE = None  # compiled lazily to keep import cheap


def _sanitize_worker_id(worker_id: Any) -> str:
    """V4-013: validate worker_id shape; collapse anything exotic to a hash."""
    import hashlib
    import re

    global _WORKER_ID_RE
    if _WORKER_ID_RE is None:
        _WORKER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._\-:]{0,255}$")
    raw = str(worker_id or "")
    if _WORKER_ID_RE.match(raw):
        return raw
    return "worker-" + hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:24]


def record_heartbeat(db: Any, worker_id: str) -> None:
    """Persist one worker heartbeat (fail-soft; never breaks the worker loop).

    V4-006: upsert by worker_id — one row per worker, updated in place, so
    the table cannot grow unboundedly from a long-lived worker.
    """
    wid = _sanitize_worker_id(worker_id)
    try:
        from sqlalchemy import update as _sa_update

        ensure_heartbeat_table(db)
        now = datetime.now(timezone.utc)
        result = db.execute(
            _sa_update(worker_heartbeats)
            .where(worker_heartbeats.c.worker_id == wid)
            .values(beat_at=now)
        )
        if not result.rowcount:
            db.execute(worker_heartbeats.insert().values(worker_id=wid, beat_at=now))
        db.commit()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass


def workers_alive_count(db: Any, window_s: float = 30.0) -> int:
    """Distinct workers that beat within ``window_s`` (0 when unknown)."""
    if db is None:
        return 0
    try:
        from sqlalchemy import func, select

        ensure_heartbeat_table(db)
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=max(1.0, float(window_s)))
        stmt = (
            select(func.count(func.distinct(worker_heartbeats.c.worker_id)))
            .where(worker_heartbeats.c.beat_at >= cutoff)
        )
        result = db.execute(stmt).scalar()
        return int(result or 0)
    except Exception:
        return 0


def snapshot_from_db(db: Any, model_ids: Iterable[Any] | None = None) -> dict[int, dict[str, Any]]:
    """Per-model load snapshot keyed by numeric model id; fail-soft to ``{}``.

    Counts come from persisted rows only.  Models with no live tasks still
    get an entry (all-zero counts, ``load_score`` 1.0) when they are asked
    about explicitly or appear in the registry, because "DB says idle" is
    real evidence -- unlike a missing snapshot, which means "unknown".
    """
    cfg = load_config()
    if not cfg.get("enabled", True) or db is None:
        return {}
    try:
        from sqlalchemy import text

        wanted: set[int] | None = None
        if model_ids is not None:
            wanted = set()
            for raw in model_ids:
                try:
                    wanted.add(int(raw))  # type: ignore[arg-type]
                except (TypeError, ValueError):
                    continue

        # Registry: model -> provider, for models we may need to report.
        provider_of: dict[int, int | None] = {}
        try:
            rows = db.execute(text("SELECT id, provider_id FROM models")).mappings().all()
            for row in rows:
                mid = row.get("id")
                if mid is not None:
                    provider_of[int(mid)] = row.get("provider_id")
        except Exception:
            provider_of = {}

        in_flight: dict[int, float] = {}
        queued: dict[int, float] = {}
        try:
            rows = db.execute(
                text(
                    "SELECT assigned_model_id AS mid, status AS st, COUNT(*) AS n "
                    "FROM execution_tasks WHERE assigned_model_id IS NOT NULL "
                    "GROUP BY assigned_model_id, status"
                )
            ).mappings().all()
            for row in rows:
                mid = row.get("mid")
                if mid is None:
                    continue
                mid = int(mid)
                n = _nonneg(row.get("n"))
                status = _status_text(row.get("st"))
                if status in _INFLIGHT_STATUSES:
                    in_flight[mid] = in_flight.get(mid, 0.0) + n
                elif status in _QUEUED_STATUSES:
                    queued[mid] = queued.get(mid, 0.0) + n
        except Exception:
            pass

        recent_rpm: dict[int, float] = {}
        try:
            from app.services.feedback import _ensure_table, model_outcomes

            _ensure_table(db)
            cutoff = datetime.now(timezone.utc) - timedelta(seconds=float(cfg.get("window_s", 60.0)))
            # FD-4: provider-failure rows are not successful throughput;
            # counting them would let an error storm masquerade as load and
            # distort quality-adjacent decisions.  Count completed work only.
            rows = db.execute(
                text("SELECT model_id AS mid, COUNT(*) AS n FROM model_outcomes WHERE created_at >= :cutoff AND COALESCE(provider_error, FALSE) = FALSE GROUP BY model_id"),
                {"cutoff": cutoff},
            ).mappings().all()
            _ = model_outcomes  # table reference kept for schema parity with feedback
            for row in rows:
                mid = row.get("mid")
                if mid is not None:
                    recent_rpm[int(mid)] = _nonneg(row.get("n"))
        except Exception:
            pass

        provider_totals: dict[int, float] = {}
        for mid, count in in_flight.items():
            pid = provider_of.get(mid)
            if pid is not None:
                provider_totals[int(pid)] = provider_totals.get(int(pid), 0.0) + count

        ids = set(provider_of)
        ids |= set(in_flight) | set(queued) | set(recent_rpm)
        if wanted is not None:
            ids &= wanted

        alive_workers = workers_alive_count(db)
        out: dict[int, dict[str, Any]] = {}
        for mid in sorted(ids):
            snap: dict[str, Any] = {
                "model_id": mid,
                "provider_id": provider_of.get(mid),
                "workers_alive": alive_workers,
                "in_flight": int(in_flight.get(mid, 0.0)),
                "queued": int(queued.get(mid, 0.0)),
                "provider_in_flight": int(provider_totals.get(int(provider_of[mid]), 0.0)) if provider_of.get(mid) is not None else 0,
                "recent_rpm": int(recent_rpm.get(mid, 0.0)),
                "rate_limited": None,
                "quota_remaining": None,
                "circuit_state": None,
            }
            snap["load_score"] = compute_load_score(snap, cfg)
            snap["saturated"] = _is_saturated(snap, cfg)
            out[mid] = snap
        return out
    except Exception:
        return {}


def global_counts(db: Any) -> dict[str, int]:
    """System-wide queue counters for ops surfaces; fail-soft zeros."""
    counts = {
        "pending_executions": 0,
        "running_executions": 0,
        "queued_tasks": 0,
        "in_flight_tasks": 0,
        "workers_alive": 0,
    }
    counts["workers_alive"] = workers_alive_count(db)
    if db is None:
        return counts
    try:
        from sqlalchemy import text

        try:
            rows = db.execute(
                text("SELECT status AS st, COUNT(*) AS n FROM executions GROUP BY status")
            ).mappings().all()
            for row in rows:
                status = _status_text(row.get("st"))
                n = int(_nonneg(row.get("n")))
                if status in ("CREATED", "QUEUED"):
                    counts["pending_executions"] += n
                elif status in _INFLIGHT_STATUSES:
                    counts["running_executions"] += n
        except Exception:
            pass
        try:
            rows = db.execute(
                text("SELECT status AS st, COUNT(*) AS n FROM execution_tasks GROUP BY status")
            ).mappings().all()
            for row in rows:
                status = _status_text(row.get("st"))
                n = int(_nonneg(row.get("n")))
                if status in _QUEUED_STATUSES:
                    counts["queued_tasks"] += n
                elif status in _INFLIGHT_STATUSES:
                    counts["in_flight_tasks"] += n
        except Exception:
            pass
    except Exception:
        pass
    return counts


def enrich_profiles(profiles: Iterable[Any], db: Any) -> list[Any]:
    """Attach ``extra["system_load"]`` snapshots to model profiles (fail-soft)."""
    items = list(profiles)
    if not load_config().get("enabled", True):
        return items
    try:
        ids = [getattr(p, "model_id", None) for p in items]
        snaps = snapshot_from_db(db, ids)
    except Exception:
        return items
    for profile in items:
        mid = getattr(profile, "model_id", None)
        try:
            mid_int = int(mid)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        snap = snaps.get(mid_int)
        if snap is None:
            continue
        extra = getattr(profile, "extra", None)
        if isinstance(extra, dict):
            extra["system_load"] = dict(snap)
    return items


def candidate_load_score(candidate: Mapping[str, Any] | None) -> float | None:
    """Load score carried on a router candidate dict, or ``None`` if unknown."""
    if not isinstance(candidate, Mapping):
        return None
    snap = candidate.get("system_load")
    if isinstance(snap, Mapping):
        score = compute_load_score(snap)
        if score is not None:
            return score
    raw = candidate.get("load_score")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(float(raw)):
        return max(0.0, min(1.0, float(raw)))
    return None
