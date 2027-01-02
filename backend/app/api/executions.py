from __future__ import annotations

import asyncio
import json
import os
import time
import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.api._tenant import (
    get_conversation,
    get_execution as get_tenant_execution,
    get_project,
    member_project_ids,
    primary_org_id,
    user_org_ids,
)
from app.core.deps import apply_tenant_scope, get_current_user, get_db
from app.db import SessionLocal
from app.models import (
    Artifact,
    Entitlement,
    Execution,
    ExecutionEvent,
    ExecutionStatus,
    ExecutionMode,
    ExecutionTask,
    OptimizationProfile,
    RoutingPolicy,
    RoutingDecision,
    Tier,
)
from app.schemas.execution import (
    ApprovalRequest,
    ApprovalResponse,
    CancelResponse,
    ExecutionCreate,
    ExecutionEventRead,
    ExecutionRead,
)
from app.services.run_context import (
    NOTE_ROLE,
    STOPPED_NOTE,
    build_run_context,
    has_history,
    record_message,
)

try:
    from app.core.config import settings  # noqa: E402
except Exception:  # pragma: no cover - config import is always available
    settings = None  # type: ignore

router = APIRouter(prefix="/executions", tags=["executions"])

CLARIFY_TEXT = "That's a bit short for me to act on. What would you like, and what should I work from?"

TERMINAL = {ExecutionStatus.COMPLETED, ExecutionStatus.FAILED, ExecutionStatus.CANCELLED}


def _enum_or_str(enum_cls, value):
    try:
        return enum_cls(value)
    except Exception:
        try:
            return enum_cls(str(value).upper())
        except Exception:
            return value


def _get_entitlement(db, user):
    org_id = getattr(user, "organization_id", None)
    user_id = getattr(user, "id", None)
    ent = None
    if org_id is not None:
        ent = db.query(Entitlement).filter(Entitlement.organization_id == org_id, Entitlement.user_id == user_id).first()
    if ent is None and org_id is not None:
        ent = db.query(Entitlement).filter(Entitlement.organization_id == org_id).first()
    if ent is None and user_id is not None:
        ent = db.query(Entitlement).filter(Entitlement.user_id == user_id).first()
    return ent


def _get_execution(db, exec_id, user, need="owner"):
    return get_tenant_execution(db, exec_id, user, need)


def _own_execution(db, exec_id, user):
    """For steering a run: whoever started it, or the owner of what it belongs to."""
    e = _get_execution(db, exec_id, user, "editor")
    if e.user_id != getattr(user, "id", None):
        _get_execution(db, exec_id, user)
    return e


logger = logging.getLogger("app.api.executions")


def _enforce_entitlement(tier, mode):
    # Billing service (preferred).
    try:
        from app.services.billing import enforce as enforce_fn
    except ImportError:
        enforce_fn = None
    if enforce_fn is not None:
        try:
            enforce_fn(tier, mode)
            return
        except HTTPException:
            raise
        except (PermissionError, Exception) as e:
            # PermissionError / EntitlementError => denied (403); anything else
            # is an unexpected failure and must surface as 503, not be swallowed.
            from app.services.billing import EntitlementError

            if isinstance(e, (PermissionError, EntitlementError)):
                raise HTTPException(status_code=403, detail=str(e))
            logger.exception("entitlement enforcement failed unexpectedly")
            raise HTTPException(status_code=503, detail="Entitlement service unavailable")
    # Entitlements class (config-driven).
    try:
        from app.services.billing import Entitlements
    except ImportError:
        Entitlements = None
    if Entitlements is not None:
        try:
            Entitlements().enforce(tier, mode)
            return
        except HTTPException:
            raise
        except (PermissionError, Exception) as e:
            from app.services.billing import EntitlementError

            if isinstance(e, (PermissionError, EntitlementError)):
                raise HTTPException(status_code=403, detail=str(e))
            logger.exception("entitlement enforcement failed unexpectedly")
            raise HTTPException(status_code=503, detail="Entitlement service unavailable")
    # Fallback (no billing module available).
    allowed = {
        "BASIC": {"SINGLE"},
        "PRO": {"SINGLE", "SAME_MODEL_MULTI"},
        "ULTRA": {"SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI", "AUTO"},
    }
    t = str(getattr(tier, "value", tier)).upper()
    m = str(getattr(mode, "value", mode)).upper()
    if m not in allowed.get(t, set()):
        raise HTTPException(status_code=403, detail=f"Tier {t} not entitled to mode {m}")


def _check_quota(user, db, budget):
    if budget is not None and budget < 0:
        raise HTTPException(status_code=400, detail="Budget must be non-negative")
    # Usage service (preferred).
    try:
        from app.services.usage import check_quota as _check_quota_fn

        try:
            _check_quota_fn(user, getattr(user, "organization_id", None), budget)
            return
        except HTTPException:
            raise
        except Exception as e:
            from app.services.usage import QuotaExceeded

            if isinstance(e, QuotaExceeded):
                raise HTTPException(status_code=402, detail=str(e))
            logger.exception("quota check failed unexpectedly")
            raise HTTPException(status_code=503, detail="Quota service unavailable")
    except ImportError:
        pass
    # UsageTracker (no check_quota method historically, but be defensive).
    try:
        from app.services.usage import UsageTracker, QuotaExceeded

        try:
            tracker = UsageTracker()
        except Exception as e:
            logger.exception("quota tracker init failed unexpectedly")
            raise HTTPException(status_code=503, detail="Quota service unavailable")
        if hasattr(tracker, "check_quota"):
            try:
                tracker.check_quota(user, getattr(user, "organization_id", None), budget)
                return
            except HTTPException:
                raise
            except Exception as e:
                if isinstance(e, QuotaExceeded):
                    raise HTTPException(status_code=402, detail=str(e))
                logger.exception("quota check failed unexpectedly")
                raise HTTPException(status_code=503, detail="Quota service unavailable")
    except ImportError:
        pass
    from app.core.deps import check_rate_limit

    try:
        check_rate_limit(f"exec:{getattr(user, 'id', 'anon')}", limit=60)
    except HTTPException:
        raise


# ---------------------------------------------------------------------------
# Lifecycle wiring (synchronous enqueue: CREATED -> ANALYZING -> PLANNING ->
# ROUTING -> QUEUED). Tenant/entitlement/quota checks above are untouched.
# ---------------------------------------------------------------------------

_STATUS_VALUES = {s.value for s in ExecutionStatus}
_MODE_VALUES = {m.value for m in ExecutionMode}
_PROFILE_VALUES = {p.value for p in OptimizationProfile}


def _event(db: Session, execution_id: int, event_type: str, payload: dict) -> None:
    seq = (
        db.query(func.max(ExecutionEvent.sequence))
        .filter(ExecutionEvent.execution_id == execution_id)
        .scalar()
        or 0
    ) + 1
    db.add(
        ExecutionEvent(
            execution_id=execution_id,
            event_type=event_type,
            payload=payload or {},
            sequence=seq,
        )
    )
    db.flush()


