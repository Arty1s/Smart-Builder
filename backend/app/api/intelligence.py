from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import (
    assert_org_access,
    csrf_protect,
    get_current_user,
    get_db,
    get_user_orgs,
    require_admin,
)
from app.models import (
    AuditLog,
    BenchmarkResult,
    BenchmarkRun,
    BenchmarkSuite,
    Model,
    ModelCapability,
    ModelPricing,
    Provider,
    RoutingDecision,
    RoutingPolicy,
)

router = APIRouter(prefix="/intelligence", tags=["intelligence"])

VALID_LIFECYCLE = {"active", "degraded", "experimental", "deprecated", "disabled", "discovered"}
WEIGHT_KEYS = {"quality", "task_fit", "cost", "speed", "reliability", "availability", "uncertainty"}


def _orgs(db: Session, user: Any) -> list[int]:
    return get_user_orgs(db, user)


def _cross() -> bool:
    return bool(settings.ADMIN_CROSS_ORG_ACCESS)


def _provider_map(db: Session) -> dict[int, Provider]:
    return {p.id: p for p in db.query(Provider).all()}


def _visible_models(db: Session, user: Any) -> list[tuple[Model, Provider]]:
    orgs = _orgs(db, user)
    cross = _cross()
    providers = _provider_map(db)
    out: list[tuple[Model, Provider]] = []
    for m in db.query(Model).all():
        p = providers.get(m.provider_id)
        if p is None:
            continue
        if not cross and orgs:
            if p.organization_id is not None and p.organization_id not in orgs:
                continue
            if m.organization_id is not None and m.organization_id not in orgs:
                continue
        if not cross and not orgs:
            if p.organization_id is not None or m.organization_id is not None:
                continue
        out.append((m, p))
    return out


def _model_status(m: Model) -> str:
    extra = m.extra if isinstance(m.extra, dict) else {}
    for key in ("lifecycle_status", "status"):
        val = extra.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    # column fallback (if migration 0010 applied)
    col = getattr(m, "lifecycle_status", None)
    if isinstance(col, str) and col.strip():
        return col.strip()
    if m.is_enabled is False:
        return "disabled"
    if m.is_verified:
        return "active"
    return "discovered"


def _capabilities(db: Session, model_id: int) -> list[str]:
    rows = db.query(ModelCapability).filter(ModelCapability.model_id == model_id).all()
    return [r.capability for r in rows]


def _pricing(db: Session, m: Model) -> dict[str, Any]:
    rows = db.query(ModelPricing).filter(ModelPricing.model_id == m.id).all()
    if rows:
        pr = max(rows, key=lambda r: (r.id or 0))
        extra = m.extra if isinstance(m.extra, dict) else {}
        verified_at = extra.get("pricing_verified_at")
        if verified_at is None and getattr(pr, "effective_from", None) is not None:
            try:
                verified_at = pr.effective_from.isoformat()
            except Exception:
                verified_at = None
        return {
            "in": float(pr.input_cost_per_1m) if pr.input_cost_per_1m is not None else None,
            "out": float(pr.output_cost_per_1m) if pr.output_cost_per_1m is not None else None,
            "cached": float(pr.cached_cost_per_1m) if pr.cached_cost_per_1m is not None else None,
            "currency": pr.currency,
            "verified_at": verified_at,
        }
    extra = m.extra if isinstance(m.extra, dict) else {}
    ep = extra.get("pricing")
    if isinstance(ep, dict):
        def _f(v):
            try:
                return float(v) if v is not None else None
            except (TypeError, ValueError):
                return None
        return {
            "in": _f(ep.get("input_cost_per_1m", ep.get("input", ep.get("in")))),
            "out": _f(ep.get("output_cost_per_1m", ep.get("output", ep.get("out")))),
            "cached": _f(ep.get("cached_cost_per_1m", ep.get("cached"))),
            "currency": ep.get("currency") or "USD",
            "verified_at": ep.get("verified_at", extra.get("pricing_verified_at")),
        }
    return {"in": None, "out": None, "cached": None, "currency": None, "verified_at": None}


