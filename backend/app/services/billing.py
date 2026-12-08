"""Entitlement checks for orchestration modes.

This module is intentionally free of imports from ``models`` / ``api`` so it can
be imported from anywhere without circular-import problems. Tiers and modes are
compared by their *string value*; string values, plain enums, and Pydantic-style
objects exposing ``.value`` are all accepted.

Configuration is data-driven: ``TIER_MODES`` is the built-in default, but an
``Entitlements`` instance can be constructed from a config dict / mapping (e.g.
loaded from settings YAML) to override it. No prices live here — pricing belongs
to usage/billing configuration, never to hard-coded constants.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

# Canonical mode names (string values of ExecutionMode, see ARCHITECTURE.md).
SINGLE = "SINGLE"
SAME_MODEL_MULTI = "SAME_MODEL_MULTI"
MULTI_MODEL_MULTI = "MULTI_MODEL_MULTI"
AUTO = "AUTO"

ALL_MODES = (SINGLE, SAME_MODEL_MULTI, MULTI_MODEL_MULTI, AUTO)
# AUTO is an internal decision mode; it requires the top tier because it may
# resolve to multi-model multi-agent execution.

# Built-in tier -> allowed modes mapping. Config may override this entirely.
TIER_MODES: dict[str, list[str]] = {
    "BASIC": [SINGLE],
    "PRO": [SINGLE, SAME_MODEL_MULTI],
    "ULTRA": list(ALL_MODES),
}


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

    Unknown tiers and unknown modes are always denied (fail closed).
    """

    def __init__(
        self,
        tier_modes: Optional[Mapping[str, Any]] = None,
        *,
        config: Optional[Mapping[str, Any]] = None,
    ) -> None:
        raw = tier_modes or (config or {})
        # Support nested config {"entitlements": {...}} / {"tier_modes": {...}}.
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

    @classmethod
    def from_config(cls, config: Optional[Mapping[str, Any]] = None) -> "Entitlements":
        return cls(config=config or {})

    def allowed_modes(self, tier: Any) -> list[str]:
        return list(self.tier_modes.get(_value(tier), []))

    def can_use(self, tier: Any, mode: Any) -> bool:
        """Return True iff ``tier`` is configured to allow ``mode``."""
        return _value(mode) in self.allowed_modes(tier)

    def enforce(self, tier: Any, mode: Any) -> None:
        """Raise :class:`EntitlementError` unless ``tier`` allows ``mode``."""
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

    def to_dict(self) -> dict[str, list[str]]:
        return {tier: list(modes) for tier, modes in self.tier_modes.items()}


# Module-level convenience instance / helpers.
default_entitlements = Entitlements()


def can_use(tier: Any, mode: Any) -> bool:
    return default_entitlements.can_use(tier, mode)


def enforce(tier: Any, mode: Any) -> None:
    default_entitlements.enforce(tier, mode)


__all__ = [
    "SINGLE",
    "SAME_MODEL_MULTI",
    "MULTI_MODEL_MULTI",
    "AUTO",
    "ALL_MODES",
    "TIER_MODES",
    "EntitlementError",
    "Entitlements",
    "default_entitlements",
    "can_use",
    "enforce",
]