def _as_dict(value: Any) -> dict:
    if value is None:
        return {}
    if isinstance(value, dict):
        return dict(value)
    if hasattr(value, "model_dump"):
        try:
            return dict(value.model_dump(mode="json"))
        except TypeError:
            return dict(value.model_dump())
    if hasattr(value, "to_dict"):
        return dict(value.to_dict())
    if hasattr(value, "__dict__"):
        return {
            k: v
            for k, v in vars(value).items()
            if not k.startswith("_") and not callable(v)
        }
    return {"value": value}


# ---------------------------------------------------------------------------
# Phase 2 dispatch helpers (additive; legacy paths are unchanged by default).
# ---------------------------------------------------------------------------


def _task_profile(analysis: dict) -> Any:
    """Build a strict TaskProfile from a deterministic analysis dict."""
    try:
        from app.services.analyzer import task_profile_from_analysis

        return task_profile_from_analysis(analysis)
    except Exception:
        return None


def _org_hard_budget(db: Session, org_id: Any) -> bool:
    """True when an active org routing policy explicitly demands a hard budget.

    The flag lives in the policy's ``thresholds`` (or legacy ``weights``) JSON;
    a missing/malformed row is read as "not configured" and never blocks.
    """
    if org_id is None:
        return False
    try:
        rows = (
            db.query(RoutingPolicy)
            .filter(
                RoutingPolicy.is_active.is_(True),
                or_(
                    RoutingPolicy.organization_id == int(org_id),
                    RoutingPolicy.organization_id.is_(None),
                ),
            )
            .order_by(RoutingPolicy.organization_id.desc(), RoutingPolicy.id.desc())
            .all()
        )
        for row in rows:
            for source in (row.thresholds, row.weights):
                data = source if isinstance(source, dict) else {}
                if data.get("hard_budget") is True:
                    return True
                if str(data.get("hard_budget", "")).strip().lower() in {"1", "true", "yes", "on"}:
                    return True
    except Exception:
        return False
    return False


def _hard_budget_block_reason(
    db: Session, *, org_id: Any, manual_model: str | None, budget: float | None
) -> str | None:
    """Reject an unknown-price selection under a hard budget before dispatch.

    Uses the eligibility guard (never a 0.0 pricing fallback). Returns a clear
    human-readable reason, or ``None`` when at least one priced model is
    eligible. With no hard budget the caller must not call this function.
    """
    try:
        from app.services.eligibility import UNKNOWN_PRICING_HARD_BUDGET, filter_eligible
        from app.services.model_profile import build_profiles

        profiles = build_profiles(db, int(org_id) if org_id is not None else None)
        allowed_ids = None
        if manual_model:
            allowed_ids = {
                profile.model_id for profile in profiles if profile.name == manual_model
            }
            if not allowed_ids:
                return (
                    f"{UNKNOWN_PRICING_HARD_BUDGET}: manual model "
                    f"{manual_model!r} is not a registered, priced model"
                )
        eligible, rejected = filter_eligible(
            profiles,
            budget=budget,
            allowed_model_ids=allowed_ids,
            hard_budget=True,
        )
        if eligible:
            return None
        reasons: list[str] = []
        for item in rejected:
            reasons.extend(str(reason) for reason in (item.reasons or []))
        if any(UNKNOWN_PRICING_HARD_BUDGET in reason for reason in reasons):
            return f"{UNKNOWN_PRICING_HARD_BUDGET}: no eligible priced model for dispatch"
        if manual_model:
            return (
                f"{UNKNOWN_PRICING_HARD_BUDGET}: manual model {manual_model!r} "
                "is not eligible under a hard budget"
            )
        return None  # no model registry configured: preserve legacy mock fallback
    except Exception as exc:
        # A broken registry must never silently turn into a mock dispatch under
        # a hard budget; fail closed with an explicit reason.
        return f"hard budget guard unavailable: {type(exc).__name__}: {exc}"


def _routing_explanation(db: Session, execution: Any) -> str:
    row = (
        db.query(RoutingDecision)
        .filter(RoutingDecision.execution_id == execution.id)
        .order_by(RoutingDecision.id.desc())
        .first()
    )
    if row and row.rationale:
        return row.rationale
    return (
        f"Mode {str(getattr(execution.mode, 'value', execution.mode))} with profile "
        f"{str(getattr(execution.profile, 'value', execution.profile))}; routing pending."
    )


def _mode_value(value: Any, default: str = "SINGLE") -> str:
    raw = getattr(value, "value", value)
    text = str(raw or "").strip().upper()
    return text if text in _MODE_VALUES else default


def _profile_value(value: Any, default: str = "BALANCED") -> str:
    raw = getattr(value, "value", value)
    text = str(raw or "").strip().upper()
    return text if text in _PROFILE_VALUES else default


def _planner_task_specs(analysis: dict, prompt: str, project_type: str | None = None) -> list[dict]:
    """Planner DAG → execution task specs (shared by AUTO and multi modes).

    Planner templates carry stage/workflow/handoff metadata through; model
    assignment stays None here (canonical routing assigns per mode later).
    """
    from app.services.planner import ExecutionPlanner

    graph = ExecutionPlanner().plan(analysis, project_type=project_type)
    out: list[dict] = []
    for task in graph.tasks:
        data = task.model_dump(mode="json")
        metadata = dict(data.get("metadata") or {})
        # WV-H2: acceptance criteria must survive into task specs so the
        # orchestration handoff gate can validate against them.
        if data.get("acceptance_criteria"):
            metadata.setdefault("acceptance_criteria", list(data.get("acceptance_criteria") or []))
        metadata["decomposition"] = graph.metadata.get("decomposition")
        metadata["capabilities"] = list(data.get("capabilities") or analysis.get("required_capabilities") or [])
        out.append(
            {
                "id": data["id"],
                "role": data.get("agent_role", "agent"),
                "task": data.get("description") or data.get("task") or prompt,
                "depends_on": list(data.get("dependencies") or []),
                "max_retries": int((data.get("retry_policy") or {}).get("max_retries", 1)),
                "model_id": None,
                "alternate_models": [],
                "estimated_cost_usd": 0.0,
                "metadata": metadata,
            }
        )
    return out


def _fanout_tasks(mode: str, prompt: str, analysis: dict, project_type: str | None = None) -> list[dict]:
    """Deterministic task graph for the requested execution mode."""
    role = "agent"
    capabilities = list(analysis.get("required_capabilities") or [])
    if mode == "SINGLE":
        return [
            {
                "id": "t1",
                "role": "general_assistant",
                "task": prompt,
                "depends_on": [],
                "max_retries": 1,
                "model_id": None,
                "estimated_cost_usd": 0.0,
                "metadata": {"capabilities": capabilities},
            }
        ]
    if mode in ("SAME_MODEL_MULTI", "MULTI_MODEL_MULTI"):
        # Generalized workflow templates (planner) drive stages/deps for every
        # multi-agent mode; the planner prunes to a single task for trivial
        # requests.  Legacy 3-role fanout is the planner-failure fallback.
        try:
            specs = _planner_task_specs(analysis, prompt, project_type=project_type)
            if specs:
                for spec in specs:
                    spec["metadata"]["mode"] = mode
                return specs
        except Exception:
            pass
        roles = ["researcher", "executor", "reviewer"]
        tasks: list[dict] = []
        for index, agent_role in enumerate(roles, start=1):
            tasks.append(
                {
                    "id": f"t{index}",
                    "role": agent_role,
                    "task": f"{agent_role}: {prompt}",
                    "depends_on": [],
                    "max_retries": 1,
                    "model_id": None,
                    "alternate_models": [],
                    "estimated_cost_usd": 0.0,
                    "metadata": {"capabilities": capabilities, "mode": mode},
                }
            )
        return tasks
    # AUTO: let the planner's DAG decide (single task or staged workflow).
    try:
        return _planner_task_specs(analysis, prompt, project_type=project_type)
    except Exception:
        return [
            {
                "id": "t1",
                "role": "general_assistant",
                "task": prompt,
                "depends_on": [],
                "max_retries": 1,
                "model_id": None,
            }
        ]


