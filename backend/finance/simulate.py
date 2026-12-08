"""Margin simulator over usage patterns.

UNVALIDATED BUSINESS ASSUMPTIONS
--------------------------------
Every monetary figure in this module (subscription prices, per-token routing
costs) is an UNVALIDATED BUSINESS ASSUMPTION used for planning only. They are
NOT verified market prices. See ``PRICING_ASSUMPTIONS.md``.

The simulator is a pure function: :func:`simulate_margin` takes data and returns
a dict. The CLI (``python -m finance.simulate`` / ``python finance/simulate.py``)
prints a gross-margin table and the worst case.
"""

from __future__ import annotations

import os
from typing import Any, Mapping, Sequence

# UNVALIDATED BUSINESS ASSUMPTION — subscription prices (EUR/month).
_DEFAULT_TIER_PRICE_EUR = {
    "BASIC": float(os.getenv("SKEPT_BASIC_EUR", "9.99")),
    "PRO": float(os.getenv("SKEPT_PRO_EUR", "19.99")),
    "ULTRA": float(os.getenv("SKEPT_ULTRA_EUR", "39.99")),
}

# UNVALIDATED BUSINESS ASSUMPTION — per-token routing costs (EUR per 1k tokens).
_DEFAULT_ROUTING_COST_PER_1K_EUR = {
    "economy": (0.0004, 0.0012),
    "balanced": (0.0008, 0.0024),
    "quality": (0.0016, 0.0048),
}

# (requests_per_month, avg_input_tokens, avg_output_tokens)
_DEFAULT_PATTERNS = {
    "light": (30, 400, 150),
    "median": (150, 900, 400),
    "heavy": (800, 1800, 900),
    "abusive": (5000, 3000, 1500),
}

_DEFAULT_PATTERN_TIER = {
    "light": "BASIC",
    "median": "PRO",
    "heavy": "ULTRA",
    "abusive": "ULTRA",
}

UNVALIDATED = True


def _as_pattern(value: Any) -> tuple[int, int, int]:
    if isinstance(value, (tuple, list)):
        return (int(value[0]), int(value[1]), int(value[2]))
    if isinstance(value, Mapping):
        return (
            int(value.get("requests", value.get("requests_per_month", 0))),
            int(value.get("input_tokens", value.get("avg_input_tokens", 0))),
            int(value.get("output_tokens", value.get("avg_output_tokens", 0))),
        )
    raise TypeError(f"Unsupported pattern spec: {value!r}")


def _as_route(value: Any) -> tuple[float, float]:
    if isinstance(value, (tuple, list)):
        return (float(value[0]), float(value[1]))
    if isinstance(value, Mapping):
        return (
            float(value.get("input_per_1k", value.get("input", 0.0))),
            float(value.get("output_per_1k", value.get("output", 0.0))),
        )
    raise TypeError(f"Unsupported routing cost spec: {value!r}")