def _extract_benchmark(extra: dict) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    scores: dict[str, Any] = {}
    samples: dict[str, Any] = {}
    bench_keys = ("benchmark", "benchmarks", "benchmark_scores", "bench_scores", "bench", "scores", "eval_scores")
    for key in bench_keys:
        raw = extra.get(key)
        if isinstance(raw, dict):
            for domain, val in raw.items():
                if isinstance(val, dict):
                    if val.get("score") is not None:
                        scores[domain] = val.get("score")
                    if val.get("samples") is not None:
                        samples[domain] = val.get("samples")
                elif isinstance(val, (int, float, str)):
                    try:
                        scores[domain] = float(val)
                    except (TypeError, ValueError):
                        scores[domain] = val
    # samples map
    for key in ("benchmark_samples", "bench_samples", "samples"):
        raw = extra.get(key)
        if isinstance(raw, dict):
            for domain, val in raw.items():
                samples[domain] = val
    # normalize scores
    out_scores = {}
    for d, v in scores.items():
        if v is None:
            out_scores[d] = None
        else:
            try:
                out_scores[d] = float(v)
            except (TypeError, ValueError):
                out_scores[d] = v
    out_samples = {d: (int(v) if isinstance(v, (int, float)) and float(v).is_integer() else v) for d, v in samples.items()} if samples else {}
    return (out_scores or None, out_samples or None)


def _aggregate_benchmark(db: Session, model_id: int) -> tuple[dict[str, float], dict[str, int]]:
    scores: dict[str, list[float]] = {}
    counts: dict[str, int] = {}
    try:
        rows = (
            db.query(BenchmarkResult, BenchmarkRun, BenchmarkSuite)
            .join(BenchmarkRun, BenchmarkResult.run_id == BenchmarkRun.id)
            .outerjoin(BenchmarkSuite, BenchmarkRun.suite_id == BenchmarkSuite.id)
            .filter(BenchmarkRun.model_id == model_id)
            .all()
        )
    except Exception:
        return {}, {}
    for res, run, suite in rows:
        domain = getattr(suite, "category", None) or getattr(suite, "name", None) or "general"
        if res.score is None:
            continue
        scores.setdefault(domain, []).append(float(res.score))
        counts[domain] = counts.get(domain, 0) + 1
    out_scores = {d: (sum(v) / len(v)) for d, v in scores.items() if v}
    # normalize 0..100
    for d in list(out_scores):
        if out_scores[d] > 1.0:
            out_scores[d] = out_scores[d] / 100.0
    return out_scores, counts


