"""Methodology constants and the report-embedded methodology block.

Standard-library only: this module must import standalone and must not import
any sibling service (it is imported *by* them).  Every default here is a
neutral, explicitly disclosed assumption -- no invented prices, overheads or
quality claims.
"""

from __future__ import annotations

from typing import Iterable

__all__ = [
    "METHODOLOGY_VERSION",
    "QUALITY_CAVEAT",
    "BAND_FACTORS",
    "ADJUSTMENT_DEFAULTS",
    "FORMULA_STEPS",
    "TRANSPARENCY_STATEMENT",
    "build_methodology",
    "missing_inputs_note",
]

METHODOLOGY_VERSION = "1.0"

#: Exact constant required by the contract (must not be reworded).
QUALITY_CAVEAT = "Equal tokens != equal quality"

#: LOW / CENTRAL / HIGH multipliers applied to the calculated central cost.
BAND_FACTORS: dict[str, float] = {"low": 0.8, "central": 1.0, "high": 1.3}

#: Neutral defaults. 0 tokens/call and 0 tokens/retry mean "no overhead
#: invented"; a caller/price row may supply a measured override.
ADJUSTMENT_DEFAULTS: dict[str, object] = {
    "tokenization_factor": 1.0,
    "band_factors": dict(BAND_FACTORS),
    "tool_call_overhead_tokens": 0,
    "retry_overhead_tokens": 0,
    "agent_overhead_factor": 1.0,
    "reasoning_tokens": "priced at output rate unless the price row supplies "
    "a numeric reasoning_per_1m_usd override",
    "cache_credit": "applied only when cache_read_per_1m_usd is a verified, "
    "non-null number; otherwise no credit is assumed",
    "confidence_if_unspecified": "low",
    "rounding": "USD rounded to 4 decimal places (ROUND_HALF_UP)",
}

FORMULA_STEPS: tuple[str, ...] = (
    "1. Normalise measured token counts (input, output, cached, reasoning, tool/retry overhead) from the usage breakdown.",
    "2. Compute central USD cost = input_tokens*input_rate/1e6 + output_tokens*output_rate/1e6 + reasoning_tokens*reasoning_rate/1e6 + tool_call_overhead + retry_overhead - cache_credit, where rates are USD per 1M tokens from the supplied price row.",
    "3. Cache credit = cached_tokens*(input_rate - verified_cache_read_rate)/1e6; omitted entirely when cache_read_per_1m_usd is NULL (never treated as zero or as a free credit).",
    "4. Multiply the subtotal by agent_overhead_factor (from measured usage) and tokenization_factor (default 1.0, caller-overridable).",
    "5. Apply band multipliers LOW=0.8, CENTRAL=1.0, HIGH=1.3 unless the price row explicitly supplies band factors; clamp so LOW <= CENTRAL <= HIGH.",
    "6. Round every USD figure to 4 decimal places. If a required rate is missing/NULL, all costs are None and evidence is UNKNOWN (never $0).",
    "7. Attach evidence level, source URL, verification date, confidence, all adjustments and the quality caveat to each estimate.",
)

TRANSPARENCY_STATEMENT = (
    "Evidence levels: MEASURED = observed in our own execution (tokens, latency, "
    "cost from registry pricing); VERIFIED_OFFICIAL = a competitor price or limit "
    "copied from an official source with a source URL and verification date; "
    "CALCULATED_ESTIMATE = arithmetic over measured usage and a verified price, "
    "published with methodology, assumptions and confidence; OBSERVED = "
    "empirically observed subscription behaviour flagged as non-official; "
    "UNKNOWN = no reliable data, shown as 'Unknown'/'Not available' and never as "
    "$0 or a guess. Observed limits are never presented as official limits. "
    "Caveat: " + QUALITY_CAVEAT + " -- token counts and prices compare cost, not "
    "output quality; a cheaper model is not thereby a lower-quality model, and "
    "an equal token count does not establish equal correctness."
)


def build_methodology() -> dict:
    """Return the methodology block stored on every efficiency report."""

    return {
        "version": METHODOLOGY_VERSION,
        "formula_steps": list(FORMULA_STEPS),
        "adjustment_defaults": {
            key: dict(value) if isinstance(value, dict) else value
            for key, value in ADJUSTMENT_DEFAULTS.items()
        },
        "quality_caveat": QUALITY_CAVEAT,
        "transparency_statement": TRANSPARENCY_STATEMENT,
    }


def missing_inputs_note(missing: Iterable[str]) -> str:
    """Human-readable UNKNOWN explanation naming every missing input."""

    names = [str(name) for name in missing]
    names = list(dict.fromkeys(names))  # stable, de-duplicated
    if not names:
        return "No cost computed: required inputs are unavailable."
    return (
        "No cost computed (evidence UNKNOWN). Missing or invalid input(s): "
        + ", ".join(names)
        + ". Null rates stay null; no value was substituted."
    )


if __name__ == "__main__":  # pragma: no cover - inline demo
    import json

    print(json.dumps(build_methodology(), indent=2)[:600], "...")
    print(missing_inputs_note(["input_per_1m_usd"]))
