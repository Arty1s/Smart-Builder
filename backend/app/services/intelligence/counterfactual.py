"""Counterfactual cost estimates for competitors (no DB, no network).

Public contract (COST_INTELLIGENCE_CONTRACT.md)::

    UsageBreakdown(...)
    CounterfactualEstimate(...)
    estimate_counterfactual(usage, price_row, competitor) -> CounterfactualEstimate

Rates are always read from the caller-supplied ``price_row``; this module
contains no competitor prices.  A missing/NULL required rate yields ``UNKNOWN``
with ``None`` costs -- never zero.  Every adjustment is disclosed as its own
human-readable entry in ``assumptions`` so the estimate can be audited line by
line.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, field_validator

try:  # package import
    from .evidence import EvidenceLevel
    from .methodology import (
        ADJUSTMENT_DEFAULTS,
        BAND_FACTORS,
        FORMULA_STEPS,
        METHODOLOGY_VERSION,
        QUALITY_CAVEAT,
        missing_inputs_note,
    )
except ImportError:  # direct-file import (python counterfactual.py)
    from evidence import EvidenceLevel  # type: ignore
    from methodology import (  # type: ignore
        ADJUSTMENT_DEFAULTS,
        BAND_FACTORS,
        FORMULA_STEPS,
        METHODOLOGY_VERSION,
        QUALITY_CAVEAT,
        missing_inputs_note,
    )

__all__ = [
    "StrictModel",
    "UsageBreakdown",
    "CounterfactualEstimate",
    "estimate_counterfactual",
]

_ONE_MILLION = Decimal("1000000")
_CENT = Decimal("0.0001")
_ALLOWED_CONFIDENCE = {"low", "medium", "high"}


class StrictModel(BaseModel):
    """Pydantic v2 strict model: extra keys forbidden, types not silently widened."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        validate_assignment=True,
        str_strip_whitespace=True,
        allow_inf_nan=False,
        populate_by_name=True,
    )

    def __getitem__(self, key: str) -> Any:
        if key not in type(self).model_fields:
            raise KeyError(key)
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


def _int_before(value: Any) -> Any:
    """Accept integral numeric strings/Decimals/floats, reject everything else."""

    if isinstance(value, bool):
        return value  # let pydantic's strict int reject bools
    if isinstance(value, str):
        try:
            return int(Decimal(value.strip()))
        except (InvalidOperation, ValueError):
            return value
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _float_before(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, (str, Decimal, int)):
        try:
            return float(value)
        except (InvalidOperation, TypeError, ValueError):
            return value
    return value


class UsageBreakdown(StrictModel):
    """Measured usage for one execution (all counts non-negative)."""

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    retries: int = Field(default=0, ge=0)
    agent_overhead_factor: float = Field(default=1.0, ge=0)
    duration_s: float = Field(default=0.0, ge=0)

    _coerce_counts = field_validator(
        "input_tokens",
        "output_tokens",
        "cached_tokens",
        "reasoning_tokens",
        "tool_calls",
        "retries",
        mode="before",
    )(_int_before)
    _coerce_floats = field_validator(
        "agent_overhead_factor", "duration_s", mode="before"
    )(_float_before)


class CounterfactualEstimate(StrictModel):
    """Auditable counterfactual cost band for one competitor."""

    competitor: str
    cost_low_usd: float | None = None
    cost_central_usd: float | None = None
    cost_high_usd: float | None = None
    evidence: EvidenceLevel = EvidenceLevel.UNKNOWN
    methodology: str
    assumptions: list[str] = Field(default_factory=list)
    source_url: str | None = None
    verification_date: str | None = None
    confidence: Literal["low", "medium", "high"] | None = None
    quality_caveat: Literal["Equal tokens != equal quality"] = QUALITY_CAVEAT

    @field_validator("verification_date", mode="before")
    @classmethod
    def _date_to_iso(cls, value: Any) -> Any:
        if isinstance(value, datetime):
            return value.date().isoformat()
        if isinstance(value, date):
            return value.isoformat()
        return value

    @field_validator("confidence", mode="before")
    @classmethod
    def _normalise_confidence(cls, value: Any) -> Any:
        if isinstance(value, str):
            lowered = value.strip().lower()
            return lowered if lowered in _ALLOWED_CONFIDENCE else None
        return value