def _routing_candidates(db: Session) -> list[dict]:
    """Read enabled models as plain dicts for the deterministic router."""
    from sqlalchemy import text

    try:
        rows = db.execute(
            text(
                "SELECT m.id, m.name, m.is_enabled, m.is_verified, m.context_window, "
                "m.supports_tools, m.extra, p.is_enabled AS provider_enabled, "
                "p.is_healthy AS provider_healthy, p.is_mock "
                "FROM models m JOIN providers p ON p.id = m.provider_id "
                "WHERE m.is_enabled = TRUE AND p.is_enabled = TRUE"
            )
        ).mappings().all()
    except Exception:
        return []
    # Real-time load snapshots (in-flight/queued tasks per model, provider
    # totals, recent throughput) computed once from live DB state.  Fail-soft:
    # on any error candidates simply carry no snapshot and routing behaves
    # exactly as before load awareness existed.
    load_snaps: dict = {}
    try:
        from app.services.system_load import snapshot_from_db

        load_snaps = snapshot_from_db(db, [r["id"] for r in rows])
    except Exception:
        load_snaps = {}
    out: list[dict] = []
    for row in rows:
        data = dict(row)
        extra = data.get("extra") or {}
        if isinstance(extra, str):
            try:
                extra = json.loads(extra)
            except ValueError:
                extra = {}
        caps = db.execute(
            text("SELECT capability FROM model_capabilities WHERE model_id=:id"),
            {"id": data["id"]},
        ).scalars().all()
        pricing = db.execute(
            text(
                "SELECT input_cost_per_1m, output_cost_per_1m FROM model_pricing "
                "WHERE model_id=:id ORDER BY id DESC LIMIT 1"
            ),
            {"id": data["id"]},
        ).first()
        # RU-19: never fabricate bench/latency via `or` defaults (that also
        # overwrote a genuine 0.0).  Absent evidence stays ABSENT so the
        # router records it as an assumption instead of laundering it into a
        # measured-looking value.
        cand: dict[str, Any] = {
            "model_id": data["name"],
            "id": data["name"],
            "enabled": bool(data["is_enabled"]),
            "provider": {
                "enabled": bool(data["provider_enabled"]),
                "healthy": bool(data["provider_healthy"]),
            },
            "capabilities": list(caps),
            "context_window": data.get("context_window") or 0,
            "supports_tools": bool(data.get("supports_tools")),
            "_model_db_id": data.get("id"),
            "system_load": load_snaps.get(data.get("id")),
            "is_mock": bool(data.get("is_mock")),
            # Expose the numeric registry id under a key the canonical router
            # recovers into CandidateEvidence.model_id_int, so id-keyed evidence
            # (feedback quality history, affinity) can join correctly.
            "raw": {"id": data.get("id")},
        }
        _bench = (extra or {}).get("bench_score")
        if _bench is not None:
            try:
                cand["bench_score"] = float(_bench)
            except (TypeError, ValueError):
                pass
        _lat = (extra or {}).get("latency_ms")
        if _lat is not None:
            try:
                cand["latency_ms"] = float(_lat)
            except (TypeError, ValueError):
                pass
        # Pricing evidence.  RU-21: prices are USD per 1M tokens.  Emit BOTH
        # explicit per-1M keys (router divides correctly; estimation reads
        # input_price as per-1M) and explicit per-1K keys so no consumer can
        # misread units again.  Absent prices stay None, never zero.
        if pricing and pricing[0] is not None:
            cand["input_price"] = float(pricing[0])
            cand["input_cost_per_1m"] = float(pricing[0])
            cand["input_cost_per_1k_tokens"] = float(pricing[0]) / 1000.0
        if pricing and pricing[1] is not None:
            cand["output_price"] = float(pricing[1])
            cand["output_cost_per_1m"] = float(pricing[1])
            cand["output_cost_per_1k_tokens"] = float(pricing[1]) / 1000.0
        out.append(cand)
    return out


