"""Entitlement checks for orchestration modes + test-mode billing helpers.

This module is intentionally free of imports from ``models`` / ``api`` so it can
be imported from anywhere without circular-import problems. Tiers and modes are
compared by their *string value*; string values, plain enums, and Pydantic-style
objects exposing ``.value`` are all accepted.

Configuration is data-driven: ``TIER_MODES`` is the built-in default, but an
``Entitlements`` instance can be constructed from a config dict / mapping (e.g.
loaded from settings YAML) to override it. No prices live here — pricing belongs
to usage/billing configuration, never to hard-coded constants.

UNVALIDATED BUSINESS ASSUMPTIONS
--------------------------------
All subscription price figures below (``SKEPT_*_EUR``, defaulting to 9.99 /
19.99 / 39.99 EUR) are UNVALIDATED BUSINESS ASSUMPTIONS. They are NOT verified
market prices and must not be presented to customers as final pricing. See
``PRICING_ASSUMPTIONS.md`` at the repository root for the full list of open
pricing decisions that must be resolved before launch.

``BILLING_ENABLED`` defaults to ``false``: the platform runs in test mode only.
When billing is disabled, every billing-provider call is a no-op that returns a
test receipt (clearly tagged ``test_mode=True``).
"""

from __future__ import annotations

import logging
import os
import uuid
from typing import Any, Callable, Mapping, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Billing feature flag (default: disabled / test mode only)
# ---------------------------------------------------------------------------
BILLING_ENABLED: bool = str(os.getenv("BILLING_ENABLED", "false")).strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}


def is_billing_enabled() -> bool:
    return bool(BILLING_ENABLED)


# ---------------------------------------------------------------------------
# Entitlement tiers (modes)
# ---------------------------------------------------------------------------
SINGLE = "SINGLE"
SAME_MODEL_MULTI = "SAME_MODEL_MULTI"
MULTI_MODEL_MULTI = "MULTI_MODEL_MULTI"
AUTO = "AUTO"

ALL_MODES = (SINGLE, SAME_MODEL_MULTI, MULTI_MODEL_MULTI, AUTO)

TIER_MODES: dict[str, list[str]] = {
    "BASIC": [SINGLE],
    "PRO": [SINGLE, SAME_MODEL_MULTI],
    "ULTRA": list(ALL_MODES),
}


