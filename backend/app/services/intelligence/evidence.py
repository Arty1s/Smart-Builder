"""Evidence taxonomy shared by every cost/performance intelligence module.

This module is deliberately dependency-free (only the standard library) so it
can be imported on its own.  The five levels are the *only* levels allowed by
``COST_INTELLIGENCE_CONTRACT.md``; anything without reliable data must stay
``UNKNOWN`` and must never be rendered as ``$0`` or as a guessed number.

Labels are helpers for the API/frontend; they do not change the stored value.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Mapping

__all__ = [
    "EvidenceLevel",
    "EVIDENCE_LABELS",
    "UNKNOWN_LABEL",
    "NOT_AVAILABLE_LABEL",
    "coerce_evidence_level",
    "label_for",
    "evidence_label",
    "label",
    "display_or_unknown",
    "is_official",
    "is_quantitative",
]


class EvidenceLevel(str, Enum):
    """Contract taxonomy. Values are stable API/DB strings."""

    MEASURED = "MEASURED"
    VERIFIED_OFFICIAL = "VERIFIED_OFFICIAL"
    CALCULATED_ESTIMATE = "CALCULATED_ESTIMATE"
    OBSERVED = "OBSERVED"
    UNKNOWN = "UNKNOWN"


EVIDENCE_LABELS: dict[EvidenceLevel, str] = {
    EvidenceLevel.MEASURED: "Measured (our execution)",
    EvidenceLevel.VERIFIED_OFFICIAL: "Verified official source",
    EvidenceLevel.CALCULATED_ESTIMATE: "Calculated estimate",
    EvidenceLevel.OBSERVED: "Observed (non-official)",
    EvidenceLevel.UNKNOWN: "Unknown / Not available",
}

UNKNOWN_LABEL = "Unknown"
NOT_AVAILABLE_LABEL = "Not available"


def coerce_evidence_level(value: Any) -> EvidenceLevel:
    """Best-effort conversion of a stored/API value to :class:`EvidenceLevel`.

    Unknown or malformed values deliberately degrade to ``UNKNOWN``; we never
    guess a stronger evidence level than the data supports.
    """

    if isinstance(value, EvidenceLevel):
        return value
    raw = getattr(value, "value", value)
    if isinstance(raw, str):
        try:
            return EvidenceLevel(raw.strip().upper())
        except ValueError:
            pass
    if isinstance(value, Mapping):
        return coerce_evidence_level(value.get("evidence"))
    return EvidenceLevel.UNKNOWN


def label_for(level: Any) -> str:
    """Return the human-readable badge label for an evidence level."""

    return EVIDENCE_LABELS[coerce_evidence_level(level)]


#: Aliases for callers that prefer a different helper name.
evidence_label = label_for
label = label_for


def display_or_unknown(value: Any, level: Any) -> Any:
    """Return ``value`` only when it is evidence-backed, else the Unknown label.

    This is the safe renderer for monetary figures: ``None``/UNKNOWN must show
    as "Unknown", never as ``$0``.
    """

    if coerce_evidence_level(level) is EvidenceLevel.UNKNOWN or value is None:
        return UNKNOWN_LABEL
    return value


def is_official(level: Any) -> bool:
    """True only for a genuinely verified official source."""

    return coerce_evidence_level(level) is EvidenceLevel.VERIFIED_OFFICIAL


def is_quantitative(level: Any) -> bool:
    """True when the figure may be shown as a number (not a guess)."""

    return coerce_evidence_level(level) in {
        EvidenceLevel.MEASURED,
        EvidenceLevel.VERIFIED_OFFICIAL,
        EvidenceLevel.CALCULATED_ESTIMATE,
    }


if __name__ == "__main__":  # pragma: no cover - inline demo
    print("Evidence levels:", [e.value for e in EvidenceLevel])
    print("Label for UNKNOWN:", label_for("UNKNOWN"))
    print("Display missing cost:", display_or_unknown(None, EvidenceLevel.UNKNOWN))
