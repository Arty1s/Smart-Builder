"""Cost & performance intelligence: pure, auditable calculation services.

Importing this package (or any single module in it) requires no DB, network or
API context.  All prices originate in caller-supplied rows; missing data stays
``UNKNOWN`` and is never turned into ``$0``.

Example (UNKNOWN then CALCULATED)::

    from app.services.intelligence import UsageBreakdown, estimate_counterfactual
    usage = UsageBreakdown(input_tokens=1000, output_tokens=100)
    assert estimate_counterfactual(usage, None, "example-vendor").cost_central_usd is None
    row = {"input_per_1m_usd": 1.0, "output_per_1m_usd": 2.0}
    assert estimate_counterfactual(usage, row, "example-vendor").cost_central_usd is not None
        # Rates above are illustrative caller inputs, never a real vendor price.
"""

from __future__ import annotations

try:  # normal package import
    from .benchmark_compare import BenchmarkModelResult, run_comparative_benchmark
    from .counterfactual import (
        CounterfactualEstimate,
        UsageBreakdown,
        estimate_counterfactual,
    )
    from .evidence import (
        EVIDENCE_LABELS,
        UNKNOWN_LABEL,
        EvidenceLevel,
        coerce_evidence_level,
        display_or_unknown,
        evidence_label,
        is_official,
        is_quantitative,
        label,
        label_for,
    )
    from .methodology import (
        ADJUSTMENT_DEFAULTS,
        BAND_FACTORS,
        FORMULA_STEPS,
        METHODOLOGY_VERSION,
        QUALITY_CAVEAT,
        TRANSPARENCY_STATEMENT,
        build_methodology,
        missing_inputs_note,
    )
    from .report_builder import EfficiencyReport, build_efficiency_report
    from .subscription_impact import (
        AllowanceImpact,
        AllowanceImpactModel,
        estimate_allowance_impact,
    )
except ImportError:  # direct-file execution: python .../intelligence/__init__.py
    from benchmark_compare import BenchmarkModelResult, run_comparative_benchmark  # type: ignore
    from counterfactual import (  # type: ignore
        CounterfactualEstimate,
        UsageBreakdown,
        estimate_counterfactual,
    )
    from evidence import (  # type: ignore
        EVIDENCE_LABELS,
        UNKNOWN_LABEL,
        EvidenceLevel,
        coerce_evidence_level,
        display_or_unknown,
        evidence_label,
        is_official,
        is_quantitative,
        label,
        label_for,
    )
    from methodology import (  # type: ignore
        ADJUSTMENT_DEFAULTS,
        BAND_FACTORS,
        FORMULA_STEPS,
        METHODOLOGY_VERSION,
        QUALITY_CAVEAT,
        TRANSPARENCY_STATEMENT,
        build_methodology,
        missing_inputs_note,
    )
    from report_builder import EfficiencyReport, build_efficiency_report  # type: ignore
    from subscription_impact import (  # type: ignore
        AllowanceImpact,
        AllowanceImpactModel,
        estimate_allowance_impact,
    )

__all__ = [
    "EvidenceLevel",
    "EVIDENCE_LABELS",
    "UNKNOWN_LABEL",
    "coerce_evidence_level",
    "label_for",
    "evidence_label",
    "label",
    "display_or_unknown",
    "is_official",
    "is_quantitative",
    "METHODOLOGY_VERSION",
    "QUALITY_CAVEAT",
    "BAND_FACTORS",
    "ADJUSTMENT_DEFAULTS",
    "FORMULA_STEPS",
    "TRANSPARENCY_STATEMENT",
    "build_methodology",
    "missing_inputs_note",
    "UsageBreakdown",
    "CounterfactualEstimate",
    "estimate_counterfactual",
    "AllowanceImpact",
    "AllowanceImpactModel",
    "estimate_allowance_impact",
    "EfficiencyReport",
    "build_efficiency_report",
    "BenchmarkModelResult",
    "run_comparative_benchmark",
]


if __name__ == "__main__":  # pragma: no cover - inline demo
    from pprint import pprint

    demo_usage = UsageBreakdown(input_tokens=1_000_000, output_tokens=100_000)
    print("UNKNOWN path:", estimate_counterfactual(demo_usage, None, "example-vendor").evidence.value)
    estimated = estimate_counterfactual(
        demo_usage,
        {
            "input_per_1m_usd": 1.0,
            "output_per_1m_usd": 2.0,
            "confidence": "low",
        },  # illustrative caller-supplied rates, not a real vendor price
        "example-vendor",
    )
    print("CALCULATED path:", estimated.evidence.value, "central USD:", estimated.cost_central_usd)
    print("Subscription UNKNOWN:", dict(estimate_allowance_impact(demo_usage, None))["evidence"])
    pprint(build_methodology()["adjustment_defaults"])
