"""Build an efficiency report from stored rows only (pure function, no DB).

The report mirrors the ``efficiency_reports`` columns.  Actual cost is the sum
of per-model measured token usage times *registry* pricing.  A model without a
registry price contributes ``None`` (Unknown), never ``0``.  Competitor prices
are only used for counterfactual estimates, never for the actual cost.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, Field

try:  # package import
    from .counterfactual import UsageBreakdown, estimate_counterfactual
    from .evidence import EvidenceLevel
    from .methodology import METHODOLOGY_VERSION, QUALITY_CAVEAT
    from .subscription_impact import estimate_allowance_impact
except ImportError:  # direct-file import
    from counterfactual import UsageBreakdown, estimate_counterfactual  # type: ignore
    from evidence import EvidenceLevel  # type: ignore
    from methodology import METHODOLOGY_VERSION, QUALITY_CAVEAT  # type: ignore
    from subscription_impact import estimate_allowance_impact  # type: ignore

__all__ = ["EfficiencyReport", "build_efficiency_report"]

_ONE_MILLION = Decimal("1000000")
_CENT = Decimal("0.0001")
_INPUT_KEYS = ("input_cost_per_1m", "input_per_1m_usd", "input_per_1m", "input_cost_per_million")
_OUTPUT_KEYS = ("output_cost_per_1m", "output_per_1m_usd", "output_per_1m", "output_cost_per_million")
_CACHE_KEYS = ("cached_cost_per_1m", "cache_read_per_1m_usd", "cache_read_per_1m")
_MODEL_KEYS = ("model_id", "model", "model_name", "name")
_PER_MODEL_KEYS = ("per_model", "usage_by_model", "models", "usage_records")


class EfficiencyReport(BaseModel):
    """Validated shape of an ``efficiency_reports`` row plus audit fields."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    execution_id: int | None = None
    actual_cost_usd: float | None = None
    actual_cost_evidence: EvidenceLevel = EvidenceLevel.UNKNOWN
    cost_breakdown_usd: dict[str, float | None] = Field(default_factory=dict)
    duration_s: float | None = None
    models_used: list[str] = Field(default_factory=list)
    agents_used: list[str] = Field(default_factory=list)
    validation_summary: dict[str, Any] = Field(default_factory=dict)
    counterfactuals: list[dict[str, Any]] = Field(default_factory=list)
    subscription_impacts: list[dict[str, Any]] = Field(default_factory=list)
    methodology_version: str = METHODOLOGY_VERSION
    quality_caveat: str = QUALITY_CAVEAT
    assumptions: list[str] = Field(default_factory=list)
    created_at: str | None = None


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


