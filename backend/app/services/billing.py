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
    "UNVALIDATED",
]
