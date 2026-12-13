"""Append-only model feedback store and honest aggregate statistics.

``model_outcomes`` is created by migration ``0010_model_intelligence``.  Since
the application schema is also built directly from ``Base.metadata`` in some
environments (notably the test suite), the table is defined here as a Core
``Table`` and created idempotently on first use -- the same rows and columns as
the migration, so both paths agree.

Provider errors are never counted as model quality failures: they are excluded
from ``success_rate``/``decayed_success`` and tracked separately as
``availability`` (and ``provider_error_rate``).

Bias controls (Phase 2, P0.8)
-----------------------------
* ``success_rate`` is reported together with a Wilson 95% interval so a small
  sample is not treated as a precise point estimate.
* Complexity strata are stored *inside the existing ``domain`` column* using
  the convention ``"<domain>@<complexity>"`` where complexity is one of
  ``simple``, ``medium``, ``complex``.  No Alembic revision is owned here, so
  no new column is introduced.  :func:`parse_domain` splits the convention and
  :func:`model_stats` accepts ``complexity=`` for stratified aggregates.
* :func:`drift_flag` compares the most recent 20 quality observations with the
  preceding 20 (each window needs n >= 10) and flags an absolute success-rate
  delta > 0.15.
* :func:`exploration_slots` returns at most one *already-authorized* low-traffic
  model.  It performs no reservation, charge, or spend increase; the caller's
  normal budget check still applies.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from sqlalchemy import Boolean, Column, DateTime, Float, Index, Integer, MetaData, String, Table, select

try:  # package import (normal application path)
    from .. import models as _models
except ImportError:  # pragma: no cover - direct-file import in unit tests
    import models as _models  # type: ignore

__all__ = [
    "model_outcomes",
    "record_outcome",
    "record_quality_feedback",
    "model_stats",
    "satisfaction_stats",
    "quality_history",
    "quality_history_for_models",
    "user_affinity",
    "recompute_aggregates",
    "parse_domain",
    "wilson_interval",
    "drift_flag",
    "exploration_slots",
    "COMPLEXITIES",
]

HALF_LIFE_DAYS = 30.0
CONFIDENCE_SAMPLES = 30
#: Two-sided 95% normal quantile. Kept explicit so the interval is auditable.
WILSON_Z = 1.959963984540054
COMPLEXITIES: tuple[str, ...] = ("simple", "medium", "complex")
DRIFT_WINDOW = 20
DRIFT_MIN_N = 10
DRIFT_DELTA = 0.15
LOW_TRAFFIC_N = 10

try:  # share Base.metadata so the normal create_all/drop_all lifecycle clears rows
    from ..models import Base as _Base

    _metadata = _Base.metadata
except ImportError:  # pragma: no cover - direct-file import in unit tests
    _metadata = MetaData()

model_outcomes = Table(
    "model_outcomes",
    _metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("model_id", Integer, nullable=False),
    Column("execution_id", Integer, nullable=True),
    Column("domain", String(128), nullable=True),
    Column("success", Boolean, nullable=False),
    Column("validation_status", String(64), nullable=True),
    Column("cost", Float, nullable=True),
    Column("latency_ms", Integer, nullable=True),
    Column("retries", Integer, nullable=False, default=0),
    Column("provider_error", Boolean, nullable=False, default=False),
    Column("outcome_kind", String(32), nullable=True),
    Column("user_rating", Integer, nullable=True),
    Column("accepted", Boolean, nullable=True),
    Column("regenerated", Boolean, nullable=False, default=False),
    Column("corrected", Boolean, nullable=False, default=False),
    Column("created_at", DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)),
    Index("ix_model_outcomes_model_id", "model_id"),
    Index("ix_model_outcomes_domain", "domain"),
    Index("ix_model_outcomes_created_at", "created_at"),
    extend_existing=True,
)


def _ensure_table(db: Any) -> None:
    bind = db.get_bind() if hasattr(db, "get_bind") else getattr(db, "bind", None)
    if bind is not None:
        model_outcomes.create(bind=bind, checkfirst=True)


def _to_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _aware(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    return None


def _percentile(values: list[float], percent: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(percent / 100.0 * len(ordered)) - 1))
    return float(ordered[index])


def parse_domain(domain: Any) -> tuple[str | None, str | None]:
    """Split ``"<domain>@<complexity>"`` into ``(domain, complexity)``.

    Unknown suffixes are kept as part of the domain so the convention is fully
    backward compatible with the historical flat domain strings.
    """
    if domain is None:
        return None, None
    text = str(domain)
    base, separator, suffix = text.rpartition("@")
    if separator and suffix.strip().lower() in COMPLEXITIES:
        return base, suffix.strip().lower()
    return text, None


def wilson_interval(
    successes: int, n: int, *, z: float = WILSON_Z
) -> tuple[float, float] | None:
    """Two-sided Wilson score interval for a binomial success rate.

    Returns ``None`` for an empty sample.  Known checks: (5/10) ->
    (0.236593, 0.763407); (50/100) -> (0.403832, 0.596168).
    """
    count = int(n)
    hits = int(successes)
    if count <= 0:
        return None
    hits = max(0, min(count, hits))
    proportion = hits / count
    denominator = 1.0 + z * z / count
    center = (proportion + z * z / (2.0 * count)) / denominator
    half = (
        z
        / denominator
        * math.sqrt(
            proportion * (1.0 - proportion) / count + z * z / (4.0 * count * count)
        )
    )
    return max(0.0, center - half), min(1.0, center + half)


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #


def record_outcome(
    db: Any,
    *,
    execution_id: Any,
    model_id: int,
    domain: str,
    success: bool,
    cost: float | None,
    latency_ms: int | None,
    retries: int = 0,
    validation_status: str | None = None,
    provider_error: bool = False,
    complexity: str | None = None,
) -> None:
    """Append one observed outcome; the prior rows are never modified.

    ``complexity`` (simple|medium|complex) is persisted as a ``domain`` suffix
    -- ``"coding@complex"`` -- because this task owns no Alembic revision and
    ``model_outcomes`` has no complexity column.  Unknown values are ignored.
    """
    _ensure_table(db)
    stored_domain = str(domain) if domain is not None else None
    normalized_complexity = str(complexity).strip().lower() if complexity else None
    if stored_domain is not None and normalized_complexity in COMPLEXITIES:
        stored_domain = f"{stored_domain}@{normalized_complexity}"
    db.execute(
        model_outcomes.insert().values(
            model_id=_to_int(model_id),
            execution_id=_to_int(execution_id),
            domain=stored_domain,
            success=bool(success),
            validation_status=validation_status,
            cost=_to_float(cost),
            latency_ms=_to_int(latency_ms),
            retries=_to_int(retries) or 0,
            provider_error=bool(provider_error),
            created_at=datetime.now(timezone.utc),
        )
    )
    db.commit()


def record_quality_feedback(
    db: Any,
    *,
    execution_id: Any,
    model_id: int,
    domain: Any = None,
    outcome_kind: str,
    success: bool,
    user_rating: int | None = None,
    accepted: bool | None = None,
    regenerated: bool = False,
    corrected: bool = False,
    cost: float | None = None,
    latency_ms: int | None = None,
) -> None:
    """Append one quality/user-feedback outcome row (never updates prior rows)."""
    _ensure_table(db)
    stored_domain = str(domain) if domain is not None else None
    kind = str(outcome_kind).strip().lower() if outcome_kind is not None else None
    db.execute(
        model_outcomes.insert().values(
            model_id=_to_int(model_id),
            execution_id=_to_int(execution_id),
            domain=stored_domain,
            success=bool(success),
            validation_status=None,
            cost=_to_float(cost),
            latency_ms=_to_int(latency_ms),
            retries=0,
            provider_error=False,
            outcome_kind=kind,
            user_rating=_to_int(user_rating),
            accepted=None if accepted is None else bool(accepted),
            regenerated=bool(regenerated),
            corrected=bool(corrected),
            created_at=datetime.now(timezone.utc),
        )
    )
    db.commit()


def satisfaction_stats(
    db: Any, model_id: int, organization_id: Any = None
) -> dict[str, Any]:
    """Aggregate user-satisfaction signals independently of routing reliability.

    ``organization_id`` (V4-005): when given, only outcomes whose execution
    belongs to that organization are counted — cross-tenant aggregates are
    never leaked through this endpoint.
    """
    _ensure_table(db)
    statement = select(model_outcomes).where(model_outcomes.c.model_id == _to_int(model_id))
    rows = [dict(row) for row in db.execute(statement).mappings().all()]
    if organization_id is not None:
        org_exec_ids: set[int] = set()
        try:
            from sqlalchemy import text as _sa_text

            for _r in db.execute(
                _sa_text("SELECT id FROM executions WHERE organization_id=:org"),
                {"org": organization_id},
            ).all():
                try:
                    org_exec_ids.add(int(_r[0]))
                except Exception:
                    pass
        except Exception:
            org_exec_ids = set()
        rows = [row for row in rows if row.get("execution_id") in org_exec_ids]

    rating_rows = [
        row for row in rows if row.get("outcome_kind") == "user" and row.get("user_rating") is not None
    ]
    n_ratings = len(rating_rows)
    mean_rating = (
        sum(int(row["user_rating"]) for row in rating_rows) / n_ratings
        if n_ratings
        else None
    )

    acceptance_rows = [row for row in rows if row.get("outcome_kind") == "acceptance"]
    accepted_count = sum(1 for row in acceptance_rows if row.get("accepted") is True)
    rejected_count = sum(1 for row in acceptance_rows if row.get("accepted") is False)
    acceptance_denom = accepted_count + rejected_count
    acceptance_rate = accepted_count / acceptance_denom if acceptance_denom > 0 else None

    total = len(rows)
    regeneration_count = sum(1 for row in rows if bool(row.get("regenerated")))
    correction_count = sum(1 for row in rows if bool(row.get("corrected")))
    regeneration_rate = regeneration_count / total if total > 0 else None
    correction_rate = correction_count / total if total > 0 else None

    return {
        "n_ratings": n_ratings,
        "mean_rating": mean_rating,
        "acceptance_rate": acceptance_rate,
        "regeneration_rate": regeneration_rate,
        "correction_rate": correction_rate,
        "n_outcomes": total,
    }


# --------------------------------------------------------------------------- #
# Learning-grade quality history (P1): evidence that may influence routing
# --------------------------------------------------------------------------- #
#: Kind weights for quality evidence.  Validation outcomes are the strongest
#: signal; a bare API execution the weakest.  Regeneration/correction alone
#: contributes NOTHING (a user asking for a variant is not a quality verdict).
_QUALITY_KIND_WEIGHTS = {
    "validation": 2.0,
    "task": 1.0,
    "execution": 0.5,
    "acceptance": 1.5,
    "user": 1.0,
}
QUALITY_PRIOR = 0.55
QUALITY_PRIOR_WEIGHT = 2.0
QUALITY_CONFIDENCE_SCALE = 3.0


def _org_execution_ids(db: Any, organization_id: Any) -> set[int]:
    ids: set[int] = set()
    try:
        from sqlalchemy import text as _sa_text

        for _r in db.execute(
            _sa_text("SELECT id FROM executions WHERE organization_id=:org"),
            {"org": organization_id},
        ).all():
            try:
                ids.add(int(_r[0]))
            except Exception:
                pass
    except Exception:
        pass
    return ids


def _quality_events(
    rows: list[dict[str, Any]],
) -> list[tuple[float, float, dict[str, Any]]]:
    """(value 0..1, decayed weight, row) for each usable quality evidence row."""
    now = datetime.now(timezone.utc)
    events: list[tuple[float, float, dict[str, Any]]] = []
    for row in rows:
        if bool(row.get("provider_error")):
            continue  # provider failures never lower semantic quality (P1)
        kind = row.get("outcome_kind") or "execution"
        if kind == "validation":
            if row.get("success") is None:
                continue
            value = 1.0 if bool(row.get("success")) else 0.0
        elif kind == "acceptance":
            if row.get("accepted") is None:
                continue
            value = 1.0 if bool(row.get("accepted")) else 0.0
        elif kind == "user":
            rating = row.get("user_rating")
            if rating is None:
                continue  # regeneration/correction-only rows: no verdict
            value = max(0.0, min(1.0, float(rating) / 5.0))
        elif kind in ("task", "execution"):
            if row.get("success") is None:
                continue
            value = 1.0 if bool(row.get("success")) else 0.0
        else:
            continue
        base_weight = _QUALITY_KIND_WEIGHTS.get(str(kind), 0.5)
        moment = _aware(row.get("created_at"))
        age_days = max(0.0, (now - moment).total_seconds() / 86400.0) if moment else 0.0
        weight = base_weight * (0.5 ** (age_days / HALF_LIFE_DAYS))
        events.append((value, weight, row))
    return events


def quality_history(
    db: Any,
    model_id: int,
    domain: str | None = None,
    complexity: str | None = None,
    organization_id: Any = None,
) -> dict[str, Any]:
    """Confidence-aware, decayed quality history for routing decisions.

    Returns shrunk ``quality_score`` (prior ``0.55`` when no evidence),
    ``raw_score`` (None without evidence), ``confidence`` in 0..1,
    ``n_evidence``, per-kind counts, and ``last_at``.  Provider errors are
    always excluded; regeneration/correction alone never counts.
    """
    _ensure_table(db)
    statement = select(model_outcomes).where(model_outcomes.c.model_id == _to_int(model_id))
    raw_rows = [dict(row) for row in db.execute(statement).mappings().all()]
    if organization_id is not None:
        org_execs = _org_execution_ids(db, organization_id)
        raw_rows = [r for r in raw_rows if r.get("execution_id") in org_execs]
    wanted_domain = str(domain) if domain is not None else None
    wanted_complexity = str(complexity).strip().lower() if complexity is not None else None
    if wanted_complexity is not None and wanted_complexity not in COMPLEXITIES:
        wanted_complexity = None
    rows: list[dict[str, Any]] = []
    for row in raw_rows:
        row_domain, row_complexity = parse_domain(row.get("domain"))
        if wanted_domain is not None and row_domain != wanted_domain:
            continue
        if wanted_complexity is not None and row_complexity != wanted_complexity:
            continue
        rows.append(row)

    events = _quality_events(rows)
    weight_sum = sum(w for _, w, _ in events)
    raw_score = (
        sum(v * w for v, w, _ in events) / weight_sum if weight_sum > 0 else None
    )
    quality_score = (weight_sum * (raw_score or 0.0) + QUALITY_PRIOR_WEIGHT * QUALITY_PRIOR) / (
        weight_sum + QUALITY_PRIOR_WEIGHT
    )
    confidence = weight_sum / (weight_sum + QUALITY_CONFIDENCE_SCALE) if weight_sum > 0 else 0.0
    by_kind: dict[str, int] = {}
    for _, _, row in events:
        k = str(row.get("outcome_kind") or "execution")
        by_kind[k] = by_kind.get(k, 0) + 1
    moments = [_aware(r.get("created_at")) for _, _, r in events]
    moments = [m for m in moments if m is not None]
    return {
        "model_id": _to_int(model_id),
        "domain": wanted_domain,
        "complexity": wanted_complexity,
        "quality_score": quality_score,
        "raw_score": raw_score,
        "confidence": confidence,
        "n_evidence": len(events),
        "n_by_kind": by_kind,
        "last_at": max(moments).isoformat() if moments else None,
    }


def user_affinity(db: Any, user_id: Any, model_id: int) -> dict[str, Any]:
    """This user's own acceptance/rating affinity for one model (P1).

    Only the caller's own outcomes count (executions.user_id match), so one
    tenant/user cannot manipulate another's preferences.  ``affinity`` is
    None with fewer than 2 events — no preference is inferred from a single
    interaction.
    """
    _ensure_table(db)
    statement = select(model_outcomes).where(model_outcomes.c.model_id == _to_int(model_id))
    rows = [dict(row) for row in db.execute(statement).mappings().all()]
    user_execs: set[int] = set()
    try:
        from sqlalchemy import text as _sa_text

        for _r in db.execute(
            _sa_text("SELECT id FROM executions WHERE user_id=:uid"), {"uid": user_id}
        ).all():
            try:
                user_execs.add(int(_r[0]))
            except Exception:
                pass
    except Exception:
        user_execs = set()
    rows = [r for r in rows if r.get("execution_id") in user_execs]
    events = _quality_events(
        [r for r in rows if (r.get("outcome_kind") or "") in ("user", "acceptance")]
    )
    # _quality_events applies kind weights; affinity uses unweighted event mean
    # of values (accept=1/reject=0, rating/5) for interpretability.
    values = [v for v, _w, _r in events]
    n = len(values)
    affinity = (sum(values) / n) if n >= 2 else None
    return {"user_id": user_id, "model_id": _to_int(model_id), "affinity": affinity, "n": n}


def quality_history_for_models(
    db: Any,
    model_ids: Any,
    domain: str | None = None,
    complexity: str | None = None,
    organization_id: Any = None,
) -> dict[int, dict[str, Any]]:
    """Batch ``quality_history`` keyed by integer model id."""
    out: dict[int, dict[str, Any]] = {}
    for mid in model_ids or []:
        try:
            mid_int = int(mid)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        out[mid_int] = quality_history(
            db, mid_int, domain=domain, complexity=complexity, organization_id=organization_id
        )
    return out


def model_stats(
    db: Any,
    model_id: int,
    domain: str | None = None,
    complexity: str | None = None,
) -> dict[str, Any]:
    """Aggregate observed outcomes for one model, domain and/or complexity.

    A ``domain`` filter matches all stored complexity strata of that domain;
    ``complexity`` additionally restricts to one stratum.  This keeps the
    historical exact-domain behaviour for rows stored without a suffix.
    """
    _ensure_table(db)
    statement = select(model_outcomes).where(model_outcomes.c.model_id == _to_int(model_id))
    raw_rows = [dict(row) for row in db.execute(statement).mappings().all()]

    wanted_domain = str(domain) if domain is not None else None
    wanted_complexity = str(complexity).strip().lower() if complexity is not None else None
    if wanted_complexity is not None and wanted_complexity not in COMPLEXITIES:
        wanted_complexity = None
    rows: list[dict[str, Any]] = []
    for row in raw_rows:
        row_domain, row_complexity = parse_domain(row.get("domain"))
        if wanted_domain is not None and row_domain != wanted_domain:
            continue
        if wanted_complexity is not None and row_complexity != wanted_complexity:
            continue
        rows.append(row)
    n_total = len(rows)

    provider_errors = sum(1 for row in rows if bool(row.get("provider_error")))
    quality_rows = [
        row
        for row in rows
        if not bool(row.get("provider_error"))
        and row.get("outcome_kind") not in ("user", "acceptance")
    ]
    successes = sum(1 for row in quality_rows if bool(row.get("success")))

    success_rate = successes / len(quality_rows) if quality_rows else None
    wilson_95 = wilson_interval(successes, len(quality_rows))

    now = datetime.now(timezone.utc)
    weight_sum = 0.0
    weighted_success = 0.0
    for row in quality_rows:
        if row.get("success") is None:
            continue
        moment = _aware(row.get("created_at"))
        age_days = max(0.0, (now - moment).total_seconds() / 86400.0) if moment else 0.0
        weight = 0.5 ** (age_days / HALF_LIFE_DAYS)
        weight_sum += weight
        if bool(row["success"]):
            weighted_success += weight
    decayed_success = weighted_success / weight_sum if weight_sum > 0 else None

    latencies = [
        float(value)
        for row in rows
        if (value := _to_float(row.get("latency_ms"))) is not None
    ]
    costs = [float(value) for row in rows if (value := _to_float(row.get("cost"))) is not None]
    avg_cost = sum(costs) / len(costs) if costs else None
    cost_per_success = (
        avg_cost / max(success_rate, 0.05)
        if successes > 0 and success_rate is not None and avg_cost is not None
        else None
    )

    moments = [_aware(row.get("created_at")) for row in rows]
    moments = [moment for moment in moments if moment is not None]
    last_at = max(moments).isoformat() if moments else None

    return {
        "n": n_total,
        "quality_n": len(quality_rows),
        "successes": successes,
        "success_rate": success_rate,
        "wilson_95": wilson_95,
        "success_rate_ci95_low": wilson_95[0] if wilson_95 else None,
        "success_rate_ci95_high": wilson_95[1] if wilson_95 else None,
        "decayed_success": decayed_success,
        "p50_latency_ms": _percentile(latencies, 50),
        "p95_latency_ms": _percentile(latencies, 95),
        "avg_cost": avg_cost,
        "cost_per_success": cost_per_success,
        "confidence": min(1.0, n_total / CONFIDENCE_SAMPLES),
        "last_at": last_at,
        "provider_error_n": provider_errors,
        "availability": (n_total - provider_errors) / n_total if n_total else None,
        "provider_error_rate": provider_errors / n_total if n_total else None,
    }


def _ordered_quality_rows(
    db: Any, model_id: int, domain: str | None = None
) -> list[dict[str, Any]]:
    """Quality rows (no provider errors) ordered by observation time then id."""
    _ensure_table(db)
    statement = select(model_outcomes).where(
        model_outcomes.c.model_id == _to_int(model_id),
        model_outcomes.c.provider_error == False,  # noqa: E712 - SQL comparison
    )
    rows = [dict(row) for row in db.execute(statement).mappings().all()]
    rows = [
        row
        for row in rows
        if row.get("outcome_kind") not in ("user", "acceptance")
    ]
    earliest = datetime.min.replace(tzinfo=timezone.utc)
    rows.sort(key=lambda row: (_aware(row.get("created_at")) or earliest, _to_int(row.get("id")) or 0))
    if domain is not None:
        wanted = str(domain)
        rows = [row for row in rows if parse_domain(row.get("domain"))[0] == wanted]
    return rows


def drift_flag(
    db: Any,
    model_id: int,
    domain: str | None = None,
    *,
    window: int = DRIFT_WINDOW,
    min_n: int = DRIFT_MIN_N,
    delta: float = DRIFT_DELTA,
) -> bool:
    """True when recent success differs from the prior window by > ``delta``.

    Recent = newest ``window`` quality observations; prior = the ``window``
    observations immediately before them.  Both windows need at least ``min_n``
    rows, so a single lucky/failed task never trips the flag.
    """
    rows = _ordered_quality_rows(db, model_id, domain)
    width = int(window)
    recent = rows[-width:]
    prior = rows[-2 * width : -width]
    if len(recent) < int(min_n) or len(prior) < int(min_n):
        return False
    recent_rate = sum(1 for row in recent if bool(row.get("success"))) / len(recent)
    prior_rate = sum(1 for row in prior if bool(row.get("success"))) / len(prior)
    return abs(recent_rate - prior_rate) > float(delta) + 1e-9


def _candidate_value(model: Any, names: Sequence[str]) -> Any:
    if isinstance(model, Mapping):
        for name in names:
            if name in model:
                return model[name]
        extra = model.get("extra")
        if isinstance(extra, Mapping):
            for name in names:
                if name in extra:
                    return extra[name]
        return None
    for name in names:
        if hasattr(model, name):
            return getattr(model, name)
    extra = getattr(model, "extra", None)
    if isinstance(extra, Mapping):
        for name in names:
            if name in extra:
                return extra[name]
    return None


def _traffic_n(model: Any) -> float | None:
    stats = _candidate_value(model, ("stats",))
    if isinstance(stats, Mapping):
        return _to_float(stats.get("n"))
    return None


def exploration_slots(models: Any, budget: Any, epsilon: float = 0.1) -> list[Any]:
    """Return at most one low-traffic model from the *already-authorized* list.

    ``epsilon`` bounds exploration to a single slot (it never allocates a new
    one).  ``budget`` is a ceiling on the candidate's own expected cost; a
    candidate that does not fit is skipped.  This function has no side effects:
    it does not reserve, charge, or increase spending in any way, and it never
    introduces a model that the caller did not already authorize.
    """
    try:
        rate = float(epsilon)
    except (TypeError, ValueError):
        return []
    if rate <= 0.0:
        return []
    candidates: list[tuple[float, int, Any]] = []
    for model in models or []:
        n_samples = _traffic_n(model)
        if n_samples is None or n_samples >= LOW_TRAFFIC_N:
            continue
        expected = _candidate_value(model, ("expected_cost", "avg_cost", "cost_usd"))
        cost = _to_float(expected)
        if cost is not None and budget is not None:
            limit = _to_float(budget)
            if limit is not None and cost > limit:
                continue
        model_id = _candidate_value(model, ("model_id", "id"))
        try:
            tie_break = int(model_id)
        except (TypeError, ValueError):
            tie_break = 0
        candidates.append((n_samples, tie_break, model))
    if not candidates:
        return []
    candidates.sort(key=lambda entry: (entry[0], entry[1]))
    return [candidates[0][2]]


def recompute_aggregates(db: Any, *, model_id: int | None = None) -> int:
    """Snapshot ``model_stats`` into ``Model.extra['stats']``; return models updated."""
    _ensure_table(db)
    if model_id is not None:
        ids = [_to_int(model_id)]
    else:
        ids = [
            _to_int(row[0])
            for row in db.execute(select(model_outcomes.c.model_id).distinct()).all()
            if _to_int(row[0]) is not None
        ]

    updated = 0
    for current_id in ids:
        model = db.get(_models.Model, current_id)
        if model is None:
            continue
        extra = dict(getattr(model, "extra", None) or {})
        extra["stats"] = model_stats(db, current_id)
        model.extra = extra
        updated += 1
    db.commit()
    return updated
