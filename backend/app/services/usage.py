"""Usage tracking: pre-reservation, reconciliation, quota checks.

No SQLAlchemy model is imported here (that would risk circular imports with
``app.models``). Persistence is duck-typed through a *store* implementing:

    add_record(session, record: dict) -> dict
    add_reservation(session, record: dict) -> dict
    get_reservation(session, reservation_id: str) -> dict | None
    update_reservation(session, reservation_id: str, patch: dict) -> dict
    list_records(session, filters: dict) -> list[dict]
    list_reservations(session, filters: dict) -> list[dict]

``session`` is an opaque object (typically a SQLAlchemy Session) forwarded to
the store untouched. Two stores are provided: an in-process one (default,
useful for tests / in-memory fallback) and a SQLAlchemy one using plain SQL
Core ``Table`` definitions with configurable table/column names.

Record shapes (dicts) — note that *allowance* units and *monetary cost* are
separate fields and must never be conflated:

usage_records::

    {
      "id", "session_id", "org_id", "user_id", "provider", "model_id",
      "kind", "input_tokens", "output_tokens", "cached_tokens",
      "total_tokens", "allowance_tokens", "cost_usd", "cost_source",
      "task_id", "reservation_id", "metadata", "created_at"
    }

quota_reservations::

    {
      "id", "session_id", "org_id", "user_id", "amount_usd",
      "allowance_tokens", "status", "actual_tokens", "actual_cost_usd",
      "metadata", "created_at", "updated_at"
    }
"""

from __future__ import annotations

# MIGRATION NOTE: a true DB-level idempotency guarantee requires a unique
# constraint on quota_reservations.idempotency_key (and usage_records.idempotency_key).
# The current schema (backend/app/models.py, owned by Beam-DB) does not yet expose
# those columns; until the migration lands, idempotency is enforced in code via
# UsageTracker/InMemoryUsageStore. Add the column + unique index in a future
# Alembic revision. Concurrency: InMemory uses a process lock; the DB-backed path
# relies on a single transaction (sqlite: BEGIN IMMEDIATE fallback documented).

import json
import threading
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Mapping, Optional

# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class QuotaExceeded(Exception):
    """Raised when an org / user / provider limit would be exceeded."""

    def __init__(
        self,
        message: str,
        *,
        scope: str = "",
        scope_id: Any = None,
        limit: Any = None,
        used: Any = None,
        requested: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.scope = scope
        self.scope_id = scope_id
        self.limit = limit
        self.used = used
        self.requested = requested
        self.status_code = 429  # API layer can map this directly.


class UsageError(Exception):
    """Generic usage bookkeeping error (unknown reservation, bad input, ...)."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dec(value: Any) -> Decimal:
    if value is None:
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")


def _as_dict(value: Any) -> dict:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "model_dump"):
        return dict(value.model_dump())
    if hasattr(value, "__dict__"):
        return {
            k: v
            for k, v in vars(value).items()
            if not k.startswith("_") and not callable(v)
        }
    return {}


def _json(value: Any) -> str:
    def default(obj: Any) -> str:
        return str(obj)

    return json.dumps(value, default=default, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Stores
# ---------------------------------------------------------------------------


class InMemoryUsageStore:
    """Thread-safe, process-local store. Useful for tests and Redis-less MVP."""

    def __init__(self) -> None:
        self._records: dict[str, dict] = {}
        self._reservations: dict[str, dict] = {}
        self._lock = threading.RLock()

    def add_record(self, session: Any, record: dict) -> dict:
        record = dict(record)
        record.setdefault("id", str(uuid.uuid4()))
        record.setdefault("created_at", _now())
        with self._lock:
            key = record.get("idempotency_key") or (record.get("metadata") or {}).get("idempotency_key")
            if key is not None:
                for existing in self._records.values():
                    if existing.get("idempotency_key") == key or (existing.get("metadata") or {}).get("idempotency_key") == key:
                        return dict(existing)
            self._records[record["id"]] = record
            return dict(record)

    def add_reservation(self, session: Any, record: dict) -> dict:
        record = dict(record)
        record.setdefault("id", str(uuid.uuid4()))
        record.setdefault("created_at", _now())
        record.setdefault("updated_at", record["created_at"])
        with self._lock:
            key = record.get("idempotency_key") or (record.get("metadata") or {}).get("idempotency_key")
            if key is not None:
                for existing in self._reservations.values():
                    if existing.get("idempotency_key") == key or (existing.get("metadata") or {}).get("idempotency_key") == key:
                        return dict(existing)
            self._reservations[record["id"]] = record
            return dict(record)

    def get_reservation(self, session: Any, reservation_id: str) -> Optional[dict]:
        with self._lock:
            found = self._reservations.get(str(reservation_id))
            return dict(found) if found else None

    def update_reservation(
        self, session: Any, reservation_id: str, patch: dict
    ) -> dict:
        with self._lock:
            current = self._reservations.get(str(reservation_id))
            if current is None:
                raise UsageError(f"Unknown reservation: {reservation_id}")
            current.update(patch or {})
            current["updated_at"] = _now()
            return dict(current)

    def list_records(self, session: Any, filters: Optional[dict] = None) -> list[dict]:
        filters = filters or {}
        with self._lock:
            rows = list(self._records.values())
        return [
            dict(row)
            for row in rows
            if all(
                row.get(key) == value
                for key, value in filters.items()
                if value is not None
            )
        ]

    def list_reservations(
        self, session: Any, filters: Optional[dict] = None
    ) -> list[dict]:
        filters = filters or {}
        with self._lock:
            rows = list(self._reservations.values())
        return [
            dict(row)
            for row in rows
            if all(
                row.get(key) == value
                for key, value in filters.items()
                if value is not None
            )
        ]


class SQLAlchemyUsageStore:
    """Optional DB-backed store built with SQLAlchemy Core (no model imports).

    Table/column names are configurable so the store can be adapted to the
    concrete schema owned by the DB subagent. Expected columns are exactly the
    record-shape keys documented at the top of this module.
    """

    def __init__(
        self,
        records_table: str = "usage_records",
        reservations_table: str = "quota_reservations",
        *,
        json_columns: Optional[set[str]] = None,
    ) -> None:
        from sqlalchemy import Column, MetaData, String, Table, Text

        self._metadata = MetaData()
        self._json_columns = json_columns or {"metadata"}
        metadata_cols = [
            Column("id", String, primary_key=True),
            Column("session_id", String),
            Column("org_id", String),
            Column("user_id", String),
            Column("provider", String),
            Column("model_id", String),
            Column("kind", String),
            Column("input_tokens", String),
            Column("output_tokens", String),
            Column("cached_tokens", String),
            Column("total_tokens", String),
            Column("allowance_tokens", String),
            Column("cost_usd", String),
            Column("cost_source", String),
            Column("task_id", String),
            Column("reservation_id", String),
            Column("metadata", Text),
            Column("created_at", String),
        ]
        reservation_cols = [
            Column("id", String, primary_key=True),
            Column("session_id", String),
            Column("org_id", String),
            Column("user_id", String),
            Column("amount_usd", String),
            Column("allowance_tokens", String),
            Column("status", String),
            Column("actual_tokens", String),
            Column("actual_cost_usd", String),
            Column("metadata", Text),
            Column("created_at", String),
            Column("updated_at", String),
        ]
        self._records = Table(records_table, self._metadata, *metadata_cols)
        self._reservations = Table(
            reservations_table, self._metadata, *reservation_cols
        )

    @staticmethod
    def _encode(row: dict) -> dict:
        out = dict(row)
        for key, value in list(out.items()):
            if key in {"metadata", "payload"} or isinstance(value, (dict, list)):
                out[key] = _json(value)
            elif value is not None and not isinstance(value, (str, int, float)):
                out[key] = str(value)
        return out

    @staticmethod
    def _decode(row: Any) -> dict:
        if row is None:
            return {}
        out = dict(row._mapping) if hasattr(row, "_mapping") else dict(row)
        for key in list(out):
            if key in {"metadata", "payload"} and isinstance(out[key], str):
                try:
                    out[key] = json.loads(out[key])
                except (ValueError, TypeError):
                    pass
            elif key in {
                "input_tokens",
                "output_tokens",
                "cached_tokens",
                "total_tokens",
                "allowance_tokens",
                "cost_usd",
                "amount_usd",
                "actual_tokens",
                "actual_cost_usd",
            } and out[key] is not None:
                try:
                    out[key] = float(out[key])
                except (ValueError, TypeError):
                    pass
        return out

    def add_record(self, session: Any, record: dict) -> dict:
        record = dict(record)
        record.setdefault("id", str(uuid.uuid4()))
        record.setdefault("created_at", _now())
        session.execute(self._records.insert().values(**self._encode(record)))
        if hasattr(session, "commit"):
            session.commit()
        return record

    def add_reservation(self, session: Any, record: dict) -> dict:
        record = dict(record)
        record.setdefault("id", str(uuid.uuid4()))
        record.setdefault("created_at", _now())
        record.setdefault("updated_at", record["created_at"])
        session.execute(self._reservations.insert().values(**self._encode(record)))
        if hasattr(session, "commit"):
            session.commit()
        return record

    def get_reservation(self, session: Any, reservation_id: str) -> Optional[dict]:
        from sqlalchemy import select

        row = session.execute(
            select(self._reservations).where(
                self._reservations.c.id == str(reservation_id)
            )
        ).first()
        return self._decode(row) if row else None

    def update_reservation(
        self, session: Any, reservation_id: str, patch: dict
    ) -> dict:
        from sqlalchemy import update

        values = self._encode(dict(patch or {}))
        values["updated_at"] = _now()
        session.execute(
            update(self._reservations)
            .where(self._reservations.c.id == str(reservation_id))
            .values(**values)
        )
        if hasattr(session, "commit"):
            session.commit()
        updated = self.get_reservation(session, reservation_id)
        if not updated:
            raise UsageError(f"Unknown reservation: {reservation_id}")
        return updated

    def list_records(self, session: Any, filters: Optional[dict] = None) -> list[dict]:
        from sqlalchemy import select

        stmt = select(self._records)
        for key, value in (filters or {}).items():
            if value is not None and key in self._records.c:
                stmt = stmt.where(self._records.c[key] == value)
        return [self._decode(row) for row in session.execute(stmt).all()]

    def list_reservations(
        self, session: Any, filters: Optional[dict] = None
    ) -> list[dict]:
        from sqlalchemy import select

        stmt = select(self._reservations)
        for key, value in (filters or {}).items():
            if value is not None and key in self._reservations.c:
                stmt = stmt.where(self._reservations.c[key] == value)
        return [self._decode(row) for row in session.execute(stmt).all()]


# ---------------------------------------------------------------------------
# UsageTracker
# ---------------------------------------------------------------------------


class UsageTracker:
    """Reserve budget, record actual usage, and enforce quota limits.

    ``limits`` is a config mapping (no hard-coded prices)::

        {
          "org":     {"max_cost_usd": 100, "max_tokens": 5_000_000},
          "user":    {"max_cost_usd": 20,  "max_tokens": 1_000_000},
          "provider": {
             "*":     {"max_cost_usd": 500},
             "openai":{"max_cost_usd": 200},
          },
        }

    Flat aliases (``org_max_cost_usd``, ``user_max_tokens``, ...) also work.
    """

    def __init__(
        self,
        store: Optional[Any] = None,
        *,
        limits: Optional[Mapping[str, Any]] = None,
        price_table: Optional[Mapping[str, Any]] = None,
        session_id: Optional[str] = None,
        alert_callbacks: Optional[Any] = None,
        spending_alert_callbacks: Optional[Any] = None,
        alerters: Optional[Any] = None,
        on_spending_alert: Optional[Any] = None,
        spending_alerts: Optional[Any] = None,
        idempotency_enabled: bool = True,
    ) -> None:
        self.store = store or InMemoryUsageStore()
        self.limits: dict[str, Any] = dict(limits or {})
        self.price_table: dict[str, Any] = dict(price_table or {})
        self.default_session_id = session_id
        self.idempotency_enabled = bool(idempotency_enabled)
        # Shared lock for atomic check-and-reserve. Attached to the store so
        # that independent UsageTracker instances sharing one store also share
        # the lock (process-level; cross-process relies on the DB transaction).
        if not hasattr(self.store, "_lock"):
            self.store._lock = threading.RLock()
        self._lock = self.store._lock
        # Spending-alert callback list (default: log-only alerter).
        collected: list[Any] = []
        for source in (alert_callbacks, spending_alert_callbacks, alerters, spending_alerts):
            if source is None:
                continue
            if isinstance(source, (list, tuple, set)):
                collected.extend(list(source))
            else:
                collected.append(source)
        if on_spending_alert is not None:
            collected.append(on_spending_alert)
        self.alert_callbacks: list[Any] = collected
        # Compatibility aliases.
        self.spending_alerts = self.alert_callbacks
        self.alerters = self.alert_callbacks
        self._alerted: set[tuple[Any, ...]] = set()

    # -- configuration -------------------------------------------------------

    def set_limits(self, limits: Mapping[str, Any]) -> None:
        self.limits = dict(limits or {})

    def set_price_table(self, price_table: Mapping[str, Any]) -> None:
        """Set model pricing config, e.g. ``{"gpt-x": {"input_per_1k": ...}}``."""
        self.price_table = dict(price_table or {})

    # -- alert hooks ---------------------------------------------------------
    def add_alert_callback(self, callback: Any) -> None:
        if callback is not None and callback not in self.alert_callbacks:
            self.alert_callbacks.append(callback)

    def register_alert_callback(self, callback: Any) -> None:
        self.add_alert_callback(callback)

    def add_spending_alert(self, callback: Any) -> None:
        self.add_alert_callback(callback)

    def set_alert_callbacks(self, callbacks: Any) -> None:
        if callbacks is None:
            self.alert_callbacks = []
        elif isinstance(callbacks, (list, tuple, set)):
            self.alert_callbacks = list(callbacks)
        else:
            self.alert_callbacks = [callbacks]

    # -- reservations --------------------------------------------------------

    def reserve(
        self,
        session: Any = None,
        org_id: Any = None,
        user_id: Any = None,
        amount_usd: Any = 0,
        *,
        session_id: Optional[str] = None,
        provider: Optional[str] = None,
        model_id: Optional[str] = None,
        allowance_tokens: Optional[int] = None,
        check_limits: bool = True,
        metadata: Optional[dict] = None,
        idempotency_key: Optional[str] = None,
    ) -> dict:
        amount = _dec(amount_usd)
        if amount < 0:
            raise UsageError("Reservation amount_usd must be >= 0")
        if idempotency_key is None and isinstance(metadata, Mapping):
            idempotency_key = metadata.get("idempotency_key")
        if self.idempotency_enabled and idempotency_key is not None:
            try:
                for existing in self.store.list_reservations(session, {}):
                    if (
                        existing.get("idempotency_key") == idempotency_key
                        or (existing.get("metadata") or {}).get("idempotency_key")
                        == idempotency_key
                    ):
                        return dict(existing)
            except Exception:
                pass

        with self._lock:
            if check_limits:
                self.check_limits(
                    org_id=org_id,
                    user_id=user_id,
                    provider=provider,
                    requested_cost_usd=amount,
                    session=session,
                )
            reservation = {
                "id": str(uuid.uuid4()),
                "session_id": session_id or self.default_session_id,
                "org_id": org_id,
                "user_id": user_id,
                "amount_usd": float(amount),
                "allowance_tokens": int(allowance_tokens or 0),
                "status": "RESERVED",
                "actual_tokens": 0,
                "actual_cost_usd": 0.0,
                "provider": provider,
                "model_id": model_id,
                "metadata": dict(metadata or {}),
                "idempotency_key": idempotency_key,
            }
            if idempotency_key is not None:
                reservation["metadata"].setdefault("idempotency_key", idempotency_key)
            return self.store.add_reservation(session, reservation)

    def reconcile(
        self,
        reservation_id: str,
        actual_tokens: Optional[int] = None,
        actual_cost_usd: Optional[Any] = None,
        *,
        session: Any = None,
        cost_usd: Optional[Any] = None,
        write_adjustment: bool = False,
        metadata: Optional[dict] = None,
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Reconcile a reservation with actual tokens/cost.

        Idempotent: reconciling an already-reconciled (or released) reservation
        returns the existing record and never writes a second adjustment/charge.
        """
        current = self.store.get_reservation(session, reservation_id)
        if current is None:
            raise UsageError(f"Unknown reservation: {reservation_id}")
        if _value_str(current.get("status")).upper() in ("RECONCILED", "RELEASED"):
            # Already settled: do not double-charge / double-write.
            return dict(current)
        actual = _dec(
            actual_cost_usd if actual_cost_usd is not None else cost_usd
        )
        tokens = int(actual_tokens or 0)
        patch: dict[str, Any] = {
            "status": "RECONCILED",
            "actual_tokens": tokens,
            "actual_cost_usd": float(actual),
        }
        if metadata:
            patch["metadata"] = {**(current.get("metadata") or {}), **metadata}
        if idempotency_key is not None:
            patch.setdefault("idempotency_key", idempotency_key)
        updated = self.store.update_reservation(session, reservation_id, patch)
        if write_adjustment:
            # Idempotency guard at the usage-record level as well.
            try:
                existing_records = self.store.list_records(
                    session, {"reservation_id": reservation_id}
                )
            except Exception:
                existing_records = []
            if not any(r.get("kind") == "adjustment" for r in existing_records):
                self.record_usage(
                    session,
                    org_id=updated.get("org_id"),
                    user_id=updated.get("user_id"),
                    provider=updated.get("provider"),
                    model_id=updated.get("model_id"),
                    session_id=updated.get("session_id"),
                    total_tokens=tokens,
                    allowance_tokens=tokens,
                    cost_usd=float(actual),
                    kind="adjustment",
                    reservation_id=reservation_id,
                    metadata={"reconciliation": True},
                )
        return updated

    # -- recording -----------------------------------------------------------

    def record_usage(
        self,
        session: Any = None,
        *,
        org_id: Any = None,
        user_id: Any = None,
        provider: Optional[str] = None,
        model_id: Optional[str] = None,
        session_id: Optional[str] = None,
        task_id: Optional[str] = None,
        reservation_id: Optional[str] = None,
        kind: str = "chat",
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        cached_tokens: int = 0,
        total_tokens: Optional[int] = None,
        allowance_tokens: Optional[int] = None,
        cost_usd: Any = 0,
        cost_source: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Write one ``usage_records`` row.

        Allowance units (``allowance_tokens``) and monetary ``cost_usd`` are
        deliberately separate: a plan may include free allowance tokens while
        still accruing real money for overages.
        """
        if input_tokens is not None:
            input_tokens = int(input_tokens)
        if output_tokens is not None:
            output_tokens = int(output_tokens)
        cached_tokens = int(cached_tokens or 0)
        if total_tokens is None:
            if input_tokens is None and output_tokens is None:
                total = None
            else:
                total = int((input_tokens or 0) + (output_tokens or 0) + cached_tokens)
        else:
            total = int(total_tokens)
        record = {
            "session_id": session_id or self.default_session_id,
            "org_id": org_id,
            "user_id": user_id,
            "provider": provider,
            "model_id": model_id,
            "kind": kind,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cached_tokens": cached_tokens,
            "total_tokens": total,
            "allowance_tokens": int(allowance_tokens if allowance_tokens is not None else (total or 0)),
            "cost_usd": float(_dec(cost_usd)),
            "cost_source": cost_source or self._cost_source(model_id),
            "task_id": task_id,
            "reservation_id": reservation_id,
            "metadata": metadata or {},
        }
        return self.store.add_record(session, record)

    def _cost_source(self, model_id: Optional[str]) -> Optional[str]:
        if model_id and model_id in self.price_table:
            return "model_pricing"
        return None

    def estimate_cost(
        self, model_id: Optional[str], input_tokens: int = 0, output_tokens: int = 0
    ) -> float:
        """Estimate cost from injected pricing config; no hardcoded prices."""
        entry = self.price_table.get(model_id or "") if self.price_table else None
        if not entry:
            return 0.0
        entry = _as_dict(entry)
        in_rate = _dec(entry.get("input_per_1k", entry.get("input", 0)))
        out_rate = _dec(entry.get("output_per_1k", entry.get("output", 0)))
        return float(
            (in_rate * _dec(input_tokens) / Decimal(1000))
            + (out_rate * _dec(output_tokens) / Decimal(1000))
        )

    # -- quota checks --------------------------------------------------------

    def check_limits(
        self,
        scope: Any = None,
        *,
        org_id: Any = None,
        user_id: Any = None,
        provider: Optional[str] = None,
        model_id: Optional[str] = None,
        requested_cost_usd: Any = 0,
        requested_tokens: int = 0,
        session: Any = None,
    ) -> None:
        with self._lock:
            self._check_limits_unlocked(
                scope=scope,
                org_id=org_id,
                user_id=user_id,
                provider=provider,
                model_id=model_id,
                requested_cost_usd=requested_cost_usd,
                requested_tokens=requested_tokens,
                session=session,
            )

    def _check_limits_unlocked(
        self,
        scope: Any = None,
        *,
        org_id: Any = None,
        user_id: Any = None,
        provider: Optional[str] = None,
        model_id: Optional[str] = None,
        requested_cost_usd: Any = 0,
        requested_tokens: int = 0,
        session: Any = None,
    ) -> None:
        if isinstance(scope, Mapping):
            org_id = scope.get("org_id", org_id)
            user_id = scope.get("user_id", user_id)
            provider = scope.get("provider", provider)
            model_id = scope.get("model_id", model_id)
            scope = None
        scope_name = _value_str(scope)
        requested_cost = _dec(requested_cost_usd)
        requested_tok = int(requested_tokens or 0)

        scopes: list[tuple[str, dict, str, Any]] = []
        if scope_name in ("", "org") and org_id is not None:
            scopes.append(("org", self._limits_for("org", org_id), "org_id", org_id))
        if scope_name in ("", "user") and user_id is not None:
            scopes.append(("user", self._limits_for("user", user_id), "user_id", user_id))
        if scope_name in ("", "provider") and (provider or model_id):
            pkey = provider or model_id
            scopes.append(
                ("provider", self._limits_for("provider", pkey), "provider", pkey)
            )

        for name, limits, key, ident in scopes:
            if not limits:
                continue
            filters = {key: ident}
            records = self.store.list_records(session, filters)
            reservations = self.store.list_reservations(session, filters)
            used_cost = sum((_dec(r.get("cost_usd")) for r in records), Decimal("0"))
            for r in reservations:
                if r.get("status") == "RELEASED":
                    continue
                amount = (
                    _dec(r.get("actual_cost_usd"))
                    if r.get("status") == "RECONCILED"
                    else _dec(r.get("amount_usd"))
                )
                used_cost += amount
            used_tokens = sum(
                (int(r.get("total_tokens") or r.get("allowance_tokens") or 0) for r in records),
                0,
            )
            for r in reservations:
                if r.get("status") == "RELEASED":
                    continue
                if r.get("status") == "RECONCILED":
                    used_tokens += int(r.get("actual_tokens") or 0)
                else:
                    used_tokens += int(r.get("allowance_tokens") or 0)

            # Spending alerts (default log-only alerter) at 80/100% of cap.
            cap = self._cap_for_limits(limits)
            projected_cost = used_cost + requested_cost
            if cap is not None and cap > 0:
                self._fire_spending_alert(name, ident, used_cost, projected_cost, cap)

            # Hard cap (billing) audit point before raising.
            try:
                from app.services import billing as _billing
                _billing.enforce_hard_cap(
                    org_id=org_id if name == "org" else None,
                    user_id=user_id if name == "user" else None,
                    scope=name,
                    scope_id=ident,
                    used_cost_usd=float(used_cost),
                    requested_cost_usd=float(requested_cost),
                    limits=limits,
                )
            except Exception as exc:
                # Re-raise billing hard-cap as QuotaExceeded for API compatibility.
                from app.services import billing as _billing2
                if isinstance(exc, getattr(_billing2, "HardCapExceeded", Exception)):
                    raise QuotaExceeded(
                        str(exc),
                        scope=name,
                        scope_id=ident,
                        limit=getattr(exc, "limit", None),
                        used=float(used_cost),
                        requested=float(requested_cost),
                    ) from exc
                # Unknown billing errors must not break quota checks.
                pass

            max_cost = limits.get("max_cost_usd")
            if max_cost is not None and used_cost + requested_cost > _dec(max_cost):
                raise QuotaExceeded(
                    f"{name} {ident} cost quota exceeded: "
                    f"{used_cost + requested_cost} > {max_cost} USD",
                    scope=name,
                    scope_id=ident,
                    limit=float(_dec(max_cost)),
                    used=float(used_cost),
                    requested=float(requested_cost),
                )
            max_tokens = limits.get("max_tokens")
            if max_tokens is not None and used_tokens + requested_tok > int(max_tokens):
                raise QuotaExceeded(
                    f"{name} {ident} token quota exceeded: "
                    f"{used_tokens + requested_tok} > {max_tokens}",
                    scope=name,
                    scope_id=ident,
                    limit=int(max_tokens),
                    used=used_tokens,
                    requested=requested_tok,
                )

    def _cap_for_limits(self, limits: Any) -> Optional[Any]:
        if not isinstance(limits, Mapping):
            return None
        for key in ("monthly_cap_usd", "monthly_cap", "hard_cap_usd", "max_cost_usd", "cap_usd", "monthly_cap_eur"):
            if key in limits and limits.get(key) is not None:
                return limits.get(key)
        return None

    def _fire_spending_alert(
        self, scope: str, scope_id: Any, used_cost: Any, projected_cost: Any, cap: Any
    ) -> None:
        cap_d = _dec(cap)
        if cap_d <= 0:
            return
        projected = _dec(projected_cost)
        percent = float(projected / cap_d * 100)
        thresholds = []
        if projected >= cap_d * Decimal("0.8"):
            thresholds.append(80)
        if projected >= cap_d:
            thresholds.append(100)
        # De-dup repeated identical alerts in one process.
        for threshold in thresholds:
            key = (scope, str(scope_id), threshold)
            if key in self._alerted:
                continue
            self._alerted.add(key)
            alert = {
                "scope": scope,
                "scope_id": scope_id,
                "used": float(_dec(used_cost)),
                "projected": float(projected),
                "limit": float(cap_d),
                "percent": percent,
                "threshold": threshold,
            }
            import logging
            logging.getLogger("app.services.usage").warning(
                "Spending alert: %s %s at %.1f%% of cap (%s/%s)",
                scope, scope_id, percent, projected, cap_d,
            )
            for cb in list(self.alert_callbacks):
                self._invoke_alert_callback(cb, alert)

    def _invoke_alert_callback(self, cb: Any, alert: dict) -> None:
        # Try several calling conventions for compatibility.
        for attempt in (
            lambda: cb(alert),
            lambda: cb(**alert),
            lambda: cb(
                alert.get("scope"),
                alert.get("scope_id"),
                alert.get("percent"),
                alert.get("threshold"),
                alert.get("projected"),
                alert.get("limit"),
            ),
        ):
            try:
                attempt()
                return
            except TypeError:
                continue
            except Exception:
                return
    def _limits_for(self, scope: str, ident: Any) -> dict:
        raw = self.limits.get(scope, {})
        if not isinstance(raw, Mapping):
            # Flat aliases: {"org_max_cost_usd": 100}.
            return {
                key[len(scope) + 1 :]: value
                for key, value in self.limits.items()
                if key.startswith(f"{scope}_")
            }
        if scope == "provider":
            specific = raw.get(str(ident), raw.get(_value_str(ident), {}))
            fallback = raw.get("*", {})
            merged = dict(_as_dict(fallback))
            merged.update(_as_dict(specific))
            return merged
        return dict(raw)

    # -- reporting -----------------------------------------------------------

    def summary(
        self,
        session: Any = None,
        *,
        org_id: Any = None,
        user_id: Any = None,
        provider: Optional[str] = None,
    ) -> dict:
        filters = {
            "org_id": org_id,
            "user_id": user_id,
            "provider": provider,
        }
        records = self.store.list_records(session, filters)
        return {
            "records": len(records),
            "input_tokens": sum(int(r.get("input_tokens") or 0) for r in records),
            "output_tokens": sum(int(r.get("output_tokens") or 0) for r in records),
            "cached_tokens": sum(int(r.get("cached_tokens") or 0) for r in records),
            "total_tokens": sum(int(r.get("total_tokens") or 0) for r in records),
            "allowance_tokens": sum(
                int(r.get("allowance_tokens") or 0) for r in records
            ),
            "cost_usd": float(
                sum((_dec(r.get("cost_usd")) for r in records), Decimal("0"))
            ),
        }


def _value_str(value: Any) -> str:
    raw = getattr(value, "value", value)
    return str(raw or "").strip().lower()


# ---------------------------------------------------------------------------
# Atomic budget-guard hooks (thin delegation; existing behaviour untouched)
# ---------------------------------------------------------------------------


def reserve(db: Any, *, org_id: Any, user_id: Any, amount_usd: Any, execution_id: Any, ttl_s: int = 900) -> Any:
    """Reserve via the atomic guard. See ``budget_guard.reserve``."""
    try:
        from .budget_guard import reserve as _reserve
    except ImportError:  # pragma: no cover - direct-file import
        from budget_guard import reserve as _reserve  # type: ignore
    return _reserve(
        db,
        org_id=org_id,
        user_id=user_id,
        amount_usd=amount_usd,
        execution_id=execution_id,
        ttl_s=ttl_s,
    )


def reconcile(db: Any, reservation_id: Any, actual_usd: Any) -> dict:
    """Reconcile via the atomic guard. See ``budget_guard.reconcile``."""
    try:
        from .budget_guard import reconcile as _reconcile
    except ImportError:  # pragma: no cover - direct-file import
        from budget_guard import reconcile as _reconcile  # type: ignore
    return _reconcile(db, reservation_id, actual_usd)


__all__ = [
    "QuotaExceeded",
    "UsageError",
    "UsageTracker",
    "InMemoryUsageStore",
    "SQLAlchemyUsageStore",
    "reserve",
    "reconcile",
]