def _rows(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if isinstance(value, Mapping):
        return [dict(value)]
    if hasattr(value, "model_dump"):
        dumped = value.model_dump()
        return _rows(dumped)
    if isinstance(value, (list, tuple)):
        return [item for item in (_as_dict(v) for v in value) if item]
    return []


def _rate(row: Mapping[str, Any], keys: tuple[str, ...]) -> Decimal | None:
    for key in keys:
        if row.get(key) is None:
            continue
        try:
            dec = Decimal(str(row[key]))
        except (InvalidOperation, TypeError, ValueError):
            continue
        if dec.is_finite() and dec >= 0:
            return dec
    return None


def _count(row: Mapping[str, Any], *keys: str) -> int:
    for key in keys:
        if row.get(key) is None:
            continue
        try:
            dec = Decimal(str(row[key]))
        except (InvalidOperation, TypeError, ValueError):
            continue
        if dec.is_finite() and dec >= 0:
            return int(dec)
    return 0


def _model_label(row: Mapping[str, Any]) -> str:
    for key in _MODEL_KEYS:
        if row.get(key) is not None and str(row[key]).strip():
            return str(row[key])
    return "unknown-model"


def _is_competitor_price(row: Mapping[str, Any]) -> bool:
    return "competitor" in row or "model_match" in row


def _per_model_rows(usage_map: Mapping[str, Any], execution: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for container in (usage_map, execution):
        for key in _PER_MODEL_KEYS:
            rows.extend(_rows(container.get(key)))
    if rows:
        return rows
    aggregate = dict(usage_map)
    models_used = execution.get("models_used")
    if isinstance(models_used, (list, tuple)) and models_used:
        first = models_used[0]
        label = str(first) if isinstance(first, (str, int)) else _model_label(_as_dict(first))
        aggregate.setdefault("model", label)
    return [aggregate]


def _usd(value: Decimal) -> float:
    return float(value.quantize(_CENT, rounding=ROUND_HALF_UP))


def _safe_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _normalise_created_at(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def build_efficiency_report(
    execution_record: dict,
    usage: Any,
    price_rows: list,
    sub_rows: list,
    validation: dict,
) -> dict:
    """Assemble a deterministic report. ``price_rows`` and ``sub_rows`` are
    caller-supplied dict rows; no credentials, DB sessions or HTTP here.
    """

    execution = _as_dict(execution_record)
    usage_map = _as_dict(usage)
    registry_rows = [row for row in _rows(price_rows) if not _is_competitor_price(row)]
    competitor_rows = [row for row in _rows(price_rows) if _is_competitor_price(row)]
    assumptions: list[str] = []

    # -- actual cost: per-model usage x registry pricing --------------------
    per_model = _per_model_rows(usage_map, execution)
    breakdown: dict[str, float | None] = {}
    missing_models: list[str] = []
    for row in per_model:
        model = _model_label(row)
        matched = next(
            (price for price in registry_rows if _model_label(price) == model), None
        )
        sole_fallback = False
        if matched is None and len(registry_rows) == 1 and model == "unknown-model":
            matched = registry_rows[0]
            sole_fallback = True
        if matched is None:
            missing_models.append(model)
            breakdown[model] = None
            continue
        in_rate = _rate(matched, _INPUT_KEYS)
        out_rate = _rate(matched, _OUTPUT_KEYS)
        cache_rate = _rate(matched, _CACHE_KEYS)
        currency = matched.get("currency", "USD")
        if in_rate is None or out_rate is None or (
            isinstance(currency, str) and currency.strip().upper() != "USD"
        ):
            missing_models.append(model)
            breakdown[model] = None
            assumptions.append(
                "Actual cost for model '"
                + model
                + "' is Unknown: registry price row lacks a usable USD "
                + "input/output rate (NULL rates stay NULL, never 0)."
            )
            continue
        if sole_fallback:
            assumptions.append(
                "Aggregate usage had no model label; used the sole registry price row."
            )
        cached = _count(row, "cached_tokens", "tokens_cached")
        reasoning = _count(row, "reasoning_tokens")
        if cache_rate is None:
            if cached:
                assumptions.append(
                    "For model '"
                    + model
                    + "', cached tokens were charged at the input rate because "
                    + "cached_cost_per_1m is NULL."
                )
            cache_rate = in_rate
        if reasoning:
            assumptions.append(
                "For model '"
                + model
                + "', reasoning tokens were charged at the registry output rate "
                + "(no separate registry reasoning rate was supplied)."
            )
        total = (
            Decimal(_count(row, "input_tokens", "tokens_in")) * in_rate
            + Decimal(_count(row, "output_tokens", "tokens_out")) * out_rate
            + Decimal(cached) * cache_rate
            + Decimal(reasoning) * out_rate
        ) / _ONE_MILLION
        breakdown[model] = _usd(total)

    # If the caller supplied no registry pricing at all, a stored MEASURED total
    # from the execution/usage tracker is more accurate than "Unknown".  This
    # fallback never applies when pricing *was* supplied but is incomplete.
    if missing_models and not registry_rows:
        measured_total = execution.get("total_cost")
        if measured_total is None:
            estimates = [
                row.get("cost_estimate")
                for row in per_model
                if row.get("cost_estimate") is not None
            ]
            measured_total = sum(estimates) if estimates else None
        if measured_total is not None:
            try:
                actual_cost = _usd(Decimal(str(measured_total)))
            except (InvalidOperation, TypeError, ValueError):
                actual_cost = None
            if actual_cost is not None:
                actual_evidence = EvidenceLevel.MEASURED
                assumptions.append(
                    "Registry pricing was not supplied; actual cost uses the "
                    "MEASURED total recorded by the usage tracker (no price guessed)."
                )
                missing_models = []

    if missing_models:
        for model in missing_models:
            if not any("Actual cost for model '" + model + "'" in line for line in assumptions):
                assumptions.append(
                    "Actual cost for model '"
                    + model
                    + "' is Unknown: no matching registry price row "
                    + "(missing price is not treated as free)."
                )
        actual_cost: float | None = None
        actual_evidence = EvidenceLevel.UNKNOWN
    else:
        actual_cost = _usd(sum(Decimal(str(v)) for v in breakdown.values()))
        actual_evidence = EvidenceLevel.MEASURED

    duration_raw = execution.get("duration_s")
    if duration_raw is None:
        duration_raw = usage_map.get("duration_s")
    try:
        duration = round(float(duration_raw), 4) if duration_raw is not None else None
    except (TypeError, ValueError):
        duration = None

    def _names(value: Any) -> list[str]:
        if isinstance(value, (str, int)):
            return [str(value)]
        if isinstance(value, (list, tuple, set)) and all(
            isinstance(item, (str, int)) for item in value
        ):
            return sorted({str(item) for item in value})
        return sorted({_model_label(item) for item in _rows(value)})

    models_used = _names(execution.get("models_used")) or sorted(breakdown)
    agents_used = _names(execution.get("agents_used"))

    validation_summary = _as_dict(validation)
    validation_summary.setdefault("passed", None)
    validation_summary.setdefault("failures", [])
    validation_summary.setdefault("suggested_action", None)
    validation_summary.setdefault("details", {})

    # Aggregate usage keeps downstream strict models from seeing per-model
    # container keys; counterfactuals compare the whole execution's usage.
    def _total(*keys: str) -> int:
        return sum(_count(row, *keys) for row in per_model)

    aggregate_usage = UsageBreakdown(
        input_tokens=_total("input_tokens", "tokens_in"),
        output_tokens=_total("output_tokens", "tokens_out"),
        cached_tokens=_total("cached_tokens", "tokens_cached"),
        reasoning_tokens=_total("reasoning_tokens"),
        tool_calls=_total("tool_calls"),
        retries=_total("retries"),
        agent_overhead_factor=_safe_float(
            usage_map.get("agent_overhead_factor"), 1.0
        ),
        duration_s=_safe_float(duration_raw, 0.0),
    )

    # -- counterfactuals: competitor rows only, never used for actual cost --
    counterfactuals: list[dict[str, Any]] = []
    for row in sorted(competitor_rows, key=lambda r: (str(r.get("competitor", "")), str(r.get("model_match", "")))):
        competitor = str(row.get("competitor") or "other")
        if not row.get("competitor"):
            assumptions.append(
                "Counterfactual row had no 'competitor' label; recorded as 'other'."
            )
        estimate = estimate_counterfactual(
            aggregate_usage, price_row=row, competitor=competitor
        )
        counterfactuals.append(estimate.model_dump(mode="json"))

    # -- subscription impacts ----------------------------------------------
    impacts: list[dict[str, Any]] = []
    for row in sorted(
        _rows(sub_rows),
        key=lambda r: (str(r.get("competitor", "")), str(r.get("plan_name", ""))),
    ):
        result = estimate_allowance_impact(aggregate_usage, row)
        impacts.append(result.model.model_dump(mode="json"))

    report = EfficiencyReport(
        execution_id=int(execution["id"]) if execution.get("id") is not None else None,
        actual_cost_usd=actual_cost,
        actual_cost_evidence=actual_evidence,
        cost_breakdown_usd=breakdown,
        duration_s=duration,
        models_used=models_used,
        agents_used=agents_used,
        validation_summary=validation_summary,
        counterfactuals=counterfactuals,
        subscription_impacts=impacts,
        methodology_version=METHODOLOGY_VERSION,
        quality_caveat=QUALITY_CAVEAT,
        assumptions=assumptions,
        created_at=_normalise_created_at(execution.get("created_at")),
    )
    return report.model_dump(mode="json")


if __name__ == "__main__":  # pragma: no cover - inline demo
    from pprint import pprint

    execution = {"id": 7, "duration_s": 12.5, "models_used": ["ours-model"]}
    usage = {"input_tokens": 1_000_000, "output_tokens": 100_000, "cached_tokens": 0}
    print("--- UNKNOWN path (missing registry price for used model) ---")
    pprint(build_efficiency_report(execution, usage, [], [], {"passed": True}))
    print("--- CALCULATED path (registry price supplied, competitor separate) ---")
    pprint(
        build_efficiency_report(
            execution,
            usage,
            [
                {"model_id": "ours-model", "input_cost_per_1m": 2.0, "output_cost_per_1m": 8.0, "currency": "USD"},
                {"competitor": "example-vendor", "input_per_1m_usd": 3.0, "output_per_1m_usd": 15.0},
            ],
            [],
            {"passed": True, "failures": []},
        )
    )
