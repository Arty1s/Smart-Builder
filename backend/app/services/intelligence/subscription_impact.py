"""Subscription allowance impact (pure, no DB/network).

A fraction of a subscription allowance is only defensible when the allowance
model is one of ``messages``, ``tokens``, ``windows`` **and** a numeric limit is
known.  Otherwise ``fraction_used`` stays ``None`` with an explicit
"not defensible" note.  Observed (non-official) limits are never upgraded to
official limits.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, Field, field_validator

try:  # package import
    from .evidence import EvidenceLevel, coerce_evidence_level
    from .methodology import METHODOLOGY_VERSION
except ImportError:  # direct-file import
    from evidence import EvidenceLevel, coerce_evidence_level  # type: ignore
    from methodology import METHODOLOGY_VERSION  # type: ignore

__all__ = [
    "AllowanceImpactModel",
    "AllowanceImpact",
    "estimate_allowance_impact",
]

_KNOWN_MODELS = frozenset({"messages", "tokens", "windows"})
_LIMIT_KEYS = (
    "limit_quantity",
    "limit_count",
    "allowance_quantity",
    "usage_limit_quantity",
    "limit",
    "usage_limit",
    "limit_tokens",
    "limit_messages",
    "limit_windows",
)
_DESC_RE = re.compile(
    r"(?<![\d.,])(?P<num>\d+(?:[.,]\d+)?)\s*"
    r"(?P<scale>k|m|thousand|million)?\s*"
    r"(?P<unit>messages?|tokens?|windows?|requests?|calls?|completions?)",
    re.IGNORECASE,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        validate_assignment=True,
        str_strip_whitespace=True,
        allow_inf_nan=False,
    )


class AllowanceImpactModel(StrictModel):
    """Validated result for one subscription row."""

    fraction_used: float | None = None
    windows_equivalent: float | None = None
    evidence: EvidenceLevel = EvidenceLevel.UNKNOWN
    notes: list[str] = Field(default_factory=list)

    @field_validator("fraction_used", "windows_equivalent", mode="before")
    @classmethod
    def _coerce_float(cls, value: Any) -> Any:
        if isinstance(value, (str, Decimal, int)) and not isinstance(value, bool):
            try:
                return float(value)
            except (InvalidOperation, TypeError, ValueError):
                return value
        return value


class AllowanceImpact(dict):
    """Dict-compatible result: both ``result["fraction_used"]`` and attributes work."""

    def __init__(self, model: AllowanceImpactModel) -> None:
        self.model = model
        super().__init__(
            fraction_used=model.fraction_used,
            windows_equivalent=model.windows_equivalent,
            evidence=model.evidence,
            notes=list(model.notes),
        )

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc


def _as_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "model_dump"):
        return dict(value.model_dump())
    if hasattr(value, "__dict__"):
        return {k: v for k, v in vars(value).items() if not k.startswith("_")}
    return {}


def _number(value: Any) -> Decimal | None:
    """Parse a numeric limit/count, including '1M'/'1k' shorthand."""

    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        match = re.fullmatch(r"(?P<num>\d+(?:\.\d+)?)\s*(?P<scale>k|m|million|thousand)?", text, re.I)
        if not match:
            return None
        value = match.group("num") + (
            {"k": "e3", "m": "e6", "thousand": "e3", "million": "e6"}[match.group("scale").lower()]
            if match.group("scale")
            else ""
        )
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return dec if dec.is_finite() and dec > 0 else None


def _limit_from_row(row: Mapping[str, Any]) -> tuple[Decimal | None, str | None]:
    for key in _LIMIT_KEYS:
        if row.get(key) is None:
            continue
        parsed = _number(row[key])
        if parsed is not None:
            return parsed, f"numeric limit quantity from '{key}'"
    desc = row.get("usage_limit_desc")
    if isinstance(desc, str) and desc.strip():
        match = _DESC_RE.search(desc)
        if match and "unlimited" not in desc.lower():
            scale = (match.group("scale") or "").lower()
            multiplier = {
                "k": Decimal("1000"),
                "thousand": Decimal("1000"),
                "m": Decimal("1000000"),
                "million": Decimal("1000000"),
            }.get(scale, Decimal("1"))
            try:
                value = Decimal(match.group("num").replace(",", "")) * multiplier
            except InvalidOperation:
                return None, None
            if value > 0:
                return value, (
                    "limit quantity parsed from usage_limit_desc "
                    + repr(desc)
                    + " (indicative, verify against an official source)"
                )
    return None, None


def _used_units(usage: Mapping[str, Any], allowance_model: str, notes: list[str]) -> Decimal | None:
    if allowance_model == "tokens":
        total = sum(
            Decimal(str(usage.get(key) or 0))
            for key in ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens")
        )
        return total if total > 0 else None
    if allowance_model == "messages":
        for key in ("messages", "requests", "calls"):
            if usage.get(key) is not None:
                count = _number(usage[key])
                if count is not None:
                    return count
        return None
    if allowance_model == "windows":
        if usage.get("windows") is not None:
            return _number(usage["windows"])
        notes.append(
            "One execution is counted as one window; no separate window count was measured."
        )
        return Decimal("1")
    return None


def estimate_allowance_impact(
    usage: Any,
    sub_row: Mapping[str, Any] | None,
) -> AllowanceImpact:
    """Return ``{fraction_used, windows_equivalent, evidence, notes}``.

    ``usage`` may be a :class:`~counterfactual.UsageBreakdown` or any mapping.
    Fractions are rounded to 6 decimal places (fractions are not money).
    """

    usage_map = _as_dict(usage)
    row = _as_dict(sub_row)
    notes: list[str] = []

    allowance_model = str(row.get("allowance_model") or "unknown").strip().lower()
    claimed = coerce_evidence_level(row.get("evidence"))
    has_official_metadata = bool(row.get("source_url")) and bool(row.get("verification_date"))

    if claimed is EvidenceLevel.VERIFIED_OFFICIAL and not has_official_metadata:
        notes.append(
            "Official evidence claimed without source_url/verification_date; "
            "downgraded to OBSERVED (non-official), never presented as official."
        )
        claimed = EvidenceLevel.OBSERVED
    if claimed is EvidenceLevel.OBSERVED:
        notes.append("Observed subscription limit is non-official; never presented as official.")

    def _result(
        fraction: float | None,
        windows: float | None,
        evidence: EvidenceLevel,
    ) -> AllowanceImpact:
        result_notes = list(notes)
        result_notes.append(
            "Methodology v" + METHODOLOGY_VERSION + ": fractions use measured usage only."
        )
        return AllowanceImpact(
            AllowanceImpactModel(
                fraction_used=fraction,
                windows_equivalent=windows,
                evidence=evidence,
                notes=result_notes,
            )
        )

    # -- no row / unknown allowance model / no known limit -> not defensible --
    if not row:
        notes.append(
            "not defensible: no subscription row supplied, so no limit is known; "
            "fraction_used is None (not 0)."
        )
        return _result(None, None, EvidenceLevel.UNKNOWN)

    if allowance_model not in _KNOWN_MODELS:
        notes.append(
            "not defensible: allowance_model="
            + repr(allowance_model)
            + " is not one of messages/tokens/windows; fraction_used is None."
        )
        return _result(None, None, claimed if claimed is EvidenceLevel.OBSERVED else EvidenceLevel.UNKNOWN)

    limit, limit_source = _limit_from_row(row)
    if limit is None:
        notes.append(
            "not defensible: limit quantity is unknown/NULL for allowance_model="
            + repr(allowance_model)
            + "; fraction_used is None (no zero or guess substituted)."
        )
        return _result(None, None, claimed if claimed is EvidenceLevel.OBSERVED else EvidenceLevel.UNKNOWN)

    used = _used_units(usage_map, allowance_model, notes)
    if used is None:
        notes.append(
            "not defensible: the measured "
            + allowance_model
            + " count is unavailable; fraction_used is None."
        )
        return _result(None, None, claimed if claimed is EvidenceLevel.OBSERVED else EvidenceLevel.UNKNOWN)

    fraction = float((used / limit).quantize(Decimal("0.000001")))
    notes.append(
        "fraction_used = "
        + str(used)
        + " measured "
        + allowance_model
        + " / "
        + str(limit)
        + " allowance units; "
        + (limit_source or "limit quantity unknown")
        + "."
    )

    limit_window = row.get("limit_window") or row.get("window")
    windows_equivalent: float | None = None
    if limit_window is not None and str(limit_window).strip():
        windows_equivalent = fraction
        notes.append(
            "windows_equivalent = fraction of one '" + str(limit_window) + "' allowance window."
        )
    else:
        notes.append("limit_window unknown; windows_equivalent is None (not inferred).")

    evidence = (
        EvidenceLevel.CALCULATED_ESTIMATE
        if claimed is EvidenceLevel.VERIFIED_OFFICIAL
        else claimed
    )
    if evidence is not EvidenceLevel.CALCULATED_ESTIMATE:
        notes.append(
            "Fraction uses a non-official limit; treat the number as observed, "
            "not as an official allowance."
        )
    return _result(fraction, windows_equivalent, evidence)


if __name__ == "__main__":  # pragma: no cover - inline demo
    from pprint import pprint

    print("--- UNKNOWN (no subscription row) ---")
    pprint(dict(estimate_allowance_impact({"input_tokens": 1000}, None)))
    print("--- CALCULATED path (verified limit supplied by caller) ---")
    pprint(
        dict(
            estimate_allowance_impact(
                {"input_tokens": 500_000, "output_tokens": 100_000},
                {
                    "competitor": "example-vendor",
                    "plan_name": "example",
                    "allowance_model": "tokens",
                    "limit_quantity": 1_000_000,
                    "limit_window": "month",
                    "evidence": "VERIFIED_OFFICIAL",
                    "source_url": "https://example.invalid/official-plan",
                    "verification_date": "2026-01-01",
                },
            )
        )
    )