def _stats(db: Session, m: Model) -> dict[str, Any]:
    extra = m.extra if isinstance(m.extra, dict) else {}
    st = extra.get("stats") if isinstance(extra.get("stats"), dict) else {}
    # seeded/extra stats (fallback when no observed outcomes)
    extra_out: dict[str, Any] = {
        "success_rate": st.get("success_rate", st.get("decayed_success")),
        "n": 0,
        "p50_ms": st.get("p50_ms", st.get("p50_latency_ms")),
        "p95_ms": st.get("p95_ms", st.get("p95_latency_ms")),
        "avg_cost": st.get("avg_cost"),
        "cost_per_success": st.get("cost_per_success"),
        "confidence": st.get("confidence"),
        "last_at": st.get("last_at"),
    }
    for k in ("n", "count", "samples", "total", "n_total"):
        if k in st and st.get(k) is not None:
            try:
                extra_out["n"] = int(st.get(k))
            except (TypeError, ValueError):
                pass
            break

    out: dict[str, Any] = dict(extra_out)

    # feedback module (real observed outcomes) — preferred when present
    try:
        from app.services.feedback import model_stats as _ms  # type: ignore

        fst = _ms(db, m.id, None)
        if isinstance(fst, dict):
            mapping = {
                "success_rate": ("success_rate", "decayed_success"),
                "n": ("n", "n_total", "count"),
                "p50_ms": ("p50_ms", "p50_latency_ms"),
                "p95_ms": ("p95_ms", "p95_latency_ms"),
                "avg_cost": ("avg_cost",),
                "cost_per_success": ("cost_per_success",),
                "confidence": ("confidence",),
                "last_at": ("last_at",),
            }
            # only override if feedback has observed data (n>0) or extra empty
            fb_n = 0
            for k in ("n", "n_total", "count"):
                if fst.get(k) is not None:
                    try:
                        fb_n = int(fst.get(k))
                    except (TypeError, ValueError):
                        fb_n = 0
                    break
            if fb_n > 0 or extra_out["n"] == 0:
                for out_key, fb_keys in mapping.items():
                    for fk in fb_keys:
                        if fst.get(fk) is not None:
                            val = fst.get(fk)
                            if out_key == "n":
                                try:
                                    val = int(val)
                                except (TypeError, ValueError):
                                    pass
                            out[out_key] = val
                            break
    except Exception:
        pass

    if out["n"] is None:
        out["n"] = 0
    try:
        out["n"] = int(out["n"])
    except (TypeError, ValueError):
        out["n"] = 0
    return out


def _model_to_dict(db: Session, m: Model, p: Provider) -> dict[str, Any]:
    extra = m.extra if isinstance(m.extra, dict) else {}
    scores, samples = _extract_benchmark(extra)
    agg_scores, agg_counts = _aggregate_benchmark(db, m.id)
    if agg_scores:
        scores = scores or {}
        samples = samples or {}
        for d, v in agg_scores.items():
            scores[d] = v
        for d, v in agg_counts.items():
            samples[d] = v
    benchmark = scores if scores else None
    benchmark_samples = samples if samples else None
    return {
        "id": m.id,
        "name": m.display_name or m.name,
        "provider": p.name,
        "status": _model_status(m),
        "enabled": bool(m.is_enabled),
        "verified": bool(m.is_verified),
        "capabilities": _capabilities(db, m.id),
        "context_window": m.context_window,
        "max_output": m.max_output_tokens,
        "pricing": _pricing(db, m),
        "benchmark": benchmark,
        "benchmark_samples": benchmark_samples,
        "stats": _stats(db, m),
    }