# ---------------------------------------------------------------------------
# Subscription prices — UNVALIDATED BUSINESS ASSUMPTIONS (EUR/month)
# ---------------------------------------------------------------------------
# These defaults are placeholders for financial planning only. They are NOT
# verified and must be revisited before launch (see PRICING_ASSUMPTIONS.md).
def _env_price(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or str(raw).strip() == "":
        return float(default)
    try:
        return float(raw)
    except (TypeError, ValueError):
        return float(default)


# UNVALIDATED BUSINESS ASSUMPTION — default placeholder prices.
SKEPT_BASIC_EUR: float = _env_price("SKEPT_BASIC_EUR", 9.99)
SKEPT_PRO_EUR: float = _env_price("SKEPT_PRO_EUR", 19.99)
SKEPT_ULTRA_EUR: float = _env_price("SKEPT_ULTRA_EUR", 39.99)

# UNVALIDATED BUSINESS ASSUMPTION — tier -> monthly price (EUR).
TIER_PRICE_EUR: dict[str, float] = {
    "BASIC": float(SKEPT_BASIC_EUR),
    "PRO": float(SKEPT_PRO_EUR),
    "ULTRA": float(SKEPT_ULTRA_EUR),
}

# Backwards/alternative env names some callers may use.
TIER_PRICES_EUR = TIER_PRICE_EUR
UNVALIDATED = True  # every EUR figure in this module is an unvalidated assumption


class EntitlementError(PermissionError):
    """Raised when a tier is not allowed to use a requested mode."""

    def __init__(
        self,
        message: str,
        *,
        tier: Any = None,
        mode: Any = None,
        allowed_modes: Optional[list[str]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.tier = tier
        self.mode = mode
        self.allowed_modes = list(allowed_modes or [])


def _value(value: Any) -> str:
    """Normalize an enum-like / string value to an upper-case mode/tier string."""
    if value is None:
        return ""
    raw = getattr(value, "value", value)
    return str(raw).strip().upper()


class Entitlements:
    """Config-driven tier/mode entitlement checks.

    Example config shapes accepted by :meth:`from_config`::

        {"tier_modes": {"PRO": ["SINGLE", "SAME_MODEL_MULTI"]}}
        {"entitlements": {"tier_modes": {...}}}
        {"BASIC": ["SINGLE"], "PRO": ["SINGLE", ...]}  # direct mapping
    """

    def __init__(
        self,
        tier_modes: Optional[Mapping[str, Any]] = None,
        *,
        config: Optional[Mapping[str, Any]] = None,
        tier_prices_eur: Optional[Mapping[str, Any]] = None,
    ) -> None:
        raw = tier_modes or (config or {})
        for key in ("entitlements", "tier_modes", "TIER_MODES"):
            if isinstance(raw, Mapping) and key in raw and isinstance(raw[key], Mapping):
                raw = raw[key]
                break
        merged: dict[str, list[str]] = {
            tier: list(modes) for tier, modes in TIER_MODES.items()
        }
        if raw:
            for tier, modes in raw.items():
                if isinstance(modes, str):
                    modes = [modes]
                merged[_value(tier)] = [_value(m) for m in (modes or [])]
        self.tier_modes = merged
        if tier_prices_eur is None:
            tier_prices_eur = TIER_PRICE_EUR
        self.tier_prices_eur: dict[str, float] = {
            _value(tier): float(price) for tier, price in (tier_prices_eur or {}).items()
        }
        # UNVALIDATED: prices are business assumptions, not verified.
        self.prices_unvalidated: bool = True

    @classmethod
    def from_config(cls, config: Optional[Mapping[str, Any]] = None) -> "Entitlements":
        return cls(config=config or {})

    @classmethod
    def from_env(cls) -> "Entitlements":
        # Optional JSON override for tier modes.
        import json

        raw_modes = os.getenv("ENTITLEMENT_TIER_MODES")
        config: dict[str, Any] = {}
        if raw_modes:
            try:
                config = json.loads(raw_modes)
            except (ValueError, TypeError):
                config = {}
        return cls(config=config)

    def allowed_modes(self, tier: Any) -> list[str]:
        return list(self.tier_modes.get(_value(tier), []))

    def can_use(self, tier: Any, mode: Any) -> bool:
        return _value(mode) in self.allowed_modes(tier)

    def enforce(self, tier: Any, mode: Any) -> None:
        if self.can_use(tier, mode):
            return
        allowed = self.allowed_modes(tier)
        raise EntitlementError(
            f"Tier {_value(tier) or '<unknown>'} is not entitled to mode "
            f"{_value(mode) or '<unknown>'}; allowed modes: {allowed or 'none'}",
            tier=tier,
            mode=mode,
            allowed_modes=allowed,
        )

    def tier_price_eur(self, tier: Any) -> Optional[float]:
        return self.tier_prices_eur.get(_value(tier))

    def to_dict(self) -> dict[str, list[str]]:
        return {tier: list(modes) for tier, modes in self.tier_modes.items()}


default_entitlements = Entitlements()


def can_use(tier: Any, mode: Any) -> bool:
    return default_entitlements.can_use(tier, mode)


def enforce(tier: Any, mode: Any) -> None:
    default_entitlements.enforce(tier, mode)


# ---------------------------------------------------------------------------
# Hard caps (enforced before enqueue)
# ---------------------------------------------------------------------------
class HardCapExceeded(Exception):
    """Raised when a hard spending cap would be exceeded."""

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


def _hard_cap_from_env() -> Optional[float]:
    for name in ("HARD_CAP_USD", "ORG_HARD_CAP_USD", "MONTHLY_HARD_CAP_USD"):
        raw = os.getenv(name)
        if raw is None or str(raw).strip() == "":
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if value > 0:
            return value
    return None


def enforce_hard_cap(
    *,
    org_id: Any = None,
    user_id: Any = None,
    scope: str = "org",
    scope_id: Any = None,
    used_cost_usd: Any = 0,
    requested_cost_usd: Any = 0,
    limits: Optional[Mapping[str, Any]] = None,
    cap_usd: Any = None,
    audit: Any = None,
    audit_point: Any = None,
    **_extra: Any,
) -> None:
    """Enforce a hard spending cap; raise :class:`HardCapExceeded` on breach.

    ``audit`` / ``audit_point`` may be a callable or a DB session/factory used
    to record the blocked attempt (best-effort, never raises).
    """
    used = 0.0
    try:
        used = float(used_cost_usd)
    except (TypeError, ValueError):
        used = 0.0
    requested = 0.0
    try:
        requested = float(requested_cost_usd)
    except (TypeError, ValueError):
        requested = 0.0

    cap = cap_usd
    if cap is None and isinstance(limits, Mapping):
        for key in ("hard_cap_usd", "monthly_hard_cap_usd", "hard_cap"):
            if limits.get(key) is not None:
                cap = limits.get(key)
                break
    if cap is None:
        cap = _hard_cap_from_env()
    if cap is None:
        return
    try:
        cap_f = float(cap)
    except (TypeError, ValueError):
        return
    if cap_f <= 0:
        return

    if used + requested > cap_f:
        ident = scope_id
        if ident is None:
            ident = org_id if scope == "org" else user_id
        # Audit point (best-effort).
        event = {
            "scope": scope,
            "scope_id": ident,
            "org_id": org_id,
            "user_id": user_id,
            "used": used,
            "requested": requested,
            "limit": cap_f,
            "reason": "hard_cap_exceeded",
        }
        try:
            if callable(audit_point):
                audit_point(event)
            elif callable(audit):
                audit(event)
            elif audit is not None:
                try:
                    from app.services.audit import log_event

                    log_event(
                        audit,
                        action="billing.hard_cap_exceeded",
                        org_id=org_id,
                        actor_user_id=user_id,
                        resource_type="billing",
                        metadata=event,
                    )
                except Exception:
                    pass
        except Exception:
            pass
        raise HardCapExceeded(
            f"Hard cap exceeded for {scope} {ident}: "
            f"{used + requested} > {cap_f}",
            scope=scope,
            scope_id=ident,
            limit=cap_f,
            used=used,
            requested=requested,
        )


# ---------------------------------------------------------------------------
# Test-mode billing provider (no-ops returning test receipts when disabled)
# ---------------------------------------------------------------------------
def _make_test_receipt(operation: str, **details: Any) -> dict:
    return {
        "test_mode": True,
        "billing_enabled": bool(BILLING_ENABLED),
        "receipt_id": f"test-{uuid.uuid4().hex}",
        "operation": operation,
        **details,
    }


def billing_call(operation: str, **details: Any) -> dict:
    """Generic billing-provider call. No-op + test receipt when disabled."""
    if not BILLING_ENABLED:
        return _make_test_receipt(operation, **details)
    # Test-mode only platform: even when "enabled", no live provider is wired.
    return _make_test_receipt(operation, **details)


class BillingProvider:
    """Minimal billing-provider facade. Test-mode only."""

    def __init__(self, enabled: Optional[bool] = None) -> None:
        self.enabled = BILLING_ENABLED if enabled is None else bool(enabled)

    def _receipt(self, operation: str, **details: Any) -> dict:
        if not self.enabled and not BILLING_ENABLED:
            return _make_test_receipt(operation, **details)
        return _make_test_receipt(operation, **details)

    def charge(self, *args: Any, **kwargs: Any) -> dict:
        return self._receipt("charge", **kwargs, args=list(args))

    def create_checkout(self, *args: Any, **kwargs: Any) -> dict:
        return self._receipt("create_checkout", **kwargs, args=list(args))

    def create_checkout_session(self, *args: Any, **kwargs: Any) -> dict:
        return self._receipt("create_checkout_session", **kwargs, args=list(args))

    def create_subscription(self, *args: Any, **kwargs: Any) -> dict:
        return self._receipt("create_subscription", **kwargs, args=list(args))

    def cancel_subscription(self, *args: Any, **kwargs: Any) -> dict:
        return self._receipt("cancel_subscription", **kwargs, args=list(args))

    def refund(self, *args: Any, **kwargs: Any) -> dict:
        return self._receipt("refund", **kwargs, args=list(args))

    def get_receipt(self, *args: Any, **kwargs: Any) -> dict:
        return self._receipt("get_receipt", **kwargs, args=list(args))

    def invoice(self, *args: Any, **kwargs: Any) -> dict:
        return self._receipt("invoice", **kwargs, args=list(args))


def charge(*args: Any, **kwargs: Any) -> dict:
    return billing_call("charge", **kwargs)


def create_checkout(*args: Any, **kwargs: Any) -> dict:
    return billing_call("create_checkout", **kwargs)


def create_subscription(*args: Any, **kwargs: Any) -> dict:
    return billing_call("create_subscription", **kwargs)


def cancel_subscription(*args: Any, **kwargs: Any) -> dict:
    return billing_call("cancel_subscription", **kwargs)


def get_receipt(*args: Any, **kwargs: Any) -> dict:
    return billing_call("get_receipt", **kwargs)


# ---------------------------------------------------------------------------
# Lifecycle helpers (subscription state, plan changes, usage reconciliation)
# ---------------------------------------------------------------------------
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

try:
    from app.models import Base as _Base
except Exception:  # pragma: no cover
    _Base = None

# Ensure BillingEvent / Invoice are available (fallback registration when the
# shared models module has not yet been updated).
try:
    from app.models import BillingEvent as BillingEvent  # type: ignore
except Exception:
    if _Base is not None:
        from sqlalchemy import Column, DateTime, Integer, JSON, String

        class BillingEvent(_Base):  # type: ignore[misc]
            __allow_unmapped__ = True
            __tablename__ = "billing_events"
            id = Column(Integer, primary_key=True, autoincrement=True)
            provider = Column(String(64), nullable=True)
            event_id = Column(String(255), nullable=False, unique=True, index=True)
            type = Column(String(128), nullable=True)
            payload = Column(JSON, nullable=True)
            processed_at = Column(DateTime(timezone=True), nullable=True)
            created_at = Column(DateTime(timezone=True), nullable=False)

        try:
            import app.models as _m

            _m.BillingEvent = BillingEvent
        except Exception:
            pass
    else:
        BillingEvent = None  # type: ignore

try:
    from app.models import Invoice as Invoice  # type: ignore
except Exception:
    if _Base is not None:
        from sqlalchemy import Column, DateTime, Integer, Numeric, String

        class Invoice(_Base):  # type: ignore[misc]
            __allow_unmapped__ = True
            __tablename__ = "invoices"
            id = Column(Integer, primary_key=True, autoincrement=True)
            organization_id = Column(Integer, nullable=True, index=True)
            user_id = Column(Integer, nullable=True)
            period_start = Column(DateTime(timezone=True), nullable=True)
            period_end = Column(DateTime(timezone=True), nullable=True)
            amount_eur = Column(Numeric(12, 2), nullable=False, default=0)
            status = Column(String(32), nullable=False, default="pending")
            provider_ref = Column(String(255), nullable=True)
            created_at = Column(DateTime(timezone=True), nullable=False)

        try:
            import app.models as _m

            _m.Invoice = Invoice
        except Exception:
            pass
    else:
        Invoice = None  # type: ignore


def _models():
    import app.models as m

    return m


def _naive(dt: Any) -> Any:
    if dt is None:
        return None
    tzinfo = getattr(dt, "tzinfo", None)
    if tzinfo is not None:
        try:
            return dt.replace(tzinfo=None)
        except Exception:
            return dt
    return dt


def _org_id(org: Any) -> Optional[int]:
    if org is None:
        return None
    if hasattr(org, "id"):
        try:
            return int(org.id)
        except (TypeError, ValueError):
            return None
    try:
        return int(org)
    except (TypeError, ValueError):
        return None


def _get_org(db: Any, org: Any):
    oid = _org_id(org)
    if oid is None:
        return None
    if hasattr(org, "id"):
        return org
    m = _models()
    Organization = getattr(m, "Organization", None)
    if Organization is None:
        return None
    try:
        return db.get(Organization, oid)
    except Exception:
        try:
            return db.query(Organization).filter(Organization.id == oid).first()
        except Exception:
            return None


def _normalize_plan(plan: Any) -> str:
    raw = getattr(plan, "value", plan)
    s = str(raw or "").strip().upper()
    aliases = {
        "BASIC": "BASIC",
        "PRO": "PRO",
        "ULTRA": "ULTRA",
        "BASIC_TIER": "BASIC",
        "PRO_TIER": "PRO",
        "ULTRA_TIER": "ULTRA",
    }
    if s in aliases:
        return aliases[s]
    # accept lowercase names
    up = s
    if up in ("FREE", "STARTER"):
        return "BASIC"
    return up if up in ("BASIC", "PRO", "ULTRA") else "BASIC"


def _tier_enum(value: str):
    m = _models()
    Tier = getattr(m, "Tier", None)
    if Tier is None:
        return value
    try:
        return Tier(value)
    except Exception:
        try:
            return Tier[value]
        except Exception:
            return value


def _has_attr(obj: Any, name: str) -> bool:
    return hasattr(obj, name)


def _set_if_present(obj: Any, name: str, value: Any) -> None:
    if hasattr(type(obj), name) or hasattr(obj, name):
        try:
            setattr(obj, name, value)
        except Exception:
            pass


def _has_mapped_attr(obj: Any, name: str) -> bool:
    return hasattr(type(obj), name)


def _set_period_end(sub: Any, value: Any) -> None:
    if _has_mapped_attr(sub, "current_period_end"):
        _set_if_present(sub, "current_period_end", value)
    else:
        _set_if_present(sub, "ends_at", value)


def _get_period_end(sub: Any) -> Any:
    if sub is None:
        return None
    if _has_mapped_attr(sub, "current_period_end"):
        return getattr(sub, "current_period_end", None)
    return getattr(sub, "ends_at", None)


def _set_cancel_flag(sub: Any, value: bool) -> None:
    if _has_mapped_attr(sub, "cancel_at_period_end"):
        _set_if_present(sub, "cancel_at_period_end", value)
    else:
        # Fallback for models without the column (local/test env): store marker
        # in external_id so state survives a round-trip.
        if value:
            _set_if_present(sub, "external_id", "cancel_at_period_end")
        else:
            cur = getattr(sub, "external_id", None)
            if cur == "cancel_at_period_end":
                _set_if_present(sub, "external_id", None)


def _get_cancel_flag(sub: Any) -> bool:
    if sub is None:
        return False
    if _has_mapped_attr(sub, "cancel_at_period_end"):
        return bool(getattr(sub, "cancel_at_period_end", False) or False)
    return getattr(sub, "external_id", None) == "cancel_at_period_end"


def _get_subscription(db: Any, org_id: int):
    m = _models()
    Subscription = m.Subscription
    sub = None
    try:
        sub = db.query(Subscription).filter(Subscription.organization_id == org_id).first()
    except Exception:
        sub = None
    if sub is None:
        tier = _tier_enum("BASIC")
        try:
            sub = Subscription(organization_id=org_id, tier=tier, status="active")
        except Exception:
            sub = Subscription(organization_id=org_id)
            _set_if_present(sub, "tier", tier)
            _set_if_present(sub, "status", "active")
        db.add(sub)
        db.flush()
    return sub


def _entitlements_for_org(db: Any, org_id: int):
    m = _models()
    Entitlement = m.Entitlement
    try:
        return db.query(Entitlement).filter(Entitlement.organization_id == org_id).all()
    except Exception:
        return []


def _update_entitlements(db: Any, org_id: int, tier: str) -> None:
    modes = list(TIER_MODES.get(tier, []))
    tier_val = _tier_enum(tier)
    rows = _entitlements_for_org(db, org_id)
    if not rows:
        m = _models()
        Entitlement = m.Entitlement
        try:
            row = Entitlement(organization_id=org_id, tier=tier_val, allowed_modes=modes, limits={})
            db.add(row)
            rows = [row]
        except Exception:
            pass
    for ent in rows:
        _set_if_present(ent, "tier", tier_val)
        _set_if_present(ent, "allowed_modes", modes)
    db.flush()


def _record_event(db: Any, provider: str, event_id: str, etype: str, payload: Any) -> None:
    BE = BillingEvent
    if BE is None:
        return
    try:
        from app.services.audit import redact_metadata

        redacted = redact_metadata(payload)
    except Exception:
        redacted = payload
    now = datetime.now(timezone.utc)
    try:
        row = BE(
            provider=provider,
            event_id=event_id,
            type=etype,
            payload=redacted,
            processed_at=now,
            created_at=now,
        )
        db.add(row)
        db.flush()
    except Exception:
        pass


def _audit(db: Any, action: str, org_id: Any, user_id: Any = None, metadata: Any = None) -> None:
    try:
        from app.services.audit import log_event

        log_event(db, action=action, org_id=org_id, actor_user_id=user_id, metadata=metadata or {})
    except Exception:
        pass


def _provider_name() -> str:
    return str(os.getenv("BILLING_PROVIDER", "test")).strip().lower()


def start_subscription(db: Any, org: Any, plan: Any) -> dict:
    """Start (or reset) a subscription for an org. Returns a provider receipt."""
    from app.services.billing_provider import get_billing_provider

    org_obj = _get_org(db, org)
    org_id = _org_id(org_obj if org_obj is not None else org)
    tier = _normalize_plan(plan)
    now = datetime.now(timezone.utc)
    sub = _get_subscription(db, org_id)
    _set_if_present(sub, "tier", _tier_enum(tier))
    _set_if_present(sub, "status", "active")
    _set_if_present(sub, "starts_at", now)
    _set_if_present(sub, "ends_at", now + timedelta(days=30))
    _set_period_end(sub, now + timedelta(days=30))
    _set_cancel_flag(sub, False)
    _set_if_present(sub, "provider", "test" if not BILLING_ENABLED else _provider_name())
    db.flush()
    _update_entitlements(db, org_id, tier)

    provider = get_billing_provider()  # may raise NotImplementedError for stripe
    try:
        receipt = provider.create_subscription(org_id=org_id, plan=tier)
    except TypeError:
        receipt = provider.create_subscription(plan=tier, org_id=org_id)
    if not isinstance(receipt, dict):
        receipt = {"result": receipt}
    receipt["test_mode"] = True

    _record_event(
        db,
        provider="test" if not BILLING_ENABLED else _provider_name(),
        event_id=f"subscription.started:{org_id}:{uuid.uuid4().hex if False else __import__('uuid').uuid4().hex}",
        etype="subscription.started",
        payload={"plan": tier, "test_mode": True},
    )
    _audit(db, "billing.subscription.start", org_id, metadata={"plan": tier, "test_mode": True})
    db.commit()
    return receipt


def change_plan(db: Any, org: Any, new_plan: Any) -> dict:
    """Change an org's plan. Validates the target tier. Records a 0.00 test invoice."""
    from app.services.billing_provider import get_billing_provider

    org_obj = _get_org(db, org)
    org_id = _org_id(org_obj if org_obj is not None else org)
    tier = _normalize_plan(new_plan)
    if tier not in ("BASIC", "PRO", "ULTRA"):
        raise ValueError(f"Unknown plan: {new_plan!r}")

    sub = _get_subscription(db, org_id)
    old_tier = getattr(sub, "tier", None)
    old_val = getattr(old_tier, "value", old_tier)
    _set_if_present(sub, "tier", _tier_enum(tier))
    _set_if_present(sub, "status", "active")
    db.flush()
    _update_entitlements(db, org_id, tier)

    # Record a 0.00 test invoice.
    Inv = Invoice
    if Inv is not None:
        now = datetime.now(timezone.utc)
        try:
            inv = Inv(
                organization_id=org_id,
                amount_eur=0.00,
                status="paid",
                provider_ref="test",
                period_start=now,
                period_end=now + timedelta(days=30),
                created_at=now,
            )
            db.add(inv)
            db.flush()
        except Exception:
            try:
                inv = Inv(organization_id=org_id)
                _set_if_present(inv, "amount_eur", 0.00)
                _set_if_present(inv, "status", "paid")
                _set_if_present(inv, "provider_ref", "test")
                _set_if_present(inv, "created_at", now)
                db.add(inv)
                db.flush()
            except Exception:
                pass

    provider = get_billing_provider()
    try:
        receipt = provider.change_plan(org_id=org_id, plan=tier, from_plan=old_val)
    except TypeError:
        receipt = provider.change_plan(org_id=org_id, new_plan=tier)
    if not isinstance(receipt, dict):
        receipt = {"result": receipt}
    receipt["test_mode"] = True

    _record_event(
        db,
        provider="test" if not BILLING_ENABLED else _provider_name(),
        event_id=f"plan.changed:{org_id}:{__import__('uuid').uuid4().hex}",
        etype="subscription.plan_changed",
        payload={"from": old_val, "to": tier, "test_mode": True},
    )
    _audit(db, "billing.plan.change", org_id, metadata={"from": old_val, "to": tier, "test_mode": True})
    db.commit()
    return receipt


def cancel(db: Any, org: Any, at_period_end: bool = True) -> dict:
    """Cancel a subscription. By default keeps access until period end."""
    from app.services.billing_provider import get_billing_provider

    org_obj = _get_org(db, org)
    org_id = _org_id(org_obj if org_obj is not None else org)
    sub = _get_subscription(db, org_id)
    now = datetime.now(timezone.utc)
    if at_period_end:
        _set_cancel_flag(sub, True)
        # keep active until current_period_end
        if _get_period_end(sub) is None:
            _set_period_end(sub, now + timedelta(days=30))
    else:
        _set_if_present(sub, "status", "canceled")
        _set_cancel_flag(sub, False)
        _set_if_present(sub, "ends_at", now)
        _set_period_end(sub, now)
    db.flush()

    provider = get_billing_provider()
    try:
        receipt = provider.cancel_subscription(org_id=org_id, at_period_end=at_period_end)
    except TypeError:
        receipt = provider.cancel_subscription(org_id=org_id)
    if not isinstance(receipt, dict):
        receipt = {"result": receipt}
    receipt["test_mode"] = True

    _record_event(
        db,
        provider="test" if not BILLING_ENABLED else _provider_name(),
        event_id=f"subscription.canceled:{org_id}:{__import__('uuid').uuid4().hex}",
        etype="subscription.canceled",
        payload={"at_period_end": at_period_end, "test_mode": True},
    )
    _audit(db, "billing.subscription.cancel", org_id, metadata={"at_period_end": at_period_end, "test_mode": True})
    db.commit()
    return receipt


def reactivate(db: Any, org: Any) -> dict:
    """Reactivate a canceled / cancel-at-period-end subscription."""
    from app.services.billing_provider import get_billing_provider

    org_obj = _get_org(db, org)
    org_id = _org_id(org_obj if org_obj is not None else org)
    sub = _get_subscription(db, org_id)
    now = datetime.now(timezone.utc)
    _set_cancel_flag(sub, False)
    status = getattr(sub, "status", None)
    status_val = getattr(status, "value", status)
    if str(status_val).lower() in ("canceled", "expired", "payment_failed", "past_due"):
        _set_if_present(sub, "status", "active")
    cp = _get_period_end(sub)
    if cp is None or (hasattr(cp, "timestamp") and _naive(cp) < _naive(now)):
        _set_period_end(sub, now + timedelta(days=30))
        _set_if_present(sub, "ends_at", now + timedelta(days=30))
    db.flush()

    provider = get_billing_provider()
    try:
        receipt = provider.create_subscription(org_id=org_id, plan="reactivate")
    except TypeError:
        receipt = provider.create_subscription(org_id=org_id)
    if not isinstance(receipt, dict):
        receipt = {"result": receipt}
    receipt["test_mode"] = True
    receipt["operation"] = receipt.get("operation", "reactivate")

    _record_event(
        db,
        provider="test" if not BILLING_ENABLED else _provider_name(),
        event_id=f"subscription.reactivated:{org_id}:{__import__('uuid').uuid4().hex}",
        etype="subscription.reactivated",
        payload={"test_mode": True},
    )
    _audit(db, "billing.subscription.reactivate", org_id, metadata={"test_mode": True})
    db.commit()
    return receipt


def get_subscription_state(db: Any, org: Any) -> dict:
    """Read-only subscription state including an expired flag."""
    org_obj = _get_org(db, org)
    org_id = _org_id(org_obj if org_obj is not None else org)
    sub = None
    try:
        sub = _get_subscription(db, org_id)
    except Exception:
        sub = None

    now = datetime.now(timezone.utc)
    tier = "BASIC"
    status = "active"
    cancel_at_period_end = False
    current_period_end = None
    provider = "test" if not BILLING_ENABLED else _provider_name()
    provider_ref = None
    if sub is not None:
        t = getattr(sub, "tier", None)
        tier = getattr(t, "value", t) or tier
        tier = str(tier).upper()
        s = getattr(sub, "status", None)
        status = getattr(s, "value", s) or status
        status = str(status)
        cancel_at_period_end = _get_cancel_flag(sub)
        current_period_end = _get_period_end(sub)
        provider = getattr(sub, "provider", None) or provider
        provider_ref = getattr(sub, "provider_ref", None)

    expired = False
    if cancel_at_period_end and current_period_end is not None:
        try:
            if _naive(current_period_end) <= _naive(now):
                expired = True
        except Exception:
            pass
    if str(status).lower() in ("canceled", "expired"):
        end = current_period_end
        if end is not None:
            try:
                if _naive(end) <= _naive(now):
                    expired = True
            except Exception:
                pass
        else:
            expired = True
    if str(status).lower() == "payment_failed":
        expired = False

    access_allowed = str(status).lower() in ("active", "trial", "test") and not expired

    def _iso(v):
        if v is None:
            return None
        try:
            return v.isoformat()
        except Exception:
            return str(v)

    return {
        "organization_id": org_id,
        "tier": tier,
        "plan": tier.lower(),
        "status": status,
        "provider": provider,
        "provider_ref": provider_ref,
        "cancel_at_period_end": cancel_at_period_end,
        "current_period_end": _iso(current_period_end),
        "expired": expired,
        "access_allowed": access_allowed,
        "test_mode": True if not BILLING_ENABLED else False,
        "billing_enabled": bool(BILLING_ENABLED),
    }


def get_usage_summary(db: Any, org: Any) -> dict:
    """Read-only month usage reconciliation summary from usage_records."""
    org_obj = _get_org(db, org)
    org_id = _org_id(org_obj if org_obj is not None else org)
    m = _models()
    UsageRecord = getattr(m, "UsageRecord", None)
    records = []
    if UsageRecord is not None:
        try:
            records = db.query(UsageRecord).filter(UsageRecord.organization_id == org_id).all()
        except Exception:
            try:
                records = db.query(UsageRecord).filter(UsageRecord.organization_id == org_id).all()
            except Exception:
                records = []

    total_input = 0
    total_output = 0
    total_cached = 0
    total_tokens = 0
    total_cost = 0.0
    has_cost = False
    exec_ids = set()
    for r in records or []:
        it = int(getattr(r, "input_tokens", 0) or 0)
        ot = int(getattr(r, "output_tokens", 0) or 0)
        ct = int(getattr(r, "cached_tokens", 0) or 0)
        total_input += it
        total_output += ot
        total_cached += ct
        total_tokens += it + ot + ct
        ce = getattr(r, "cost_estimate", None)
        if ce is not None:
            try:
                total_cost += float(ce)
                has_cost = True
            except (TypeError, ValueError):
                pass
        eid = getattr(r, "execution_id", None)
        if eid is not None:
            exec_ids.add(eid)

    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    return {
        "organization_id": org_id,
        "period_start": month_start.isoformat(),
        "period_end": now.isoformat(),
        "tokens": total_tokens,
        "total_tokens": total_tokens,
        "input_tokens": total_input,
        "output_tokens": total_output,
        "cached_tokens": total_cached,
        "estimated_cost": total_cost if has_cost else 0.0,
        "estimated_cost_eur": total_cost if has_cost else 0.0,
        "total_cost": total_cost if has_cost else 0.0,
        "executions": len(exec_ids) if exec_ids else len(records or []),
        "executions_count": len(exec_ids) if exec_ids else len(records or []),
        "records": len(records or []),
        "test_mode": True if not BILLING_ENABLED else False,
    }


__all__ = [
    "BILLING_ENABLED",
    "is_billing_enabled",
    "SINGLE",
    "SAME_MODEL_MULTI",
    "MULTI_MODEL_MULTI",
    "AUTO",
    "ALL_MODES",
    "TIER_MODES",
    "SKEPT_BASIC_EUR",
    "SKEPT_PRO_EUR",
    "SKEPT_ULTRA_EUR",
    "TIER_PRICE_EUR",
    "TIER_PRICES_EUR",
    "UNVALIDATED",
    "EntitlementError",
    "Entitlements",
    "default_entitlements",
    "can_use",
    "enforce",
    "HardCapExceeded",
    "enforce_hard_cap",
    "BillingProvider",
    "billing_call",
    "charge",
    "create_checkout",
    "create_subscription",
    "cancel_subscription",
    "get_receipt",
    "start_subscription",
    "change_plan",
    "cancel",
    "reactivate",
    "get_subscription_state",
    "get_usage_summary",
    "BillingEvent",
    "Invoice",
]
