"""Provider adapters and gateway.

Exports are resolved lazily so importing the dependency-free ``base`` or
``mock_provider`` modules never requires an HTTP client or database.
"""

from __future__ import annotations

import importlib
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "ChatRequest": ("base", "ChatRequest"),
    "ChatResponse": ("base", "ChatResponse"),
    "ProviderModel": ("base", "ProviderModel"),
    "UsageRecord": ("base", "UsageRecord"),
    "ProviderAdapter": ("base", "ProviderAdapter"),
    "ProviderError": ("base", "ProviderError"),
    "ProviderTimeoutError": ("base", "ProviderTimeoutError"),
    "ProviderConnectionError": ("base", "ProviderConnectionError"),
    "ProviderHTTPError": ("base", "ProviderHTTPError"),
    "ProviderRateLimitError": ("base", "ProviderRateLimitError"),
    "ProviderBudgetError": ("base", "ProviderBudgetError"),
    "redact": ("base", "redact"),
    "OpenAICompatibleAdapter": ("openai_compatible", "OpenAICompatibleAdapter"),
    "validate_base_url": ("openai_compatible", "validate_base_url"),
    "OpenCodeAdapter": ("opencode", "OpenCodeAdapter"),
    "OpenCodeEnvConfig": ("opencode", "OpenCodeEnvConfig"),
    "DiscoveredCapability": ("opencode", "DiscoveredCapability"),
    "BLOCKER_MESSAGE": ("opencode", "BLOCKER_MESSAGE"),
    "DEFAULT_OPENCODE_BASE_URL": ("opencode", "DEFAULT_OPENCODE_BASE_URL"),
    "DEFAULT_OPENCODE_TIMEOUT_S": ("opencode", "DEFAULT_OPENCODE_TIMEOUT_S"),
    "DEFAULT_MAX_BUDGET_USD": ("opencode", "DEFAULT_MAX_BUDGET_USD"),
    "DEFAULT_MAX_TOKENS": ("opencode", "DEFAULT_MAX_TOKENS"),
    "OPENCODE_BASE_URL_ENV": ("opencode", "OPENCODE_BASE_URL_ENV"),
    "OPENCODE_API_KEY_ENV": ("opencode", "OPENCODE_API_KEY_ENV"),
    "OPENCODE_TIMEOUT_S_ENV": ("opencode", "OPENCODE_TIMEOUT_S_ENV"),
    "OPENCODE_MAX_BUDGET_USD_ENV": ("opencode", "OPENCODE_MAX_BUDGET_USD_ENV"),
    "read_env_config": ("opencode", "read_env_config"),
    "env_blockers": ("opencode", "env_blockers"),
    "map_models_entry": ("opencode", "map_models_entry"),
    "MockProvider": ("mock_provider", "MockProvider"),
    "MOCK_MODEL_ECHO": ("mock_provider", "MOCK_MODEL_ECHO"),
    "MOCK_MODEL_TOOLS": ("mock_provider", "MOCK_MODEL_TOOLS"),
    "ProviderConfig": ("gateway", "ProviderConfig"),
    "ProviderGateway": ("gateway", "ProviderGateway"),
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str) -> Any:
    """Resolve an exported symbol on first access (PEP 562)."""
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = importlib.import_module(f".{target[0]}", __name__)
    value = getattr(module, target[1])
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_EXPORTS))
