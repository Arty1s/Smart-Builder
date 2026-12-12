"""Atomic budget safety guard (Phase 2, P0.4).

Design constraints
------------------
* No Alembic revision is owned by this task, so the three small Core tables
  below are created idempotently on first use (same pattern as
  ``feedback.model_outcomes``).  They are attached to ``Base.metadata`` so the
  normal ``create_all`` / ``drop_all`` test lifecycle still clears them.
* ``budget_ledgers`` holds the spendable balance per scope.  A reservation is
  taken with a *single conditional* ``UPDATE ... WHERE (limit - reserved -
  spent) >= amount``; the rowcount decides success.  On SQLite we additionally
  take ``BEGIN IMMEDIATE`` and a process-wide ``RLock`` so that 10 threads (or
  ``UsageTracker`` instances sharing one store) cannot observe the same free
  balance.  On PostgreSQL/MySQL the conditional UPDATE is sufficient.
* ``budget_reservations`` is the reservation record (the guard's quota
  reservation ledger).  A unique ``reservation_key`` derived from
  ``execution_id`` + scope gives DB-level idempotency; a second ``reserve``
  with the same key returns the first row without touching the balance.
* ``reconcile`` clamps ``actual_usd`` to the reserved amount, returns the
  remainder to the ledger, writes exactly one adjustment row and is a no-op on
  a second call.
* Pricing is never invented.  ``require_estimated_cost`` returns ``None`` when
  either per-1M-token price is missing; under a hard budget the caller must
  exclude that model (never substitute ``0.0``).

Money is rounded to 6 decimals to match the ``Numeric(12, 6)`` columns used by
the billing schema.
"""

from __future__ import annotations

import json
import math
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from sqlalchemy import (
    Column,
    DateTime,
    Float,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    case,
    insert,
    select,
    text,
    update,
)

try:  # package import (normal application path)
    from ..models import Base as _Base
except ImportError:  # pragma: no cover - direct-file import in unit tests
    _Base = None  # type: ignore[assignment]

_metadata = _Base.metadata if _Base is not None else MetaData()

__all__ = [
    "BudgetGuardError",
    "BudgetExceeded",
    "PricingUnavailable",
    "ReservationNotFound",
    "Reservation",
    "budget_ledgers",
    "budget_reservations",
    "budget_adjustments",
    "UNKNOWN_PRICING_HARD_BUDGET",
    "set_budget",
    "reserve",
    "reconcile",
    "require_estimated_cost",
    "require_price",
    "balance",
]

#: Exact rejection reason required by the hard-budget binding rule.
UNKNOWN_PRICING_HARD_BUDGET = "unknown pricing with hard budget"
_BUDGET_ASSUMPTION = "budget check skipped: pricing unknown"

_LOCK = threading.RLock()
_MONEY_DP = 6


# --------------------------------------------------------------------------- #
# Typed errors
# --------------------------------------------------------------------------- #


class BudgetGuardError(Exception):
    """Base class for all errors raised by this module."""