def _parse_json_maybe(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return None
    return value


def _extract_strategy(decision: RoutingDecision) -> str | None:
    # from candidates
    cands = _parse_json_maybe(decision.candidates)
    if isinstance(cands, dict):
        for key in ("strategy", "selected_strategy", "mode_strategy"):
            if cands.get(key) is not None:
                return str(cands.get(key))
        receipt = cands.get("receipt")
        if isinstance(receipt, dict) and receipt.get("strategy") is not None:
            return str(receipt.get("strategy"))
    if isinstance(cands, list):
        for item in cands:
            if isinstance(item, dict):
                if item.get("strategy") is not None:
                    return str(item.get("strategy"))
    # rationale JSON
    rat = _parse_json_maybe(decision.rationale)
    if isinstance(rat, dict):
        for key in ("strategy", "selected_strategy"):
            if rat.get(key) is not None:
                return str(rat.get(key))
        receipt = rat.get("receipt")
        if isinstance(receipt, dict) and receipt.get("strategy") is not None:
            return str(receipt.get("strategy"))
        cands2 = rat.get("candidates")
        if isinstance(cands2, (dict, list)):
            # recurse lightly
            if isinstance(cands2, dict) and cands2.get("strategy") is not None:
                return str(cands2.get("strategy"))
    return None


def _decision_to_dict(d: RoutingDecision) -> dict[str, Any]:
    return {
        "execution_id": d.execution_id,
        "mode": (str(d.mode.value) if hasattr(d.mode, "value") else (str(d.mode) if d.mode is not None else None)),
        "profile": (str(d.profile.value) if hasattr(d.profile, "value") else (str(d.profile) if d.profile is not None else None)),
        "strategy": _extract_strategy(d),
        "rationale": d.rationale,
        "estimated_cost": (float(d.estimated_cost) if d.estimated_cost is not None else None),
        "candidates": d.candidates,
        "created_at": (d.created_at.isoformat() if d.created_at is not None else None),
    }


def _visible_decision(db: Session, d: RoutingDecision, user: Any) -> bool:
    orgs = _orgs(db, user)
    cross = _cross()
    if d.execution_id is None:
        return True
    try:
        from app.models import Execution

        ex = db.get(Execution, d.execution_id)
    except Exception:
        ex = None
    if ex is None:
        return True
    org_id = getattr(ex, "organization_id", None)
    if org_id is None:
        return True
    if cross:
        return True
    if not orgs:
        return False
    return int(org_id) in orgs


def _visible_policy(db: Session, p: RoutingPolicy, user: Any) -> bool:
    orgs = _orgs(db, user)
    cross = _cross()
    if p.organization_id is None:
        return True
    if cross:
        return True
    if not orgs:
        return False
    return int(p.organization_id) in orgs


@router.get("/models")
def list_intelligence_models(user=Depends(require_admin), db: Session = Depends(get_db)):
    out = []
    for m, p in _visible_models(db, user):
        out.append(_model_to_dict(db, m, p))
    return out


@router.get("/decisions")
def list_intelligence_decisions(
    limit: int = Query(50, ge=1, le=500),
    execution_id: int | None = Query(default=None),
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    q = db.query(RoutingDecision)
    if execution_id is not None:
        q = q.filter(RoutingDecision.execution_id == execution_id)
    q = q.order_by(RoutingDecision.id.desc())
    rows = q.limit(limit).all()
    out = []
    for d in rows:
        if not _visible_decision(db, d, user):
            continue
        out.append(_decision_to_dict(d))
    return out


@router.get("/rankings")
def get_intelligence_rankings(
    domain: str = Query(default="coding"),
    policy: str = Query(default="BALANCED"),
    model_id: int | None = Query(default=None),
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    try:
        from app.services.model_profile import build_profiles  # type: ignore
        from app.services.ranking import rank  # type: ignore
    except Exception:
        raise HTTPException(status_code=501, detail="ranking module unavailable")

    orgs = _orgs(db, user)
    cross = _cross()
    org_id = None
    if orgs and not cross:
        org_id = orgs[0]
    try:
        profiles = build_profiles(db, organization_id=org_id)
    except TypeError:
        profiles = build_profiles(db)
    # Attach real-time load snapshots so rankings reflect current queueing,
    # not just static health flags (fail-soft: no snapshot = legacy ranking).
    try:
        from app.services.system_load import enrich_profiles

        profiles = enrich_profiles(profiles, db)
    except Exception:
        pass
    # P1: historical output-quality evidence feeds the canonical scorer so
    # simulation reflects the same learning signal as dispatch (fail-soft).
    _quality_histories: dict = {}
    try:
        from app.services.feedback import quality_history_for_models

        _quality_histories = quality_history_for_models(
            db,
            [getattr(p, "model_id", None) for p in (profiles or [])],
            domain=domain or None,
            organization_id=org_id,
        )
    except Exception:
        _quality_histories = {}
    try:
        ranked = rank(
            profiles,
            task_domain=domain,
            policy=policy,
            quality_history=_quality_histories or None,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"ranking failed: {exc}")
    # RU unification: the simulation above is NOT dispatch.  Run the actual
    # production router (dry-run, same profiles + load snapshots + session)
    # and label its pick authoritatively so the UI can never silently present
    # a simulation winner as the dispatch winner.
    router_pick: str | None = None
    router_note: str | None = None
    _pol = str(policy or "BALANCED").strip().upper()
    if _pol == "MANUAL" and model_id is None:
        router_note = "MANUAL requires ?model_id= — no fake top-1 is produced"
    else:
        try:
            from app.services.router import ModelRouter

            _cands = []
            for p in profiles or []:
                _bench_map = getattr(p, "benchmark", {}) or {}
                _bench_val = None
                for _k in (domain, "overall", "general", "quality"):
                    if isinstance(_bench_map, dict) and _bench_map.get(_k) is not None:
                        _bench_val = float(_bench_map[_k])
                        break
                if _bench_val is None and isinstance(_bench_map, dict) and _bench_map:
                    _vals = [float(v) for v in _bench_map.values() if isinstance(v, (int, float))]
                    _bench_val = sum(_vals) / len(_vals) if _vals else None
                _cand: dict = {
                    "model_id": str(getattr(p, "model_id", "")),
                    "id": getattr(p, "model_id", None),
                    "enabled": bool(getattr(p, "enabled", True)),
                    "provider": {"id": getattr(p, "provider_id", None), "healthy": bool(getattr(p, "healthy", False))},
                    "capabilities": sorted(getattr(p, "capabilities", []) or []),
                    "context_window": getattr(p, "context_window", None) or 0,
                    "supports_tools": bool(getattr(p, "supports_tools", False)),
                    "status": str(getattr(p, "status", "") or "").upper(),
                    "system_load": (getattr(p, "extra", {}) or {}).get("system_load"),
                }
                if _bench_val is not None:
                    _cand["bench_score"] = _bench_val
                if getattr(p, "input_cost", None) is not None:
                    _cand["input_cost_per_1m"] = float(p.input_cost)
                if getattr(p, "output_cost", None) is not None:
                    _cand["output_cost_per_1m"] = float(p.output_cost)
                _cands.append(_cand)
            _route_kwargs: dict = {"strategy": _pol, "db_session": db}
            if org_id is not None:
                _route_kwargs["organization_id"] = org_id
            if _pol == "MANUAL":
                _route_kwargs["manual_model_id"] = str(model_id)
            _decision = ModelRouter().route(
                {
                    "intent": "ranking simulation",
                    "task_category": "general",
                    "required_capabilities": [],
                    "context_tokens_estimate": 10,
                    "complexity": 2,
                    "expected_deliverable": "simulation",
                    # ND-1: required TaskAnalysis field — omitting it made the
                    # dry-run raise ValidationError for every policy.
                    "execution_budget_usd": 1.0,
                },
                [],
                "BALANCED",
                None,
                _cands,
                **_route_kwargs,
            )
            router_pick = str(_decision.selected_model_id)
        except Exception as _exc:  # noqa: BLE001 - surfaced as note, simulation still returned
            router_note = f"dispatch router dry-run unavailable: {type(_exc).__name__}"
    out = []
    for idx, c in enumerate(ranked or []):
        _mid = getattr(c, "model_id", None)
        out.append(
            {
                "model_id": _mid,
                "name": getattr(c, "name", None),
                "score": getattr(c, "score", None),
                "components": getattr(c, "components", None),
                "expected_cost": getattr(c, "expected_cost", None),
                "expected_latency_ms": getattr(c, "expected_latency_ms", None),
                "confidence": getattr(c, "confidence", None),
                "assumptions": getattr(c, "assumptions", None),
                # ND-8: MANUAL without a model_id has no legitimate top-1.
                "is_ranking_pick": idx == 0 and router_note is None,
                "is_router_pick": router_pick is not None and str(_mid) == router_pick,
                "router_pick_model_id": router_pick,
                "router_note": router_note,
            }
        )
    return out


@router.get("/policies")
def list_intelligence_policies(user=Depends(require_admin), db: Session = Depends(get_db)):
    q = db.query(RoutingPolicy)
    if not _cross():
        orgs = _orgs(db, user)
        if orgs:
            q = q.filter(RoutingPolicy.organization_id.in_(orgs))
        else:
            q = q.filter(RoutingPolicy.organization_id.is_(None))
    out = []
    for p in q.order_by(RoutingPolicy.id).all():
        if not _visible_policy(db, p, user):
            continue
        weights = p.weights if isinstance(p.weights, dict) else {}
        version = weights.get("version") if isinstance(weights, dict) else None
        try:
            version = int(version) if version is not None else None
        except (TypeError, ValueError):
            version = None
        out.append(
            {
                "id": p.id,
                "name": p.name,
                "profile": (str(p.profile.value) if hasattr(p.profile, "value") else str(p.profile)),
                "weights": p.weights,
                "thresholds": p.thresholds,
                "is_default": bool(p.is_default),
                "is_active": bool(p.is_active),
                "version": version,
            }
        )
    return out


@router.put("/policies/{policy_id}", dependencies=[Depends(csrf_protect)])
def update_intelligence_policy(
    policy_id: int,
    body: dict[str, Any],
    request: Request,
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    p = db.get(RoutingPolicy, policy_id)
    if p is None or not _visible_policy(db, p, user):
        raise HTTPException(status_code=404, detail="Resource not found")

    # determine weights update
    new_weights = None
    if isinstance(body.get("weights"), dict):
        new_weights = dict(body["weights"])
    # top-level whitelist keys => weights
    top_weight = {k: v for k, v in body.items() if k in WEIGHT_KEYS}
    if top_weight:
        new_weights = new_weights or {}
        new_weights.update(top_weight)
    # thresholds
    new_thresholds = None
    if "thresholds" in body:
        new_thresholds = body.get("thresholds")

    if new_weights is not None:
        # validate keys
        unknown = set(new_weights.keys()) - WEIGHT_KEYS - {"version"}
        if unknown:
            raise HTTPException(status_code=400, detail=f"Unknown weight keys: {sorted(unknown)}")
        # merge with existing
        existing = p.weights if isinstance(p.weights, dict) else {}
        merged = dict(existing)
        merged.update(new_weights)
        # bump version
        v = merged.get("version", existing.get("version", 0))
        try:
            v = int(v) if v is not None else 0
        except (TypeError, ValueError):
            v = 0
        merged["version"] = v + 1
        p.weights = merged
    if new_thresholds is not None:
        p.thresholds = new_thresholds

    db.commit()
    db.refresh(p)

    try:
        from app.services.audit import log_event

        log_event(
            db,
            actor_user_id=getattr(user, "id", None),
            org_id=p.organization_id,
            action="intelligence.policy_update",
            resource_type="routing_policy",
            resource_id=p.id,
            metadata={"weights": p.weights, "thresholds": p.thresholds},
        )
    except Exception:
        pass
    try:
        from app.core.audit_hook import audit_event

        audit_event(
            db,
            "intelligence.policy_update",
            user_id=getattr(user, "id", None),
            organization_id=p.organization_id,
            details={"policy_id": p.id},
            resource_type="routing_policy",
            resource_id=p.id,
            request=request,
        )
    except Exception:
        pass

    weights = p.weights if isinstance(p.weights, dict) else {}
    version = weights.get("version")
    try:
        version = int(version) if version is not None else None
    except (TypeError, ValueError):
        version = None
    return {
        "id": p.id,
        "name": p.name,
        "profile": (str(p.profile.value) if hasattr(p.profile, "value") else str(p.profile)),
        "weights": p.weights,
        "thresholds": p.thresholds,
        "is_default": bool(p.is_default),
        "is_active": bool(p.is_active),
        "version": version,
    }


@router.get("/discovery")
def list_intelligence_discovery(user=Depends(require_admin), db: Session = Depends(get_db)):
    out = []
    for m, p in _visible_models(db, user):
        status = _model_status(m)
        if status in ("discovered", "experimental") or not bool(m.is_verified):
            out.append(_model_to_dict(db, m, p))
    return out


@router.post("/models/{model_id}/lifecycle")
def update_model_lifecycle(
    model_id: int,
    body: dict[str, Any],
    request: Request,
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    # tenant-safe fetch
    pairs = _visible_models(db, user)
    target = None
    for m, p in pairs:
        if m.id == model_id:
            target = m
            break
    if target is None:
        # try direct get_model style
        try:
            from app.api._tenant import get_model

            target = get_model(db, model_id, user)
        except Exception:
            target = None
    if target is None:
        raise HTTPException(status_code=404, detail="Resource not found")

    status_val = None
    if isinstance(body, dict):
        status_val = body.get("status")
    if not isinstance(status_val, str) or status_val not in VALID_LIFECYCLE:
        raise HTTPException(status_code=400, detail="Invalid status")

    # try column
    try:
        if hasattr(target, "lifecycle_status"):
            setattr(target, "lifecycle_status", status_val)
    except Exception:
        pass
    # fallback extra
    extra = target.extra if isinstance(target.extra, dict) else {}
    extra = dict(extra)
    extra["lifecycle_status"] = status_val
    extra["status"] = status_val
    target.extra = extra

    db.commit()
    db.refresh(target)

    try:
        from app.services.audit import log_event

        log_event(
            db,
            actor_user_id=getattr(user, "id", None),
            org_id=target.organization_id,
            action="intelligence.lifecycle_change",
            resource_type="model",
            resource_id=target.id,
            metadata={"status": status_val},
        )
    except Exception:
        pass
    try:
        from app.core.audit_hook import audit_event

        audit_event(
            db,
            "intelligence.lifecycle_change",
            user_id=getattr(user, "id", None),
            organization_id=target.organization_id,
            details={"model_id": target.id, "status": status_val},
            resource_type="model",
            resource_id=target.id,
            request=request,
        )
    except Exception:
        pass

    return {"id": target.id, "status": status_val, "lifecycle_status": status_val}


@router.get("/summary")
def intelligence_summary(user=Depends(require_admin), db: Session = Depends(get_db)):
    visible = _visible_models(db, user)
    models = [m for m, _ in visible]

    by_status: dict[str, int] = {}
    for m in models:
        st = _model_status(m)
        by_status[st] = by_status.get(st, 0) + 1

    # providers
    orgs = _orgs(db, user)
    cross = _cross()
    provider_q = db.query(Provider)
    if not cross and orgs:
        provider_q = provider_q.filter(Provider.organization_id.in_(orgs))
    elif not cross and not orgs:
        provider_q = provider_q.filter(Provider.organization_id.is_(None))
    providers = provider_q.all()
    healthy = sum(1 for p in providers if bool(p.is_healthy))
    total = len(providers)

    # benchmark samples count
    bench_samples = 0
    try:
        model_ids = {m.id for m in models}
        q = db.query(BenchmarkResult).join(BenchmarkRun, BenchmarkResult.run_id == BenchmarkRun.id)
        if model_ids:
            q = q.filter(BenchmarkRun.model_id.in_(model_ids))
        bench_samples = q.count()
    except Exception:
        bench_samples = 0

    # decisions last 7d
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    decisions_count = 0
    try:
        q = db.query(RoutingDecision)
        rows = q.all()
        for d in rows:
            if not _visible_decision(db, d, user):
                continue
            if d.created_at is None:
                continue
            created = d.created_at
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            if created >= cutoff:
                decisions_count += 1
    except Exception:
        decisions_count = 0

    return {
        "models_by_status": by_status,
        "models": {"by_status": by_status, "total": len(models)},
        "models_total": len(models),
        "providers": {"healthy": healthy, "total": total},
        "providers_healthy": healthy,
        "providers_total": total,
        "benchmark_samples": bench_samples,
        "benchmark_samples_total": bench_samples,
        "decisions_last_7d": decisions_count,
        "decisions_7d": decisions_count,
    }