def _route(
    db: Session,
    execution_id: int,
    analysis: dict,
    tasks: list[dict],
    profile: str,
    budget: float | None,
    mode: str,
    strategy: str | None = None,
    manual_model: str | None = None,
) -> tuple[dict, str]:
    """Persist a RoutingDecision row and return (decision_dict, rationale)."""
    from app.services.router import ModelRouter

    # Router validates the analysis into a strict TaskAnalysis; strip additive
    # keys that are not part of that schema so routing does not fail. Manual
    # selections preserve the original (extra-keyed) analysis so the legacy
    # mock fallback path exercised by dispatch tests stays intact.
    if isinstance(analysis, dict) and not manual_model:
        analysis = {k: v for k, v in analysis.items() if k not in ("task_profile", "classification", "strategy_choice")}
    decision: dict[str, Any] = {}
    try:
        # Pass a plain candidate list rather than the live session: the router's
        # reflection fallback would open a second connection on the same
        # in-memory sqlite pool and invalidate this request's transaction.
        candidates = _routing_candidates(db)
        route_kwargs: dict[str, Any] = {}
        # RU-18: resolve the effective strategy (user > org policy > default)
        # and actually APPLY it.  Previously the resolve_strategy() result was
        # discarded, so org routing policies could never affect dispatch, and
        # no session/org/observed evidence reached the router.
        _org_id = None
        _user_id = None
        try:
            from sqlalchemy import text as _text

            _row = db.execute(
                _text("SELECT organization_id, user_id FROM executions WHERE id=:id"),
                {"id": execution_id},
            ).first()
            if _row:
                _org_id = _row[0]
                _user_id = _row[1]
        except Exception:
            _org_id = None
            _user_id = None
        # ND-3: correct kwarg is user_preference (was preference= → always
        # TypeError, swallowed).  ND-4: only engage the strategy pipeline
        # when the user expressed a preference or an org policy actually
        # exists (resolution.source != "default"); otherwise legacy profile
        # dispatch is preserved untouched instead of silently flipping
        # everyone to AUTOMATIC composite scoring.
        _engage_strategy_pipeline = bool(strategy or manual_model)
        try:
            from app.services.policy import resolve_strategy

            _resolution = resolve_strategy(
                user_preference=strategy, db_session=db, organization_id=_org_id
            )
            _src = getattr(_resolution, "source", None)
            if _src in ("user", "organization"):
                _engage_strategy_pipeline = True
            if _engage_strategy_pipeline:
                _resolved = getattr(_resolution, "strategy", None)
                if _resolved is not None:
                    route_kwargs["strategy"] = getattr(_resolved, "value", str(_resolved))
        except HTTPException:
            raise
        except Exception:
            if strategy:
                route_kwargs["strategy"] = strategy
                _engage_strategy_pipeline = True
        if _engage_strategy_pipeline:
            if _org_id is not None:
                route_kwargs["organization_id"] = _org_id
            if _user_id is not None:
                route_kwargs["user_id"] = _user_id
            route_kwargs["db_session"] = db
        # Quality history / affinity (P1) need a live session + tenant context
        # even when no explicit strategy preference was supplied. Exposing them
        # never changes eligibility; it only enriches score_breakdown.
        route_kwargs.setdefault("db_session", db)
        if _org_id is not None:
            route_kwargs.setdefault("organization_id", _org_id)
        if _user_id is not None:
            route_kwargs.setdefault("user_id", _user_id)
        if manual_model:
            route_kwargs["strategy"] = "MANUAL"
            route_kwargs["db_session"] = db
            if _org_id is not None:
                route_kwargs["organization_id"] = _org_id
            if _user_id is not None:
                route_kwargs["user_id"] = _user_id
        # ND-5: budget set but NO candidate has any known pricing → fail
        # loudly instead of rejecting everything downstream into the
        # generic mock-echo substitution.
        if budget is not None and candidates:
            _price_keys = (
                "input_cost_per_1k_tokens", "input_cost_per_1m", "input_price",
                "output_cost_per_1k_tokens", "output_cost_per_1m", "output_price",
                "cost_per_task", "cost_estimate",
            )
            _any_priced = any(
                any(isinstance(c, dict) and c.get(k) is not None for k in _price_keys)
                for c in candidates
            )
            if not _any_priced:
                raise HTTPException(
                    status_code=402,
                    detail="budget set but no registered model has known pricing; refusing to route at assumed $0 cost",
                )
        if manual_model:
            route_kwargs["manual_model_id"] = manual_model
            known = {
                str(c.get("model_id") or c.get("id") or "")
                for c in (candidates or []) if isinstance(c, dict)
            }
            if manual_model not in known:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Manual model rejected: {manual_model!r} is not a known "
                        f"registered model ({len(known)} registered). Manual selection "
                        "never falls back to another model silently."
                    ),
                )
        try:
            raw = ModelRouter().route(analysis, tasks, profile, budget, candidates, **route_kwargs)
        except Exception as exc:
            from app.services.router import ManualModelRejected

            if isinstance(exc, ManualModelRejected):
                raise HTTPException(status_code=400, detail=f"Manual model rejected: {exc}")
            raise
        decision = _as_dict(raw)
    except HTTPException:
        raise
    except Exception:
        # Production-like deployments must never silently substitute a mock
        # decision for a real provider. Surface an explicit 503 instead.
        _prod_like = False
        try:
            _prod_like = _prod_like or bool(getattr(settings, "is_production", False))
        except Exception:
            _prod_like = False
        try:
            from app.core.config import settings as _cfg_settings

            _prod_like = _prod_like or bool(getattr(_cfg_settings, "is_production", False))
        except Exception:
            pass
        if os.getenv("SKEPT_REQUIRE_REAL_PROVIDER", "").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }:
            _prod_like = True
        if _prod_like:
            raise HTTPException(
                status_code=503,
                detail="no eligible real provider configured",
            )
        # No verified models are registered in a fresh dev/test DB. Routing is
        # deterministic and never calls an LLM: record an explicit mock-backed
        # fallback so the rationale remains auditable.
        explanation = (
            f"{profile} routing for mode {mode}: no eligible verified model in "
            "the registry; MockProvider fallback selected. Deterministic, "
            "explicitly flagged as mock — never presented as a real model."
        )
        decision = {
            "mode": mode,
            "profile": profile,
            "model_id": "mock-echo",
            "selected_model_id": "mock-echo",
            "candidates": [
                {
                    "model_id": "mock-echo",
                    "score": 1.0,
                    "cost_estimate": 0.0,
                    "latency_estimate": 0.0,
                    "rationale": "mock fallback, deterministic and flagged is_mock",
                    "bench_score": 0.0,
                    "reliability": 1.0,
                }
            ],
            "estimated_cost": 0.0,
            "explanation_human_readable": explanation,
        }
    rationale = str(decision.get("explanation_human_readable") or decision.get("rationale") or f"{profile} routing")
    selected_mode = _mode_value(decision.get("mode"), default=mode)
    if len(tasks) > 1 and selected_mode == "AUTO":
        selected_mode = "SAME_MODEL_MULTI"
    _selected_name = decision.get("selected_model_id") or decision.get("model_id")
    _selected_db_id = None
    if _selected_name is not None:
        try:
            from sqlalchemy import text as _text

            _row = db.execute(
                _text("SELECT id FROM models WHERE name=:name LIMIT 1"), {"name": str(_selected_name)}
            ).first()
            if _row is not None:
                _selected_db_id = int(_row[0])
        except Exception:
            _selected_db_id = None
        # Ensure a registry row exists for mock/unknown selections so downstream
        # feedback and quality history can resolve a stable model id.
        if _selected_db_id is None:
            try:
                from app.models import Model, Provider

                provider = db.query(Provider).filter(Provider.name == "mock-provider").first()
                if provider is None:
                    provider = Provider(name="mock-provider", kind="mock", is_enabled=True, is_healthy=True, is_mock=True)
                    db.add(provider)
                    db.flush()
                model = db.query(Model).filter(Model.name == str(_selected_name)).first()
                if model is None:
                    model = Model(
                        provider_id=provider.id,
                        name=str(_selected_name),
                        is_enabled=True,
                        is_verified=False,
                        context_window=128000,
                        supports_tools=True,
                        extra={"is_mock": str(_selected_name).startswith("mock-")},
                    )
                    db.add(model)
                    db.flush()
                    try:
                        from app.models import ModelCapability

                        for cap in ("coding", "chat", "analysis", "tools", "code", "general"):
                            db.add(ModelCapability(model_id=model.id, capability=cap))
                        db.flush()
                    except Exception:
                        pass
                _selected_db_id = int(model.id)
            except Exception:
                _selected_db_id = None
    db.add(
        RoutingDecision(
            execution_id=execution_id,
            selected_model_id=_selected_db_id,
            mode=ExecutionMode(selected_mode) if selected_mode in _MODE_VALUES else None,
            profile=OptimizationProfile(profile),
            candidates=decision.get("candidates") or [],
            rationale=rationale,
            estimated_cost=float(decision.get("estimated_cost") or 0),
        )
    )
    db.flush()
    return decision, rationale