def simulate_margin(
    patterns: Any = None,
    routing_mix: Any = None,
    tier_prices: Any = None,
    pattern_tier: Any = None,
) -> dict[str, Any]:
    """Pure function: returns a margin simulation result dict.

    Result shape::

        {
          "assumptions": {...},
          "rows": [ {pattern, route, requests, input_tokens, output_tokens,
                     cost_eur, revenue_eur, margin_eur, margin_pct}, ... ],
          "worst_case": {...row...},
          "totals": {"revenue_eur", "cost_eur", "margin_eur"},
        }
    """
    patterns = patterns if patterns is not None else _DEFAULT_PATTERNS
    routing_mix = routing_mix if routing_mix is not None else _DEFAULT_ROUTING_COST_PER_1K_EUR
    tier_prices = tier_prices if tier_prices is not None else _DEFAULT_TIER_PRICE_EUR
    pattern_tier = pattern_tier if pattern_tier is not None else _DEFAULT_PATTERN_TIER

    rows: list[dict[str, Any]] = []
    for pname, pspec in patterns.items():
        requests, tin, tout = _as_pattern(pspec)
        tier = (pattern_tier.get(pname) if isinstance(pattern_tier, Mapping) else None) or "BASIC"
        revenue = float((tier_prices.get(tier) if isinstance(tier_prices, Mapping) else None) or 0.0)
        for rname, rspec in routing_mix.items():
            ic, oc = _as_route(rspec)
            cost = requests * (tin / 1000.0 * ic + tout / 1000.0 * oc)
            margin = revenue - cost
            margin_pct = (margin / revenue * 100.0) if revenue else 0.0
            rows.append(
                {
                    "pattern": str(pname),
                    "route": str(rname),
                    "tier": str(tier),
                    "requests": int(requests),
                    "input_tokens": int(tin),
                    "output_tokens": int(tout),
                    "cost_eur": float(cost),
                    "revenue_eur": float(revenue),
                    "margin_eur": float(margin),
                    "margin_pct": float(margin_pct),
                }
            )

    if rows:
        worst = min(rows, key=lambda r: r["margin_eur"])
    else:
        worst = {}

    # Aggregate across patterns once (using first routing mix) for a headline.
    total_revenue = 0.0
    total_cost = 0.0
    seen_patterns: set[str] = set()
    for row in rows:
        if row["pattern"] in seen_patterns:
            continue
        # Use the balanced route if available else first route for that pattern.
        matching = [r for r in rows if r["pattern"] == row["pattern"] and r["route"] == "balanced"]
        pick = matching[0] if matching else row
        total_revenue += pick["revenue_eur"]
        total_cost += pick["cost_eur"]
        seen_patterns.add(row["pattern"])

    return {
        "assumptions": {
            "unvalidated": True,
            "currency": "EUR",
            "tier_prices_eur": dict(tier_prices) if isinstance(tier_prices, Mapping) else tier_prices,
            "routing_cost_per_1k_eur": {
                k: (list(v) if isinstance(v, (tuple, list)) else v)
                for k, v in (routing_mix.items() if isinstance(routing_mix, Mapping) else [])
            },
            "note": "UNVALIDATED BUSINESS ASSUMPTIONS - not verified market prices.",
        },
        "rows": rows,
        "worst_case": worst,
        "totals": {
            "revenue_eur": float(total_revenue),
            "cost_eur": float(total_cost),
            "margin_eur": float(total_revenue - total_cost),
        },
    }


def format_table(result: Mapping[str, Any]) -> str:
    rows = result.get("rows") or []
    lines = []
    header = (
        f"{'pattern':10} {'route':10} {'tier':7} {'reqs':>7} "
        f"{'cost_eur':>10} {'rev_eur':>10} {'margin_eur':>11} {'margin_%':>9}"
    )
    lines.append(header)
    lines.append("-" * len(header))
    for row in rows:
        lines.append(
            f"{row['pattern']:10} {row['route']:10} {row['tier']:7} {row['requests']:>7} "
            f"{row['cost_eur']:>10.2f} {row['revenue_eur']:>10.2f} "
            f"{row['margin_eur']:>11.2f} {row['margin_pct']:>8.1f}%"
        )
    worst = result.get("worst_case") or {}
    if worst:
        lines.append("")
        lines.append(
            "WORST CASE: pattern=%s route=%s margin_eur=%.2f (cost=%.2f, revenue=%.2f)"
            % (worst.get("pattern"), worst.get("route"), worst.get("margin_eur", 0.0),
               worst.get("cost_eur", 0.0), worst.get("revenue_eur", 0.0))
        )
    totals = result.get("totals") or {}
    lines.append(
        "TOTALS (balanced route): revenue=%.2f cost=%.2f margin=%.2f"
        % (totals.get("revenue_eur", 0.0), totals.get("cost_eur", 0.0), totals.get("margin_eur", 0.0))
    )
    lines.append("NOTE: all EUR figures are UNVALIDATED BUSINESS ASSUMPTIONS.")
    return "\n".join(lines)


def simulate(*args: Any, **kwargs: Any) -> dict[str, Any]:
    return simulate_margin(*args, **kwargs)


def run() -> dict[str, Any]:
    return simulate_margin()


def main() -> None:
    result = simulate_margin()
    print(format_table(result))


if __name__ == "__main__":
    main()


__all__ = [
    "simulate_margin",
    "simulate",
    "run",
    "format_table",
    "main",
    "UNVALIDATED",
]