# --------------------------------------------------------------------------- #
# Pure helpers
# --------------------------------------------------------------------------- #


def _as_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "model_dump"):
        return dict(value.model_dump())
    if hasattr(value, "__dict__"):
        return {
            k: v for k, v in vars(value).items() if not k.startswith("_")
        }
    return {}


def _rate(row: Mapping[str, Any], keys: tuple[str, ...]) -> Decimal | None:
    """First non-null, finite, non-negative numeric rate among ``keys``."""

    for key in keys:
        if key not in row or row[key] is None:
            continue
        try:
            value = Decimal(str(row[key]))
        except (InvalidOperation, TypeError, ValueError):
            continue
        if value.is_finite() and value >= 0:
            return value
    return None


def _fmt(value: Decimal | float | int) -> str:
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    return format(dec.normalize(), "f")


def _usd(value: Decimal) -> float:
    return float(value.quantize(_CENT, rounding=ROUND_HALF_UP))


def _factor(value: Any, default: float) -> tuple[Decimal, bool]:
    """Return (factor, was_supplied). Invalid/negative values fall back safely."""

    if value is None:
        return Decimal(str(default)), False
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal(str(default)), False
    if not dec.is_finite() or dec < 0:
        return Decimal(str(default)), False
    return dec, True


def _usage(value: Any) -> UsageBreakdown:
    return value if isinstance(value, UsageBreakdown) else UsageBreakdown.model_validate(_as_dict(value))


# --------------------------------------------------------------------------- #
# Public function
# --------------------------------------------------------------------------- #