class BudgetExceeded(BudgetGuardError):
    """A reservation would overrun the available balance (HTTP 402)."""

    status_code = 402

    def __init__(
        self,
        message: str,
        *,
        scope: str = "",
        scope_id: Any = None,
        requested: Any = None,
        remaining: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.scope = scope
        self.scope_id = scope_id
        self.requested = requested
        self.remaining = remaining


class PricingUnavailable(BudgetGuardError):
    """A strict caller asked for a price that is not established in the DB."""

    status_code = 422

    def __init__(self, message: str = "model pricing is unknown") -> None:
        super().__init__(message)
        self.message = message


class ReservationNotFound(BudgetGuardError):
    """``reconcile`` was called with an unknown reservation id."""

    status_code = 404

    def __init__(self, reservation_id: Any) -> None:
        super().__init__(f"Unknown reservation: {reservation_id}")
        self.reservation_id = reservation_id


@dataclass
class Reservation:
    """Return value of :func:`reserve`."""

    id: int
    execution_id: int | None
    amount_usd: float
    scope: str
    scope_id: str
    status: str = "reserved"
    reservation_key: str = ""
    org_id: Any = None
    user_id: Any = None
    expires_at: datetime | None = None
    scopes: tuple[tuple[str, str], ...] = ()

    @property
    def amount(self) -> float:
        """Compatibility alias used by the billing layer."""
        return self.amount_usd


# --------------------------------------------------------------------------- #
# Core tables
# --------------------------------------------------------------------------- #


def _now() -> datetime:
    return datetime.now(timezone.utc)


budget_ledgers = Table(
    "budget_ledgers",
    _metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("scope", String(32), nullable=False),
    Column("scope_id", String(64), nullable=False),
    Column("limit_usd", Float, nullable=False, default=0.0),
    Column("reserved_usd", Float, nullable=False, default=0.0),
    Column("spent_usd", Float, nullable=False, default=0.0),
    Column("updated_at", DateTime(timezone=True), nullable=False, default=_now),
    UniqueConstraint("scope", "scope_id", name="uq_budget_ledger_scope"),
    extend_existing=True,
)

budget_reservations = Table(
    "budget_reservations",
    _metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("reservation_key", String(255), nullable=False, unique=True, index=True),
    Column("execution_id", Integer, nullable=True),
    Column("scope", String(32), nullable=False),
    Column("scope_id", String(64), nullable=False),
    Column("scopes", Text, nullable=False, default="[]"),
    Column("amount_usd", Float, nullable=False),
    Column("actual_usd", Float, nullable=True),
    Column("released_usd", Float, nullable=True),
    Column("status", String(32), nullable=False, default="reserved"),
    Column("expires_at", DateTime(timezone=True), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, default=_now),
    Column("updated_at", DateTime(timezone=True), nullable=False, default=_now),
    Index("ix_budget_reservations_exec", "execution_id"),
    extend_existing=True,
)

budget_adjustments = Table(
    "budget_adjustments",
    _metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("reservation_id", Integer, nullable=False, index=True),
    Column("kind", String(32), nullable=False, default="adjustment"),
    Column("amount_usd", Float, nullable=False),
    Column("note", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, default=_now),
    extend_existing=True,
)

_TABLES = (budget_ledgers, budget_reservations, budget_adjustments)


def _bind_of(db: Any) -> Any:
    return db.get_bind() if hasattr(db, "get_bind") else getattr(db, "bind", None)


def _ensure_tables(db: Any) -> None:
    bind = _bind_of(db)
    if bind is None:  # duck-typed store: caller owns its schema
        return
    for table in _TABLES:
        table.create(bind=bind, checkfirst=True)


def _is_sqlite(db: Any) -> bool:
    bind = _bind_of(db)
    return bool(bind is not None and getattr(bind.dialect, "name", "") == "sqlite")


def _begin_immediate(db: Any) -> None:
    """SQLite: take the writer lock before reading the balance.

    Called while ``_LOCK`` is held.  ``rollback`` first clears any implicit
    transaction opened by an earlier SELECT in the same Session; if the engine
    refuses ``BEGIN IMMEDIATE`` (e.g. a non-sqlite dialect) the conditional
    UPDATE below is still atomic.
    """
    if not _is_sqlite(db):
        return
    db.rollback()
    try:
        db.execute(text("BEGIN IMMEDIATE"))
    except Exception:  # pragma: no cover - defensive for exotic drivers
        pass


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _money(value: Any) -> float:
    if value is None or isinstance(value, bool):
        return 0.0
    # Non-finite input is an error, never silently $0.00 (SEC3-008): callers
    # that cannot bound the amount must fail rather than reserve nothing.
    value = _to_float(value)
    if value is None:
        raise ValueError("non-finite or non-numeric money amount")
    return round(value, _MONEY_DP)


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _scope_pairs(org_id: Any, user_id: Any) -> tuple[tuple[str, str], ...]:
    pairs: list[tuple[str, str]] = []
    if org_id is not None:
        pairs.append(("org", str(org_id)))
    if user_id is not None:
        # User ledgers are org-qualified so the same numeric user_id in two
        # tenants never shares a budget ledger (SEC3-006).
        pairs.append(("user", f"{org_id}:{user_id}" if org_id is not None else str(user_id)))
    return tuple(pairs)


def _reservation_key(execution_id: Any, org_id: Any, user_id: Any) -> str:
    """Stable idempotency key: execution identity + reservation scope."""
    return f"exec:{execution_id}|org:{org_id}|user:{user_id}"


def _row_reservation(row: Any) -> Reservation:
    scopes_raw = getattr(row, "scopes", None) or "[]"
    try:
        parsed = json.loads(scopes_raw)
        scopes = tuple((str(pair[0]), str(pair[1])) for pair in parsed)
    except (TypeError, ValueError, IndexError):  # pragma: no cover - corrupt row
        scopes = ()
    exec_id = getattr(row, "execution_id", None)
    return Reservation(
        id=int(getattr(row, "id", 0) or 0),
        execution_id=int(exec_id) if exec_id is not None else None,
        amount_usd=_money(getattr(row, "amount_usd", 0)),
        scope=str(getattr(row, "scope", "") or ""),
        scope_id=str(getattr(row, "scope_id", "") or ""),
        status=str(getattr(row, "status", "reserved") or "reserved"),
        reservation_key=str(getattr(row, "reservation_key", "") or ""),
        expires_at=getattr(row, "expires_at", None),
        scopes=scopes,
    )


def _find_by_key(db: Any, key: str) -> Any:
    return db.execute(
        select(budget_reservations).where(budget_reservations.c.reservation_key == key)
    ).first()


def _ledger_row(db: Any, scope: str, scope_id: str) -> Any:
    return db.execute(
        select(budget_ledgers).where(
            budget_ledgers.c.scope == scope,
            budget_ledgers.c.scope_id == str(scope_id),
        )
    ).first()


def _remaining(row: Any) -> float:
    return _money(
        _money(getattr(row, "limit_usd", 0))
        - _money(getattr(row, "reserved_usd", 0))
        - _money(getattr(row, "spent_usd", 0))
    )


# --------------------------------------------------------------------------- #
# Ledger configuration
# --------------------------------------------------------------------------- #


def set_budget(db: Any, *, scope: str, scope_id: Any, limit_usd: Any) -> dict[str, Any]:
    """Create or update the spendable limit for one scope.

    Existing reservations/spend are preserved when the limit is changed.  This
    is an explicit configuration call: the guard never invents a balance.
    """
    scope_name = str(scope).strip().lower()
    if scope_name not in ("org", "user", "provider", "global"):
        raise ValueError(f"unsupported budget scope: {scope}")
    ident = str(scope_id)
    limit = _money(limit_usd)
    if limit < 0:
        raise ValueError("limit_usd must be >= 0")
    _ensure_tables(db)
    with _LOCK:
        db.rollback()
        row = _ledger_row(db, scope_name, ident)
        if row is None:
            db.execute(
                insert(budget_ledgers).values(
                    scope=scope_name,
                    scope_id=ident,
                    limit_usd=limit,
                    reserved_usd=0.0,
                    spent_usd=0.0,
                    updated_at=_now(),
                )
            )
        else:
            db.execute(
                update(budget_ledgers)
                .where(budget_ledgers.c.id == row.id)
                .values(limit_usd=limit, updated_at=_now())
            )
        db.commit()
    return balance(db, scope=scope_name, scope_id=ident)


def balance(db: Any, *, scope: str, scope_id: Any) -> dict[str, Any]:
    """Honest balance snapshot; missing ledger is reported as 0 available."""
    _ensure_tables(db)
    row = _ledger_row(db, str(scope).strip().lower(), str(scope_id))
    if row is None:
        return {
            "scope": str(scope).strip().lower(),
            "scope_id": str(scope_id),
            "limit_usd": 0.0,
            "reserved_usd": 0.0,
            "spent_usd": 0.0,
            "remaining_usd": 0.0,
        }
    return {
        "scope": str(row.scope),
        "scope_id": str(row.scope_id),
        "limit_usd": _money(row.limit_usd),
        "reserved_usd": _money(row.reserved_usd),
        "spent_usd": _money(row.spent_usd),
        "remaining_usd": _remaining(row),
    }


# --------------------------------------------------------------------------- #
# Reserve / reconcile
# --------------------------------------------------------------------------- #


def reserve(
    db: Any,
    *,
    org_id: Any,
    user_id: Any,
    amount_usd: Any,
    execution_id: Any,
    ttl_s: int = 900,
) -> Reservation:
    """Atomically reserve ``amount_usd`` against every supplied scope.

    Raises :class:`BudgetExceeded` (``status_code == 402``) with ``scope``,
    ``requested`` and ``remaining`` populated when any scope cannot cover the
    amount.  Repeating the call with the same ``execution_id`` and scope is a
    no-op that returns the original reservation.
    """
    amount = _money(amount_usd)
    if amount < 0:
        raise ValueError("amount_usd must be >= 0")
    pairs = _scope_pairs(org_id, user_id)
    if not pairs:
        raise ValueError("org_id or user_id is required")
    key = _reservation_key(execution_id, org_id, user_id)
    _ensure_tables(db)

    with _LOCK:
        existing = _find_by_key(db, key)
        if existing is not None:
            return _row_reservation(existing)

        _begin_immediate(db)
        try:
            # Re-check inside the write transaction (two waiters on the lock).
            existing = _find_by_key(db, key)
            if existing is not None:
                db.commit()
                return _row_reservation(existing)

            for scope, ident in pairs:
                row = _ledger_row(db, scope, ident)
                if row is None:
                    raise BudgetExceeded(
                        f"{scope} {ident} has no budget ledger",
                        scope=scope,
                        scope_id=ident,
                        requested=amount,
                        remaining=0.0,
                    )
                remaining = _remaining(row)
                result = db.execute(
                    update(budget_ledgers)
                    .where(
                        budget_ledgers.c.id == int(row.id),
                        (
                            budget_ledgers.c.limit_usd
                            - budget_ledgers.c.reserved_usd
                            - budget_ledgers.c.spent_usd
                        )
                        >= amount,
                    )
                    .values(
                        reserved_usd=budget_ledgers.c.reserved_usd + amount,
                        updated_at=_now(),
                    )
                )
                if result.rowcount != 1:
                    raise BudgetExceeded(
                        f"{scope} {ident} budget exceeded: requested {amount} > "
                        f"remaining {remaining}",
                        scope=scope,
                        scope_id=ident,
                        requested=amount,
                        remaining=remaining,
                    )

            stamp = _now()
            inserted = db.execute(
                insert(budget_reservations).values(
                    reservation_key=key,
                    execution_id=int(execution_id) if execution_id is not None else None,
                    scope=pairs[0][0],
                    scope_id=pairs[0][1],
                    scopes=json.dumps([list(pair) for pair in pairs]),
                    amount_usd=amount,
                    actual_usd=None,
                    released_usd=None,
                    status="reserved",
                    expires_at=stamp + timedelta(seconds=int(ttl_s)),
                    created_at=stamp,
                    updated_at=stamp,
                )
            )
            reservation_id = inserted.inserted_primary_key[0]
            db.commit()
        except Exception:
            db.rollback()
            raise

        row = db.execute(
            select(budget_reservations).where(budget_reservations.c.id == reservation_id)
        ).first()
    return _row_reservation(row)


def reconcile(db: Any, reservation_id: Any, actual_usd: Any) -> dict[str, Any]:
    """Settle a reservation: clamp actual to reserved and release the remainder.

    The second call is a no-op: no balance change, no second adjustment row.
    """
    _ensure_tables(db)
    with _LOCK:
        db.rollback()
        row = db.execute(
            select(budget_reservations).where(
                budget_reservations.c.id == int(reservation_id)
            )
        ).first()
        if row is None:
            raise ReservationNotFound(reservation_id)

        reserved = _money(row.amount_usd)
        if str(row.status).lower() in ("reconciled", "released", "adjusted"):
            return {
                "reservation_id": int(row.id),
                "status": str(row.status),
                "reserved_usd": reserved,
                "actual_usd": _money(row.actual_usd),
                "released_usd": _money(row.released_usd),
                "adjustment_written": False,
                "note": "no-op: reservation already settled",
            }

        actual = _money(actual_usd)
        actual = min(max(actual, 0.0), reserved)
        released = _money(reserved - actual)

        _begin_immediate(db)
        try:
            scopes_raw = getattr(row, "scopes", None) or "[]"
            try:
                scopes = tuple(
                    (str(pair[0]), str(pair[1])) for pair in json.loads(scopes_raw)
                )
            except (TypeError, ValueError, IndexError):  # pragma: no cover
                scopes = ((str(row.scope), str(row.scope_id)),)

            for scope, ident in scopes:
                ledger = _ledger_row(db, scope, ident)
                if ledger is None:  # pragma: no cover - ledger was deleted
                    continue
                next_reserved = case(
                    (budget_ledgers.c.reserved_usd >= reserved,
                     budget_ledgers.c.reserved_usd - reserved),
                    else_=0.0,
                )
                db.execute(
                    update(budget_ledgers)
                    .where(budget_ledgers.c.id == int(ledger.id))
                    .values(
                        reserved_usd=next_reserved,
                        spent_usd=budget_ledgers.c.spent_usd + actual,
                        updated_at=_now(),
                    )
                )

            db.execute(
                update(budget_reservations)
                .where(budget_reservations.c.id == int(row.id))
                .values(
                    status="reconciled",
                    actual_usd=actual,
                    released_usd=released,
                    updated_at=_now(),
                )
            )
            note = f"reserved={reserved}; actual={actual}; released={released}"
            db.execute(
                insert(budget_adjustments).values(
                    reservation_id=int(row.id),
                    kind="adjustment",
                    amount_usd=actual,
                    note=note,
                    created_at=_now(),
                )
            )
            db.commit()
        except Exception:
            db.rollback()
            raise

    return {
        "reservation_id": int(row.id),
        "status": "reconciled",
        "reserved_usd": reserved,
        "actual_usd": actual,
        "released_usd": released,
        "adjustment_written": True,
        "note": note,
    }


# --------------------------------------------------------------------------- #
# Pricing
# --------------------------------------------------------------------------- #


def _price(profile: Any) -> tuple[float, float] | None:
    inbound = _to_float(getattr(profile, "input_cost", None))
    outbound = _to_float(getattr(profile, "output_cost", None))
    if inbound is None or outbound is None:
        return None
    return inbound, outbound


def require_price(profile: Any) -> tuple[float, float]:
    """Strict variant for callers that cannot proceed without a price."""
    price = _price(profile)
    if price is None:
        raise PricingUnavailable()
    return price


def require_estimated_cost(
    profile: Any,
    *,
    hard_budget: bool,
    tokens_in: int,
    tokens_out: int,
) -> float | None:
    """Expected USD cost from *known* prices only.

    Returns ``None`` when either price is unknown.  Under a hard budget the
    caller MUST exclude the model -- ``None`` is never coerced to ``0.0``.
    Without a hard budget the unknown-price assumption is flagged on
    ``profile.extra['assumptions']`` and ``None`` is returned, preserving the
    pre-Phase-2 behaviour.
    """
    price = _price(profile)
    if price is None:
        if not hard_budget:
            extra = getattr(profile, "extra", None)
            if extra is None:
                return None
            if not isinstance(extra, dict):
                try:
                    extra = dict(extra)
                except (TypeError, ValueError):
                    return None
                profile.extra = extra
            assumptions = extra.setdefault("assumptions", [])
            if isinstance(assumptions, list) and _BUDGET_ASSUMPTION not in assumptions:
                assumptions.append(_BUDGET_ASSUMPTION)
        return None
    inbound, outbound = price
    value = (
        float(tokens_in) / 1_000_000.0 * inbound
        + float(tokens_out) / 1_000_000.0 * outbound
    )
    return max(0.0, value)
