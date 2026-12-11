"""Billing provider abstraction (test mode default).

Only a deterministic test provider is implemented. Selecting a live provider
(``BILLING_PROVIDER=stripe``) raises ``NotImplementedError`` rather than
silently faking a live charge.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import uuid
from typing import Any, Mapping, Protocol, runtime_checkable


def _billing_enabled() -> bool:
    return str(os.getenv("BILLING_ENABLED", "false")).strip().lower() in {"1", "true", "yes", "on"}


@runtime_checkable
class BillingProvider(Protocol):
    """Minimal billing provider protocol."""

    def create_subscription(self, *args: Any, **kwargs: Any) -> dict[str, Any]: ...

    def change_plan(self, *args: Any, **kwargs: Any) -> dict[str, Any]: ...

    def cancel_subscription(self, *args: Any, **kwargs: Any) -> dict[str, Any]: ...

    def create_invoice(self, *args: Any, **kwargs: Any) -> dict[str, Any]: ...

    def create_checkout(self, *args: Any, **kwargs: Any) -> dict[str, Any]: ...

    def charge(self, *args: Any, **kwargs: Any) -> dict[str, Any]: ...

    def refund(self, *args: Any, **kwargs: Any) -> dict[str, Any]: ...


def _canonical_payload(payload: Any) -> str:
    if isinstance(payload, (bytes, bytearray)):
        return bytes(payload).decode("utf-8", "replace")
    if isinstance(payload, str):
        return payload
    try:
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):
        return str(payload)


def sign(payload: Any) -> str:
    """HMAC-SHA256 signature (hex) using BILLING_WEBHOOK_SECRET."""
    secret = os.getenv("BILLING_WEBHOOK_SECRET", "")
    message = _canonical_payload(payload)
    return hmac.new(secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()


class TestBillingProvider:
    """Deterministic test-mode provider. Never touches a live provider."""

    def __init__(self, enabled: bool | None = None) -> None:
        self.enabled = _billing_enabled() if enabled is None else bool(enabled)

    def _receipt(self, operation: str, **details: Any) -> dict[str, Any]:
        body = {"operation": operation, **details}
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:16]
        return {
            "test_mode": True,
            "billing_enabled": bool(self.enabled),
            "receipt_id": f"test-{operation}-{digest}",
            "operation": operation,
            **details,
        }

    # Mutating operations -----------------------------------------------------
    def create_subscription(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self._receipt("create_subscription", **kwargs, args=list(args))

    def change_plan(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self._receipt("change_plan", **kwargs, args=list(args))

    def cancel_subscription(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self._receipt("cancel_subscription", **kwargs, args=list(args))

    def create_invoice(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self._receipt("create_invoice", **kwargs, args=list(args))

    def create_checkout(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self._receipt("create_checkout", **kwargs, args=list(args))

    def create_checkout_session(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self._receipt("create_checkout_session", **kwargs, args=list(args))

    def charge(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self._receipt("charge", **kwargs, args=list(args))

    def refund(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self._receipt("refund", **kwargs, args=list(args))

    def invoice(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self._receipt("invoice", **kwargs, args=list(args))

    def get_receipt(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self._receipt("get_receipt", **kwargs, args=list(args))

    # Convenience alias used by legacy callers.
    def subscribe(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self.create_subscription(*args, **kwargs)


def get_billing_provider() -> BillingProvider:
    provider = str(os.getenv("BILLING_PROVIDER", "test")).strip().lower()
    if provider == "test":
        return TestBillingProvider()
    if provider == "stripe":
        raise NotImplementedError("configure Stripe credentials")
    raise ValueError(f"Unknown BILLING_PROVIDER: {provider!r}")


__all__ = [
    "BillingProvider",
    "TestBillingProvider",
    "get_billing_provider",
    "sign",
]