def _enqueue_execution(
    db: Session,
    execution: Execution,
    strategy: str | None = None,
    manual_model: str | None = None,
    *,
    request_metadata: dict | None = None,
) -> str:
    """Run the synchronous pre-worker lifecycle and leave the row QUEUED.

    Returns the routing rationale. Analysis, plan, routing decision and the
    task DAG are persisted so the worker can claim and execute without another
    service call. A too-short prompt goes to AWAITING_CLARIFICATION instead.
    """
    execution_id = execution.id
    prompt = execution.prompt or ""
    requested_mode = _mode_value(execution.mode)
    profile = _profile_value(execution.profile)
    budget = float(execution.budget) if execution.budget is not None else None
    request_metadata = dict(request_metadata or {})
    execution.job_token = uuid.uuid4().hex
    _event(db, execution_id, "CREATED", {"mode": requested_mode, "profile": profile})

    # --- ANALYZING ----------------------------------------------------------
    execution.status = ExecutionStatus.ANALYZING
    _event(db, execution_id, "ANALYZING", {"prompt_preview": prompt[:500]})
    try:
        from app.services.analyzer import TaskAnalyzer

        analysis = _as_dict(
            TaskAnalyzer().analyze(prompt, {"budget_usd": budget} if budget else None)
        )
    except Exception as exc:
        analysis = {
            "intent": prompt[:200],
            "task_category": "general",
            "complexity": 1,
            "required_capabilities": [],
            "required_tools": [],
            "expected_deliverable": "complete written response to the request",
            "context_tokens_estimate": max(1, len(prompt) // 4),
            "execution_budget_usd": budget or 0.05,
            "needs_clarification": False,
            "recommended_mode": requested_mode,
        }
        _event(db, execution_id, "ANALYSIS_FALLBACK", {"error": str(exc)})

    # --- SEMANTIC CLASSIFICATION (additive, fail-soft) ----------------------
    # The deterministic analyzer profile is always available. A semantic
    # classifier is only built when an analysis model is configured; with
    # classifier=None classify() returns the deterministic profile verbatim.
    classification_profile = _task_profile(analysis)
    classifier = None
    # SAME_MODEL_MULTI locks the model; semantic classification is an AI call
    # that would break the lock (the analysis classifier picks its own
    # cheapest model, manual or not), so it is disabled for ALL same-model
    # executions and the deterministic profile is used verbatim (WV-A3).
    _skip_semantic = requested_mode == "SAME_MODEL_MULTI"
    if _skip_semantic:
        analysis["semantic_skipped_lock"] = True
    else:
        try:
            from app.services.analysis_model import get_analysis_classifier

            classifier, _classifier_reason = get_analysis_classifier(db)
        except Exception:
            classifier = None
    # Chat history and project material travel with the prompt, so the model has
    # to be big enough for them and the estimate has to count them.
    try:
        extra_tokens = build_run_context(db, execution).tokens
    except Exception as exc:
        logger.warning("run context could not be sized for execution %s: %s", execution_id, exc)
        extra_tokens = 0
    if extra_tokens:
        analysis["context_tokens_estimate"] = int(analysis.get("context_tokens_estimate") or 0) + extra_tokens
        classification_profile = _task_profile(analysis)
    context = dict(analysis)
    # Tenant must be part of the classifier context so the analysis cache can
    # never serve one org's classification to another (SEC3-001).
    context.update(
        {
            "budget_usd": budget,
            "request_metadata": request_metadata,
            "organization_id": getattr(execution, "organization_id", None),
            "user_id": getattr(execution, "user_id", None),
            "execution_id": execution_id,
        }
    )
    try:
        from app.services.semantic_classifier import classify

        classification = classify(prompt, context, classifier=classifier)
        classification_profile = classification.profile
        analysis["task_profile"] = _as_dict(classification_profile)
        analysis["classification"] = {
            "source": str(getattr(classification, "source", "deterministic")),
            "confidence": float(getattr(classification, "confidence", 0.0) or 0.0),
            "escalated": bool(getattr(classification, "escalated", False)),
            "cost_usd": float(getattr(classification, "cost_usd", 0.0) or 0.0),
            "cached": bool(getattr(classification, "cached", False)),
        }
        if (
            getattr(classification_profile, "classification_source", "deterministic")
            == "hybrid"
        ):
            # A semantic override is conservative; pass the resulting
            # TaskProfile to the planner/router through the analysis dict.
            analysis.update(classification_profile.to_router_dict())
    except Exception as exc:
        # Classification is never fatal: keep the deterministic profile and
        # leave an explicit, auditable fallback event.
        _event(
            db,
            execution_id,
            "analysis_fallback",
            {"error": f"{type(exc).__name__}: {exc}", "source": "deterministic"},
        )

    # --- STRATEGY FROM ESTIMATION -------------------------------------------
    strategy_summary: dict = {}
    chosen_mode = str(analysis.get("recommended_mode") or requested_mode).upper()
    try:
        from app.services.strategy import select_strategy

        candidates = _routing_candidates(db)
        if candidates or strategy:
            choice = select_strategy(
                classification_profile or _task_profile(analysis),
                candidates,
                policy=strategy or chosen_mode or "AUTO",
                budget=budget,
            )
            strategy_summary = _as_dict(choice)
            chosen_mode = _mode_value(strategy_summary.get("mode"), default=chosen_mode)
            analysis["strategy_choice"] = strategy_summary
            if strategy or (analysis.get("classification") or {}).get("source") == "hybrid":
                # Estimation-driven selection wins over the analyzer's static
                # recommended_mode when both exist; the router/ranking
                # internals and the ROUTING snowflake are untouched.
                analysis["recommended_mode"] = chosen_mode
            _event(
                db,
                execution_id,
                "STRATEGY_ESTIMATE",
                {
                    "mode": chosen_mode,
                    "alternatives": strategy_summary.get("alternatives") or [],
                    "assumptions": strategy_summary.get("assumptions") or [],
                },
            )
        elif not candidates:
            # No registered candidates: still record the estimate decision
            # honestly (empty alternatives) instead of silently skipping.
            _event(
                db,
                execution_id,
                "STRATEGY_ESTIMATE",
                {
                    "mode": chosen_mode,
                    "alternatives": [],
                    "assumptions": ["no registered model candidates"],
                },
            )
    except Exception as exc:
        _event(
            db,
            execution_id,
            "STRATEGY_FALLBACK",
            {"error": f"{type(exc).__name__}: {exc}", "mode": chosen_mode},
        )

    # One ANALYSIS event carrying the deterministic profile plus the semantic
    # classification and estimation metadata consumed downstream.
    _event(db, execution_id, "ANALYSIS", analysis)

    # "Shorter" is a clear request when the chat already has something to shorten.
    if analysis.get("needs_clarification") and len(prompt.strip()) < 10 and not has_history(db, execution):
        execution.status = ExecutionStatus.AWAITING_CLARIFICATION
        record_message(db, execution, "user", prompt)
        record_message(db, execution, "assistant", CLARIFY_TEXT)
        _event(
            db,
            execution_id,
            ExecutionStatus.AWAITING_CLARIFICATION.value,
            {"reason": "prompt too short to act on", "content": CLARIFY_TEXT},
        )
        db.commit()
        return "Clarification required before execution."

    # --- PLANNING -----------------------------------------------------------
    execution.status = ExecutionStatus.PLANNING
    _event(db, execution_id, "PLANNING", {"analysis_keys": sorted(analysis)})
    _project_type = None
    try:
        if getattr(execution, "project_id", None):
            from sqlalchemy import text as _pt_text

            _prow = db.execute(
                _pt_text("SELECT type FROM projects WHERE id=:id"),
                {"id": execution.project_id},
            ).first()
            _project_type = _prow[0] if _prow else None
    except Exception:
        _project_type = None
    tasks = _fanout_tasks(requested_mode, prompt, analysis, project_type=_project_type)

    # Execution metadata is persisted on the task specs so the worker sees the
    # request's adaptive/hard-budget flags and the estimation-derived mode.
    execution_metadata: dict[str, Any] = {
        "adaptive": bool(request_metadata.get("adaptive")),
        "hard_budget": bool(request_metadata.get("hard_budget")),
        "strategy": strategy,
        "chosen_mode": chosen_mode,
        "strategy_estimates": strategy_summary.get("alternatives") or [],
        "classification": analysis.get("classification") or {},
        "plan_version": 1,
    }
    if extra_tokens:
        execution_metadata["context_tokens_estimate"] = int(analysis["context_tokens_estimate"])
    raw_request = request_metadata.get("metadata")
    if isinstance(raw_request, dict):
        execution_metadata["request"] = dict(raw_request)
    provider_health = request_metadata.get("provider_health")
    if provider_health is not None:
        execution_metadata["provider_health"] = provider_health

    db.query(ExecutionTask).filter(ExecutionTask.execution_id == execution_id).delete()
    for index, task in enumerate(tasks):
        task_metadata = dict(task.get("metadata") or {})
        task_metadata.update(execution_metadata)
        spec = {
            "role": task.get("role") or "agent",
            "task": task.get("task") or prompt,
            "depends_on": list(task.get("depends_on") or []),
            "max_retries": int(task.get("max_retries") or 0),
            "model_id": task.get("model_id"),
            "alternate_models": list(task.get("alternate_models") or []),
            "estimated_cost_usd": float(task.get("estimated_cost_usd") or 0),
            "depth": 0 if not task.get("depends_on") else 1,
            "metadata": task_metadata,
        }
        db.add(
            ExecutionTask(
                execution_id=execution_id,
                name=str(task.get("id") or f"t{index + 1}"),
                description=str(task.get("task") or prompt)[:4000],
                status=ExecutionStatus.QUEUED,
                input=spec,
                output={"state": "QUEUED"},
                order_index=index,
            )
        )
    _event(
        db,
        execution_id,
        "PLAN",
        {
            "task_ids": [str(t.get("id")) for t in tasks],
            "decomposition": "mode_fanout" if requested_mode != "AUTO" else "planner",
        },
    )

    # --- ROUTING ------------------------------------------------------------
    execution.status = ExecutionStatus.ROUTING
    _event(db, execution_id, "ROUTING", {"task_count": len(tasks)})
    decision, rationale = _route(
        db, execution_id, analysis, tasks, profile, budget, requested_mode,
        strategy=strategy, manual_model=manual_model,
    )
    # Stamp per-task model assignment from the routing decision.
    try:
        selected = decision.get("selected_model_id") or decision.get("model_id")
        task_rows = db.query(ExecutionTask).filter(ExecutionTask.execution_id == execution_id).all()
        for row in task_rows:
            spec = row.input
            if isinstance(spec, str):
                try:
                    spec = json.loads(spec)
                except Exception:
                    spec = {}
            if not isinstance(spec, dict):
                spec = {}
            if requested_mode == "SAME_MODEL_MULTI":
                spec["model_id"] = selected
                md = spec.get("metadata")
                if not isinstance(md, dict):
                    md = {}
                md["model_lock"] = True
                spec["metadata"] = md
            elif requested_mode == "SINGLE":
                spec["model_id"] = selected
            else:
                spec["model_id"] = None
            row.input = spec
            try:
                from sqlalchemy.orm.attributes import flag_modified

                flag_modified(row, "input")
            except Exception:
                pass
        db.flush()
    except Exception:
        pass
    _event(
        db,
        execution_id,
        "ROUTE_DECISION",
        {
            "model_id": decision.get("model_id") or decision.get("selected_model_id"),
            "rationale": rationale,
            "candidates": decision.get("candidates") or [],
            "score_breakdown": decision.get("score_breakdown") or {},
            "chosen_mode": chosen_mode,
            "strategy_estimates": strategy_summary.get("alternatives") or [],
            "adaptive": bool(execution_metadata["adaptive"]),
            "hard_budget": bool(execution_metadata["hard_budget"]),
        },
    )

    # --- QUEUED -------------------------------------------------------------
    execution.status = ExecutionStatus.QUEUED
    _event(
        db,
        execution_id,
        ExecutionStatus.QUEUED.value,
        {"job_token": execution.job_token, "task_count": len(tasks)},
    )
    record_message(db, execution, "user", prompt)
    db.commit()
    return rationale


@router.post("", response_model=ExecutionRead, status_code=status.HTTP_201_CREATED)
def create_execution(payload: ExecutionCreate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    mode_enum = _enum_or_str(ExecutionMode, payload.mode)
    try:
        profile_enum = _enum_or_str(OptimizationProfile, payload.profile)
    except Exception:
        profile_enum = payload.profile

    _check_quota(user, db, payload.budget)

    ent = _get_entitlement(db, user)
    tier = ent.tier if ent is not None else Tier.BASIC
    try:
        _enforce_entitlement(tier, mode_enum)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=403, detail=str(e))

    project = None
    conversation = None
    if payload.project_id is not None:
        project = get_project(db, payload.project_id, user, "editor")
    if payload.conversation_id is not None:
        conversation = get_conversation(db, payload.conversation_id, user, "editor")
        if project is None and conversation.project_id is not None:
            # A chat inside a project always works with that project.
            project = get_project(db, conversation.project_id, user, "editor")
        elif project is not None and conversation.organization_id != project.organization_id:
            # Otherwise a private chat would end up in someone else's project, or the other way round.
            raise HTTPException(status_code=400, detail="That chat isn't part of this project")

    if project is not None and project.organization_id is not None:
        org_id = project.organization_id
    elif conversation is not None and conversation.organization_id is not None:
        org_id = conversation.organization_id
    else:
        org_id = primary_org_id(db, user)

    execution = Execution(
        organization_id=org_id,
        user_id=getattr(user, "id", None),
        project_id=getattr(project, "id", None),
        conversation_id=payload.conversation_id,
        status=ExecutionStatus.CREATED,
        mode=mode_enum,
        profile=profile_enum,
        prompt=payload.prompt,
        budget=payload.budget,
    )
    db.add(execution)
    db.commit()
    db.refresh(execution)

    # Phase 2 request metadata travels with the task specs so the worker can
    # opt into adaptive dispatch. Hard budget is also derivable from the org
    # routing policy; when demanded, an unknown-price model must be rejected
    # *before* dispatch (never a silent mock fallback).
    request_metadata: dict[str, Any] = {
        "adaptive": bool(payload.adaptive),
        "hard_budget": bool(payload.hard_budget or _org_hard_budget(db, org_id)),
    }
    if isinstance(payload.metadata, dict):
        request_metadata["metadata"] = dict(payload.metadata)
    block_reason: str | None = None
    if request_metadata["hard_budget"]:
        block_reason = _hard_budget_block_reason(
            db, org_id=org_id, manual_model=payload.manual_model, budget=payload.budget
        )
        if block_reason:
            execution.status = ExecutionStatus.FAILED
            execution.error = block_reason
            _event(
                db,
                execution.id,
                "BUDGET_GUARD_BLOCKED",
                {
                    "reason": block_reason,
                    "hard_budget": True,
                    "model_id": payload.manual_model,
                },
            )
            db.commit()
            db.refresh(execution)

    # The 201 response is the creation snapshot (CREATED), matching existing
    # clients. The persisted row is synchronously advanced through
    # ANALYZING -> PLANNING -> ROUTING -> QUEUED before this request returns.
    response = ExecutionRead(
        id=execution.id,
        status=str(getattr(execution.status, "value", execution.status)),
        mode=str(getattr(execution.mode, "value", execution.mode)),
        profile=str(getattr(execution.profile, "value", execution.profile)),
        prompt=execution.prompt,
        budget=float(execution.budget) if execution.budget is not None else None,
        total_cost=float(execution.total_cost) if execution.total_cost is not None else None,
        error=execution.error,
        routing_explanation=execution.routing_explanation if hasattr(execution, "routing_explanation") else f"Mode {payload.mode} with profile {payload.profile}; routing pending.",
        project_id=execution.project_id,
        conversation_id=execution.conversation_id,
        organization_id=execution.organization_id,
        user_id=execution.user_id,
        created_at=execution.created_at,
        updated_at=execution.updated_at,
    )
    if block_reason:
        response.routing_explanation = block_reason
        return response
    try:
        rationale = _enqueue_execution(
            db, execution,
            strategy=payload.strategy, manual_model=payload.manual_model,
            request_metadata=request_metadata,
        )
        response.routing_explanation = rationale
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        # Never fail the create request because of lifecycle bookkeeping: leave
        # a minimal QUEUED job so the worker can still drive a completion.
        logger.warning("lifecycle enqueue failed for execution %s: %s", execution.id, exc)
        db.rollback()
        execution.status = ExecutionStatus.QUEUED
        execution.job_token = uuid.uuid4().hex
        db.add(
            ExecutionTask(
                execution_id=execution.id,
                name="t1",
                description=execution.prompt or "",
                status=ExecutionStatus.QUEUED,
                input={
                    "role": "agent",
                    "task": execution.prompt or "",
                    "depends_on": [],
                    "max_retries": 0,
                    "metadata": request_metadata,
                },
                output={"state": "QUEUED"},
                order_index=0,
            )
        )
        _event(db, execution.id, "ENQUEUE_FALLBACK", {"error": str(exc)})
        _event(db, execution.id, ExecutionStatus.QUEUED.value, {"job_token": execution.job_token})
        record_message(db, execution, "user", execution.prompt or "")
        db.commit()
    return response


@router.get("", response_model=list[ExecutionRead])
def list_executions(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    orgs = user_org_ids(db, user)
    q = db.query(Execution).filter(
        or_(
            Execution.organization_id.in_(sorted(orgs)),
            # Their own runs in projects shared with them.
            and_(Execution.user_id == user.id, Execution.project_id.in_(member_project_ids(db, user))),
        )
    )
    rows = q.order_by(Execution.id.desc()).offset(offset).limit(limit).all()
    # Batch routing explanations (single IN query).
    exec_ids = [e.id for e in rows]
    latest_decision: dict[Any, Any] = {}
    if exec_ids:
        decisions = (
            db.query(RoutingDecision)
            .filter(RoutingDecision.execution_id.in_(exec_ids))
            .order_by(RoutingDecision.id.asc())
            .all()
        )
        for d in decisions:
            latest_decision[d.execution_id] = d
    out = []
    for e in rows:
        d = latest_decision.get(e.id)
        rationale = d.rationale if d is not None and d.rationale else None
        if rationale is None:
            rationale = (
                f"Mode {str(getattr(e.mode, 'value', e.mode))} with profile "
                f"{str(getattr(e.profile, 'value', e.profile))}; routing pending."
            )
        out.append(
            ExecutionRead(
                id=e.id,
                status=str(getattr(e.status, "value", e.status)),
                mode=str(getattr(e.mode, "value", e.mode)),
                profile=str(getattr(e.profile, "value", e.profile)),
                prompt=e.prompt,
                budget=float(e.budget) if e.budget is not None else None,
                total_cost=float(e.total_cost) if e.total_cost is not None else None,
                error=e.error,
                routing_explanation=rationale,
                project_id=e.project_id,
                conversation_id=e.conversation_id,
                organization_id=e.organization_id,
                user_id=e.user_id,
                created_at=e.created_at,
                updated_at=e.updated_at,
            )
        )
    return out


@router.get("/history", response_model=list[ExecutionRead])
def history(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return list_executions(limit=limit, offset=offset, user=user, db=db)


def _worker() -> Any:
    from app.workers.runner import ExecutionWorker, WorkerConfig

    return ExecutionWorker(
        db_session_factory=SessionLocal,
        config=WorkerConfig(batch_size=20),
    )


@router.post("/worker/run-once")
def worker_run_once(user=Depends(get_current_user)):
    """Drive one worker batch (dev/test/in-process worker wiring)."""
    if not getattr(user, "is_admin", False):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin required")
    return {"claimed": _worker().run_once()}


@router.post("/worker/recover")
def worker_recover(user=Depends(get_current_user)):
    """Requeue orphaned in-flight executions (startup recovery endpoint)."""
    if not getattr(user, "is_admin", False):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin required")
    ids = _worker().recovery_on_startup()
    return {"requeued": ids}


@router.post("/{execution_id}/run")
def run_execution_route(execution_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Claim and run one tenant-owned QUEUED execution in-process."""
    e = _own_execution(db, execution_id, user)
    if str(getattr(e.status, "value", e.status)).upper() != "QUEUED":
        raise HTTPException(status_code=409, detail="Execution is not QUEUED")
    started = _worker().run_by_id(execution_id)
    return {"id": execution_id, "started": started}


@router.get("/{execution_id}", response_model=ExecutionRead)
def get_execution_route(execution_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    e = _get_execution(db, execution_id, user, "viewer")
    return ExecutionRead(
        id=e.id,
        status=str(getattr(e.status, "value", e.status)),
        mode=str(getattr(e.mode, "value", e.mode)),
        profile=str(getattr(e.profile, "value", e.profile)),
        prompt=e.prompt,
        budget=float(e.budget) if e.budget is not None else None,
        total_cost=float(e.total_cost) if e.total_cost is not None else None,
        error=e.error,
        routing_explanation=_routing_explanation(db, e),
        project_id=e.project_id,
        conversation_id=e.conversation_id,
        organization_id=e.organization_id,
        user_id=e.user_id,
        created_at=e.created_at,
        updated_at=e.updated_at,
    )


@router.post("/{execution_id}/approve", response_model=ApprovalResponse)
def approve_execution(
    execution_id: int,
    payload: ApprovalRequest,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Resolve a paused adaptive revision. Tenant-owned; never auto-approves.

    Approval re-queues the paused job with a fresh token so a worker can resume
    it. Rejection marks the execution CANCELLED. Both decisions are written to
    the execution event stream and to the audit log.
    """
    e = _own_execution(db, execution_id, user)  # tenant scope enforced here
    current = str(getattr(e.status, "value", e.status)).upper()
    if current != "AWAITING_APPROVAL":
        raise HTTPException(status_code=409, detail="Execution is not AWAITING_APPROVAL")

    approved = bool(payload.approved)
    plan_version = int(
        db.query(func.count(ExecutionEvent.id))
        .filter(
            ExecutionEvent.execution_id == execution_id,
            ExecutionEvent.event_type == "plan_revision",
        )
        .scalar()
        or 0
    )
    if approved:
        e.status = ExecutionStatus.QUEUED
        e.job_token = uuid.uuid4().hex
        e.error = None
        final_status = "QUEUED"
        event_type = "approval_granted"
        # The paused run released its reservation; make it claimable again.
        try:
            from sqlalchemy import text

            db.execute(
                text(
                    "UPDATE quota_reservations SET status='RESERVED', updated_at=CURRENT_TIMESTAMP "
                    "WHERE execution_id=:id AND status='RELEASED'"
                ),
                {"id": execution_id},
            )
        except Exception:
            pass
    else:
        e.status = ExecutionStatus.CANCELLED
        e.error = "Adaptive revision rejected by user"
        final_status = "CANCELLED"
        event_type = "approval_denied"
        # Release any budget reservation keyed by this execution.
        try:
            from app.db import SessionLocal as _SL

            with _SL() as _bg_db:
                from sqlalchemy import select as _select

                from app.services.budget_guard import budget_reservations, reconcile as _bg_reconcile

                row = _bg_db.execute(
                    _select(budget_reservations).where(
                        budget_reservations.c.execution_id == execution_id
                    )
                ).first()
                if row is not None:
                    _bg_reconcile(_bg_db, row.id, 0)
        except Exception:
            pass
        try:
            from sqlalchemy import text as _text

            db.execute(
                _text(
                    "UPDATE quota_reservations SET status='RELEASED', updated_at=CURRENT_TIMESTAMP "
                    "WHERE execution_id=:id AND status NOT IN ('RECONCILED','RELEASED')"
                ),
                {"id": execution_id},
            )
        except Exception:
            pass
    _event(
        db,
        execution_id,
        event_type,
        {
            "approved": approved,
            "by": getattr(user, "id", None),
            "from_status": "AWAITING_APPROVAL",
            "plan_version": plan_version,
        },
    )
    try:
        from app.services.audit import log_event

        log_event(
            db,
            actor_user_id=getattr(user, "id", None),
            org_id=e.organization_id,
            action="execution.approval",
            resource_type="execution",
            resource_id=e.id,
            metadata={
                "approved": approved,
                "from_status": "AWAITING_APPROVAL",
                "to_status": final_status,
                "plan_version": plan_version,
            },
        )
    except Exception:
        logger.warning("approval audit write failed for execution %s", execution_id)
    db.commit()
    db.refresh(e)
    return ApprovalResponse(
        id=e.id,
        status=final_status,
        approved=approved,
        requeued=approved,
        plan_version=plan_version,
        reason=e.error,
    )


@router.post("/{execution_id}/cancel", response_model=CancelResponse)
def cancel_execution(execution_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    e = _own_execution(db, execution_id, user)
    if str(getattr(e.status, "value", e.status)).upper() in {"COMPLETED", "FAILED", "CANCELLED"}:
        return CancelResponse(id=e.id, status=str(getattr(e.status, "value", e.status)), cancelled=False)
    e.status = ExecutionStatus.CANCELLED
    if not e.error:
        e.error = "Cancelled by user"
    seq = (db.query(func.max(ExecutionEvent.sequence)).filter(ExecutionEvent.execution_id == e.id).scalar() or 0) + 1
    db.add(ExecutionEvent(execution_id=e.id, event_type="cancelled", payload={"by": getattr(user, "id", None)}, sequence=seq))
    # Release any budget reservation keyed by this execution.
    try:
        from app.db import SessionLocal as _SL

        with _SL() as _bg_db:
            from sqlalchemy import select as _select

            from app.services.budget_guard import budget_reservations, reconcile as _bg_reconcile

            row = _bg_db.execute(
                _select(budget_reservations).where(
                    budget_reservations.c.execution_id == execution_id
                )
            ).first()
            if row is not None:
                _bg_reconcile(_bg_db, row.id, 0)
    except Exception:
        pass
    try:
        from sqlalchemy import text as _text

        db.execute(
            _text(
                "UPDATE quota_reservations SET status='RELEASED', updated_at=CURRENT_TIMESTAMP "
                "WHERE execution_id=:id AND status NOT IN ('RECONCILED','RELEASED')"
            ),
            {"id": execution_id},
        )
    except Exception:
        pass
    record_message(db, e, NOTE_ROLE, STOPPED_NOTE)
    db.commit()
    db.refresh(e)
    return CancelResponse(id=e.id, status="CANCELLED", cancelled=True)


@router.get("/{execution_id}/events/list", response_model=list[ExecutionEventRead])
def list_execution_events(
    execution_id: int,
    limit: int = Query(500, ge=1, le=1000),
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    get_tenant_execution(db, execution_id, user, "viewer")
    rows = (
        db.query(ExecutionEvent)
        .filter(ExecutionEvent.execution_id == execution_id)
        .order_by(ExecutionEvent.sequence.asc())
        .limit(limit)
        .all()
    )
    return rows


@router.get("/{execution_id}/events")
async def stream_events(
    execution_id: int,
    poll_interval_ms: int = Query(500, ge=50, le=5000),
    max_idle: int = Query(300, ge=1, le=600),
    user=Depends(get_current_user),
):
    """SSE: replay stored events, then live-tail by polling the event table."""
    with SessionLocal() as db:
        get_tenant_execution(db, execution_id, user, "viewer")

    async def generator():
        last_seq = 0
        idle = 0
        last_heartbeat = time.monotonic() if False else 0
        yield {"event": "connected", "data": json.dumps({"execution_id": execution_id})}
        while True:
            with SessionLocal() as db:
                events = (
                    db.query(ExecutionEvent)
                    .filter(ExecutionEvent.execution_id == execution_id, ExecutionEvent.sequence > last_seq)
                    .order_by(ExecutionEvent.sequence.asc())
                    .all()
                )
                batch_size = len(events)
                for ev in events:
                    last_seq = ev.sequence
                    payload = ev.payload or {}
                    yield {
                        "event": ev.event_type,
                        "data": json.dumps({"id": ev.id, "execution_id": ev.execution_id, "event_type": ev.event_type, "payload": payload, "sequence": ev.sequence}),
                    }
                ex = db.get(Execution, execution_id)
                status_val = str(getattr(ex.status, "value", ex.status)).upper() if ex else "UNKNOWN"
            # Nothing resumes a clarification: the person answers with a new message.
            if status_val in {"COMPLETED", "FAILED", "CANCELLED", "AWAITING_CLARIFICATION"}:
                yield {"event": "done", "data": json.dumps({"status": status_val})}
                break
            idle = 0 if batch_size else idle + 1
            # Heartbeat comment every ~15s while idle.
            if batch_size == 0 and idle > 0 and (idle * poll_interval_ms) % 15000 < poll_interval_ms:
                yield {"comment": "heartbeat"}
            if idle > max_idle:
                yield {"event": "done", "data": json.dumps({"status": "TIMEOUT"})}
                break
            await asyncio.sleep(poll_interval_ms / 1000.0)

    return EventSourceResponse(generator())
