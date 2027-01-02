"""How people are named to each other."""

from __future__ import annotations

from typing import Any


def display_name(user: Any) -> str:
    """Their full name, or the part of the address before the @. Never the whole address."""
    name = (getattr(user, "full_name", None) or "").strip()
    return name or str(getattr(user, "email", "") or "Someone").split("@")[0]
