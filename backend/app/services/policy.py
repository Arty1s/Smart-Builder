"""Strategy resolution for intelligent routing (read-only org policy lookup).

Precedence (highest first):

1. explicit user preference (request / caller);
2. an active ``routing_policies`` row for the organization;
3. the request default (``AUTOMATIC`` unless the caller says otherwise).

The table is *read* via SQLAlchemy reflection, never migrated or written.  A
missing table, a malformed row, or an unknown value simply falls through to the
next level; the chosen ``source`` is always reported so a decision is auditable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping

try:  # package import (normal application path)
    from .analyzer import OptimizationProfile
except ImportError:  # direct-file import in unit tests
    from analyzer import OptimizationProfile  # type: ignore


class RoutingStrategy(str, Enum):
    """Ranking strategy selected before stage-2 scoring."""

    AUTOMATIC = "AUTOMATIC"
    BALANCED = "BALANCED"
    MAX_QUALITY = "MAX_QUALITY"
    MAX_EFFICIENCY = "MAX_EFFICIENCY"
    FASTEST = "FASTEST"
    MANUAL = "MANUAL"


STRATEGY_ALIASES: dict[str, RoutingStrategy] = {
    "automatic": RoutingStrategy.AUTOMATIC,
    "auto": RoutingStrategy.AUTOMATIC,
    "balanced": RoutingStrategy.BALANCED,
    "quality": RoutingStrategy.MAX_QUALITY,
    "max_quality": RoutingStrategy.MAX_QUALITY,
    "highest_quality": RoutingStrategy.MAX_QUALITY,
    "efficiency": RoutingStrategy.MAX_EFFICIENCY,
    "max_efficiency": RoutingStrategy.MAX_EFFICIENCY,
    "economy": RoutingStrategy.MAX_EFFICIENCY,
    "cheapest": RoutingStrategy.MAX_EFFICIENCY,
    "speed": RoutingStrategy.FASTEST,
    "fastest": RoutingStrategy.FASTEST,
    "fast": RoutingStrategy.FASTEST,
    "manual": RoutingStrategy.MANUAL,
}

PROFILE_TO_STRATEGY: dict[str, RoutingStrategy] = {
    "BALANCED": RoutingStrategy.AUTOMATIC,
    "QUALITY": RoutingStrategy.MAX_QUALITY,
    "ECONOMY": RoutingStrategy.MAX_EFFICIENCY,
    "SPEED": RoutingStrategy.FASTEST,
}


def _text(value: Any) -> str:
    raw = getattr(value, "value", value)
    return re.sub(r"[^a-z0-9]+", "_", str(raw).strip().lower()).strip("_")


def coerce_strategy(value: Any, default: RoutingStrategy | None = None) -> RoutingStrategy | None:
    """Accept enums, legacy profile names and natural aliases."""
    if value is None:
        return default
    if isinstance(value, RoutingStrategy):
        return value
    token = _text(value)
    if not token:
        return default
    if token in STRATEGY_ALIASES:
        return STRATEGY_ALIASES[token]
    try:
        return RoutingStrategy(token.upper())
    except ValueError:
        pass
    if isinstance(value, OptimizationProfile):
        return PROFILE_TO_STRATEGY.get(value.value, default)
    upper = token.upper()
    if upper in PROFILE_TO_STRATEGY:
        return PROFILE_TO_STRATEGY[upper]
    return default


@dataclass(frozen=True)
class StrategyResolution:
    strategy: RoutingStrategy
    source: str  # "user" | "organization" | "default"
    reason: str
    policy_id: Any = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy.value,
            "source": self.source,
            "reason": self.reason,
            "policy_id": self.policy_id,
        }


def _as_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "_mapping"):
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


def _first(data: Mapping[str, Any], keys: tuple[str, ...], default: Any = None) -> Any:
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    return default


def strategy_from_row(row: Any) -> RoutingStrategy | None:
    """Read a strategy from a routing-policy row (dict / ORM / Row)."""
    data = _as_mapping(row)
    raw = _first(data, ("strategy", "routing_strategy", "selection_strategy", "name", "profile"))
    strategy = coerce_strategy(raw)
    if strategy is not None:
        return strategy
    for key in ("weights", "thresholds", "config", "settings", "extra", "metadata"):
        nested = _as_mapping(data.get(key))
        strategy = coerce_strategy(_first(nested, ("strategy", "routing_strategy", "profile")))
        if strategy is not None:
            return strategy
    return None


def _load_org_policy_row(session: Any, organization_id: Any) -> tuple[dict[str, Any] | None, str]:
    """SELECT one active policy row; no writes, no migrations."""
    if session is None:
        return None, "no database session"
    if organization_id is None:
        # ND-9: without an org id there is NO org policy to apply — returning
        # another tenant's row would leak its routing policy into this
        # dispatch.  Global (NULL-org) rows are only for explicit org calls.
        return None, "no organization id: org policy not applicable"
    try:
        from sqlalchemy import MetaData, Table, and_, desc, inspect, or_, select

        bind = session.get_bind() if hasattr(session, "get_bind") else getattr(session, "bind", None)
        if bind is None:
            return None, "no database bind"
        for table_name in inspect(bind).get_table_names():
            lowered = table_name.lower()
            if "policy" not in lowered and "policies" not in lowered:
                continue
            try:
                table = Table(table_name, MetaData(), autoload_with=bind)
            except Exception:
                continue
            columns = set(table.columns.keys())
            org_col = next((c for c in ("organization_id", "org_id") if c in columns), None)
            active_col = next((c for c in ("is_active", "active", "enabled") if c in columns), None)
            default_col = next((c for c in ("is_default", "default") if c in columns), None)
            id_col = next((c for c in ("id", "policy_id") if c in columns), None)

            conditions = []
            if active_col:
                conditions.append(table.c[active_col].is_(True))
            if organization_id is not None and org_col:
                # An org-specific row wins over a global (NULL org) row.
                conditions.append(
                    or_(table.c[org_col] == organization_id, table.c[org_col].is_(None))
                )
            stmt = select(table)
            if conditions:
                stmt = stmt.where(and_(*conditions))
            if org_col and organization_id is not None:
                from sqlalchemy import case

                stmt = stmt.order_by(desc(case((table.c[org_col] == organization_id, 1), else_=0)))
            if default_col:
                stmt = stmt.order_by(desc(table.c[default_col]))
            if id_col:
                stmt = stmt.order_by(table.c[id_col])
            rows = session.execute(stmt.limit(10)).mappings().all()
            if rows:
                return dict(rows[0]), f"row from {table_name}"
            return None, f"no active row in {table_name}"
        return None, "routing policy table absent"
    except Exception as exc:  # read-only fallback must never break routing
        return None, f"policy lookup failed: {type(exc).__name__}"


def resolve_strategy(
    user_preference: Any = None,
    *,
    db_session: Any = None,
    organization_id: Any = None,
    org_policy_row: Any = None,
    default: Any = RoutingStrategy.AUTOMATIC,
) -> StrategyResolution:
    """Resolve the effective strategy with user > organization > default order."""
    notes: list[str] = []

    user_strategy = coerce_strategy(user_preference)
    if user_strategy is not None:
        return StrategyResolution(user_strategy, "user", "explicit user preference")

    if user_preference is not None:
        notes.append("user preference was not recognized")

    row = org_policy_row
    row_note = "provided policy row"
    if row is None and db_session is not None:
        row, row_note = _load_org_policy_row(db_session, organization_id)

    if row is not None:
        strategy = strategy_from_row(row)
        if strategy is not None:
            data = _as_mapping(row)
            policy_id = _first(data, ("id", "policy_id"))
            return StrategyResolution(
                strategy,
                "organization",
                "; ".join([*notes, row_note]),
                policy_id=policy_id,
            )
        notes.append(f"{row_note} carried no recognized strategy")

    fallback = coerce_strategy(default, RoutingStrategy.AUTOMATIC)
    return StrategyResolution(
        fallback or RoutingStrategy.AUTOMATIC,
        "default",
        "; ".join([*notes, "request default"]) if notes else "request default",
    )


__all__ = [
    "RoutingStrategy",
    "STRATEGY_ALIASES",
    "PROFILE_TO_STRATEGY",
    "StrategyResolution",
    "coerce_strategy",
    "strategy_from_row",
    "resolve_strategy",
]