def estimate_counterfactual(
    usage: UsageBreakdown,
    price_row: dict | None,
    competitor: str,
    *,
    tokenization_factor: float = 1.0,
) -> CounterfactualEstimate:
    """Estimate a competitor's cost for the same measured usage.

    ``price_row`` is caller-supplied registry/verified data.  Required rates are
    an input rate and an output rate (USD per 1M tokens); a NULL cache-read rate
    simply disables the cache credit.  If a required rate is missing, every cost
    is ``None`` and the methodology names the missing input.
    """

    breakdown = _usage(usage)
    row = _as_dict(price_row)
    defaults = ADJUSTMENT_DEFAULTS

    in_rate = _rate(row, ("input_per_1m_usd", "input_cost_per_1m", "input_per_1m"))
    out_rate = _rate(row, ("output_per_1m_usd", "output_cost_per_1m", "output_per_1m"))
    cache_rate = _rate(
        row, ("cache_read_per_1m_usd", "cached_cost_per_1m", "cache_read_per_1m")
    )
    reasoning_rate_override = _rate(row, ("reasoning_per_1m_usd",))
    reasoning_rate = reasoning_rate_override if reasoning_rate_override is not None else out_rate

    missing: list[str] = []
    if not row:
        missing.append("price_row (no verified price row supplied)")
    if in_rate is None:
        missing.append("input_per_1m_usd (NULL/missing input rate)")
    if out_rate is None:
        missing.append("output_per_1m_usd (NULL/missing output rate)")
    currency = row.get("currency", "USD")
    if isinstance(currency, str) and currency.strip().upper() != "USD":
        missing.append(f"currency={currency!r} (only USD supported; no FX fabricated)")
    elif currency is None:
        missing.append("currency (NULL/unknown currency)")

    # -- band factors: row override wins, otherwise methodology defaults ----
    band_override = row.get("band_factors") if isinstance(row.get("band_factors"), Mapping) else {}

    def _band_value(default_key: str, aliases: tuple[str, ...]) -> tuple[Decimal, bool]:
        for name in aliases:
            if row.get(name) is not None:
                return _factor(row[name], BAND_FACTORS[default_key])
        for name in (*aliases, default_key):
            if band_override.get(name) is not None:
                return _factor(band_override[name], BAND_FACTORS[default_key])
        return Decimal(str(BAND_FACTORS[default_key])), False

    low_factor, low_from_row = _band_value("low", ("low_factor", "cost_low_factor"))
    central_factor, central_from_row = _band_value("central", ("central_factor", "cost_central_factor"))
    high_factor, high_from_row = _band_value("high", ("high_factor", "cost_high_factor"))
    band_from_row = low_from_row or central_from_row or high_from_row

    # -- adjustment settings (defaults are neutral, never invented) ---------
    tf, tf_supplied = _factor(tokenization_factor, float(defaults["tokenization_factor"]))
    tool_tokens, tool_tokens_supplied = _factor(
        row.get("tool_call_overhead_tokens"), int(defaults["tool_call_overhead_tokens"])
    )
    retry_tokens, retry_tokens_supplied = _factor(
        row.get("retry_overhead_tokens"), int(defaults["retry_overhead_tokens"])
    )
    agent_factor, _ = _factor(
        breakdown.agent_overhead_factor, float(defaults["agent_overhead_factor"])
    )

    # -- every adjustment gets its own human-readable assumption line -------
    assumptions: list[str] = []
    assumptions.append(
        "Tokenization factor: "
        + _fmt(tf)
        + (
            " supplied by caller; applied to all token-derived costs."
            if tf_supplied and tf != Decimal("1.0")
            else " (methodology default); no cross-tokenizer adjustment claimed."
        )
    )
    assumptions.append(
        "Reasoning tokens: "
        + str(breakdown.reasoning_tokens)
        + " billed at "
        + (
            "the row-supplied reasoning_per_1m_usd rate of "
            + _fmt(reasoning_rate_override)
            + " USD/1M."
            if reasoning_rate_override is not None
            else "the output rate"
            + (
                " (" + _fmt(out_rate) + " USD/1M)."
                if out_rate is not None
                else ", which is itself missing, so no reasoning cost was computed."
            )
            + " Output rate is used unless the row supplies a numeric reasoning rate."
        )
    )
    if cache_rate is not None and in_rate is not None and cache_rate < in_rate:
        cache_desc = (
            "Cache credit: applied; "
            + str(breakdown.cached_tokens)
            + " cached tokens credited at the verified cache_read rate "
            + _fmt(cache_rate)
            + " USD/1M against the input rate "
            + _fmt(in_rate)
            + " USD/1M."
        )
    else:
        cache_desc = (
            "Cache credit: not applied; cache_read_per_1m_usd is "
            + ("NULL" if cache_rate is None else "not below the input rate")
            + " and no credit was invented."
        )
    assumptions.append(cache_desc)
    tool_cost = (
        Decimal(breakdown.tool_calls) * tool_tokens * in_rate / _ONE_MILLION
        if in_rate is not None
        else Decimal("0")
    )
    assumptions.append(
        "Tool-call overhead assumption: "
        + _fmt(tool_tokens)
        + " tokens per tool call "
        + (
            "supplied by the price row"
            if tool_tokens_supplied
            else "(methodology default: no overhead invented)"
        )
        + "."
    )
    assumptions.append(
        "Tool-call overhead applied: "
        + str(breakdown.tool_calls)
        + " calls x "
        + _fmt(tool_tokens)
        + " tokens at the input rate = USD "
        + _fmt(tool_cost)
        + "."
    )
    retry_cost = (
        Decimal(breakdown.retries) * retry_tokens * in_rate / _ONE_MILLION
        if in_rate is not None
        else Decimal("0")
    )
    assumptions.append(
        "Retry overhead assumption: "
        + _fmt(retry_tokens)
        + " tokens per retry "
        + (
            "supplied by the price row"
            if retry_tokens_supplied
            else "(methodology default: no overhead invented)"
        )
        + "."
    )
    assumptions.append(
        "Retry overhead applied: "
        + str(breakdown.retries)
        + " retries x "
        + _fmt(retry_tokens)
        + " tokens at the input rate = USD "
        + _fmt(retry_cost)
        + "."
    )
    assumptions.append(
        "Agent overhead factor: "
        + _fmt(agent_factor)
        + " from measured usage, applied to the token subtotal."
    )
    assumptions.append(
        "Band factors LOW/CENTRAL/HIGH = "
        + "/".join((_fmt(low_factor), _fmt(central_factor), _fmt(high_factor)))
        + (
            " taken from the supplied price row (explicit override)."
            if band_from_row
            else " from methodology v" + METHODOLOGY_VERSION + " defaults."
        )
    )

    source_url = row.get("source_url")
    verification_date = row.get("verification_date")
    if source_url is not None:
        source_url = str(source_url)
    if isinstance(verification_date, (date, datetime)):
        verification_date = (
            verification_date.date().isoformat()
            if isinstance(verification_date, datetime)
            else verification_date.isoformat()
        )
    elif verification_date is not None:
        verification_date = str(verification_date)

    base_kwargs: dict[str, Any] = {
        "competitor": str(competitor),
        "source_url": source_url,
        "verification_date": verification_date,
        "assumptions": assumptions,
    }

    # -- UNKNOWN path: nothing computed, nothing guessed --------------------
    if missing:
        assumptions.append(missing_inputs_note(missing))
        return CounterfactualEstimate(
            **base_kwargs,
            cost_low_usd=None,
            cost_central_usd=None,
            cost_high_usd=None,
            evidence=EvidenceLevel.UNKNOWN,
            methodology=(
                "Methodology v" + METHODOLOGY_VERSION + " | "
                + missing_inputs_note(missing)
                + " Formula not evaluated. "
                + FORMULA_STEPS[1]
            ),
            confidence=None,
        )

    # -- CALCULATED path -----------------------------------------------------
    tf_tokens = tf
    input_cost = Decimal(breakdown.input_tokens) * tf_tokens * in_rate / _ONE_MILLION
    output_cost = Decimal(breakdown.output_tokens) * tf_tokens * out_rate / _ONE_MILLION
    reasoning_cost = (
        Decimal(breakdown.reasoning_tokens) * tf_tokens * reasoning_rate / _ONE_MILLION
    )
    cache_credit = (
        Decimal(breakdown.cached_tokens) * tf_tokens * (in_rate - cache_rate) / _ONE_MILLION
        if cache_rate is not None and cache_rate < in_rate
        else Decimal("0")
    )
    subtotal = input_cost + output_cost + reasoning_cost - cache_credit + tool_cost + retry_cost
    central_decimal = subtotal * agent_factor

    low = _usd(min(central_decimal * low_factor, central_decimal))
    central = _usd(central_decimal)
    high = _usd(max(central_decimal * high_factor, central_decimal))

    confidence_raw = row.get("confidence")
    confidence = str(confidence_raw).strip().lower() if confidence_raw is not None else ""
    if confidence not in _ALLOWED_CONFIDENCE:
        confidence = str(defaults["confidence_if_unspecified"])
        assumptions.append(
            "Confidence: not supplied or invalid in the price row; defaulted to "
            "'low' rather than overstating certainty."
        )
    else:
        assumptions.append(
            "Confidence: '" + confidence + "' taken from the supplied price row."
        )

    method_summary = (
        "Methodology v"
        + METHODOLOGY_VERSION
        + " | "
        + FORMULA_STEPS[1]
        + " | "
        + FORMULA_STEPS[4]
        + " | Assumptions: "
        + " ".join(assumptions)
    )

    return CounterfactualEstimate(
        **base_kwargs,
        cost_low_usd=low,
        cost_central_usd=central,
        cost_high_usd=high,
        evidence=EvidenceLevel.CALCULATED_ESTIMATE,
        methodology=method_summary,
        confidence=confidence,  # type: ignore[arg-type]
    )


if __name__ == "__main__":  # pragma: no cover - inline demo
    from pprint import pprint

    print("--- UNKNOWN (no price row) ---")
    pprint(estimate_counterfactual(UsageBreakdown(input_tokens=1000), None, "example-vendor").model_dump())
    print("--- CALCULATED (supplied rates, not hardcoded here) ---")
    row = {
        "competitor": "example-vendor",
        "input_per_1m_usd": 3.0,
        "output_per_1m_usd": 15.0,
        "cache_read_per_1m_usd": 0.3,
        "confidence": "medium",
        "source_url": "https://example.invalid/official-pricing",
        "verification_date": "2026-01-01",
    }
    pprint(
        estimate_counterfactual(
            UsageBreakdown(
                input_tokens=1_000_000,
                output_tokens=100_000,
                cached_tokens=200_000,
                reasoning_tokens=10_000,
                tool_calls=2,
                retries=1,
            ),
            row,
            "example-vendor",
        ).model_dump()
    )
