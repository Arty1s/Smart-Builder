from __future__ import annotations

import asyncio
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

try:
    from app.core.deps import get_current_user, get_db, require_admin
    from app.models import BenchmarkResult as _BR, BenchmarkRun as _BRun
    _DEPS_OK = True
except Exception:  # pragma: no cover - defensive
    _DEPS_OK = False
    get_current_user = None
    get_db = None
    require_admin = None

try:
    from app.services.benchmarks import (
        SUITE_VERSION,
        run_benchmark_job,
        production_results,
        resolve_or_create_suite,
    )
    _SVC_OK = True
except Exception as exc:  # pragma: no cover - defensive
    _SVC_OK = False
    _SVC_ERR = str(exc)
    SUITE_VERSION = "1.0"
    run_benchmark_job = None
    production_results = None
    resolve_or_create_suite = None

router = APIRouter(prefix="/benchmarks", tags=["benchmarks"])


class BenchmarkRunRequest(BaseModel):
    suite_id: Any = "default"
    model_ids: list[Any] = Field(default_factory=list)
    budget_cap: Optional[float] = None
    max_cost_usd: Optional[float] = None
    budget: Optional[float] = None
    categories: Optional[list[str]] = None
    required_capabilities: Optional[list[str]] = None
    max_tokens: int = 512
    organization_id: Optional[int] = None
    partition: Optional[str] = None
    calibration_ratio: float = 0.7
    split_seed: int = 0


def _require_service():
    if not _SVC_OK:
        logger = __import__("logging").getLogger("app.api.benchmarks")
        logger.exception("Benchmark service unavailable: %s", _SVC_ERR if "_SVC_ERR" in globals() else "unknown")
        raise HTTPException(status_code=501, detail="Benchmark service unavailable")


def _run_to_dict(run: Any, db: Session) -> dict[str, Any]:
    summary = getattr(run, "summary", None)
    if not isinstance(summary, dict):
        summary = {}
    # attach results count from db
    try:
        from app.models import BenchmarkResult

        rc = db.query(BenchmarkResult).filter(BenchmarkResult.run_id == run.id).count()
    except Exception:
        rc = None
    return {
        "id": run.id,
        "job_id": run.id,
        "run_id": run.id,
        "suite_id": getattr(run, "suite_id", None),
        "model_id": getattr(run, "model_id", None),
        "status": getattr(run, "status", None),
        "started_at": getattr(run, "started_at", None).isoformat() if getattr(run, "started_at", None) else None,
        "finished_at": getattr(run, "finished_at", None).isoformat() if getattr(run, "finished_at", None) else None,
        "summary": summary,
        "suite_version": summary.get("suite_version", SUITE_VERSION),
        "results_count": rc,
    }


@router.post("/run", status_code=status.HTTP_200_OK)
async def run_benchmarks(
    payload: BenchmarkRunRequest,
    user=Depends(require_admin) if _DEPS_OK else None,
    db: Session = Depends(get_db) if _DEPS_OK else None,
):
    _require_service()
    if db is None or user is None:
        raise HTTPException(status_code=501, detail="Auth/db unavailable")
    org_id = getattr(user, "organization_id", None)
    try:
        org_id = int(org_id) if org_id is not None else None
    except Exception:
        org_id = None
    if payload.organization_id is not None:
        from app.core.deps import assert_org_access

        org_id = assert_org_access(db, user, payload.organization_id)
    try:
        run = await run_benchmark_job(
            db,
            suite_id=payload.suite_id,
            model_ids=payload.model_ids,
            budget_cap=payload.budget_cap,
            max_cost_usd=payload.max_cost_usd,
            budget=payload.budget,
            categories=payload.categories,
            required_capabilities=payload.required_capabilities,
            max_tokens=payload.max_tokens,
            organization_id=org_id,
            user=user,
            partition=payload.partition,
            calibration_ratio=payload.calibration_ratio,
            split_seed=payload.split_seed,
        )
    except Exception as exc:
        import logging

        logging.getLogger("app.api.benchmarks").exception("Benchmark run failed: %s", exc)
        raise HTTPException(status_code=500, detail="Benchmark run failed")
    data = _run_to_dict(run, db)
    data["status"] = getattr(run, "status", None)
    return data


@router.get("/results")
def _list_benchmark_results_first(
    run_id: Optional[int] = Query(default=None),
    include_mock: bool = Query(default=True),
    production_only: bool = Query(default=False),
    limit: Optional[int] = Query(default=None),
    user=Depends(get_current_user) if _DEPS_OK else None,
    db: Session = Depends(get_db) if _DEPS_OK else None,
):
    return list_benchmark_results(run_id=run_id, include_mock=include_mock, production_only=production_only, limit=limit, user=user, db=db)


@router.get("/{run_id}")
def get_benchmark_run(
    run_id: int,
    user=Depends(get_current_user) if _DEPS_OK else None,
    db: Session = Depends(get_db) if _DEPS_OK else None,
):
    _require_service()
    if db is None or user is None:
        raise HTTPException(status_code=501, detail="Auth/db unavailable")
    try:
        from app.models import BenchmarkRun as BRun
    except Exception:
        raise HTTPException(status_code=501, detail="Models unavailable")
    run = db.get(BRun, int(run_id))
    if run is None:
        raise HTTPException(status_code=404, detail="Benchmark run not found")
    # tenant scoping via run organization? BenchmarkRun has no org; scope via suite
    try:
        from app.models import BenchmarkSuite

        suite = db.get(BenchmarkSuite, run.suite_id) if run.suite_id is not None else None
        org_id = getattr(suite, "organization_id", None) if suite is not None else None
    except Exception:
        org_id = None
    if org_id is not None:
        try:
            from app.api._tenant import user_org_ids

            if int(org_id) not in user_org_ids(db, user):
                raise HTTPException(status_code=404, detail="Benchmark run not found")
        except HTTPException:
            raise
        except Exception:
            pass
    data = _run_to_dict(run, db)
    # include results rows
    try:
        from app.models import BenchmarkResult

        rows = db.query(BenchmarkResult).filter(BenchmarkResult.run_id == run.id).all()
        data["results"] = [
            {
                "id": r.id,
                "run_id": r.run_id,
                "case_id": r.case_id,
                "score": r.score,
                "passed": r.passed,
                "latency_ms": r.latency_ms,
                "tokens_in": r.tokens_in,
                "tokens_out": r.tokens_out,
                "cost_estimate": float(r.cost_estimate) if r.cost_estimate is not None else None,
                "output": r.output,
                "error": r.error,
            }
            for r in rows
        ]
    except Exception:
        data["results"] = []
    return data


@router.get("/results")
def list_benchmark_results(
    run_id: Optional[int] = Query(default=None),
    include_mock: bool = Query(default=True),
    production_only: bool = Query(default=False),
    limit: Optional[int] = Query(default=None),
    user=Depends(get_current_user) if _DEPS_OK else None,
    db: Session = Depends(get_db) if _DEPS_OK else None,
):
    _require_service()
    if db is None or user is None:
        raise HTTPException(status_code=501, detail="Auth/db unavailable")
    exclude_mock = (not include_mock) or production_only
    if production_only:
        exclude_mock = True
    if exclude_mock:
        rows = production_results(db, run_id=run_id, include_mock=False, limit=limit)
    else:
        rows = production_results(db, run_id=run_id, include_mock=True, limit=limit)
    # tenant scoping: filter by suite org
    try:
        from app.models import BenchmarkRun as BRun, BenchmarkSuite

        allowed_orgs = None
        try:
            from app.api._tenant import user_org_ids

            allowed_orgs = user_org_ids(db, user)
        except Exception:
            allowed_orgs = {getattr(user, "organization_id", None)}
        filtered = []
        for r in rows:
            run = db.get(BRun, r.run_id)
            suite = db.get(BenchmarkSuite, run.suite_id) if run is not None and run.suite_id is not None else None
            org_id = getattr(suite, "organization_id", None) if suite is not None else None
            if org_id is None or (allowed_orgs and int(org_id) in allowed_orgs):
                filtered.append(r)
        rows = filtered
    except Exception:
        pass
    out = []
    for r in rows:
        out.append({
            "id": r.id,
            "run_id": r.run_id,
            "case_id": r.case_id,
            "score": r.score,
            "passed": r.passed,
            "latency_ms": r.latency_ms,
            "tokens_in": r.tokens_in,
            "tokens_out": r.tokens_out,
            "cost_estimate": float(r.cost_estimate) if r.cost_estimate is not None else None,
            "output": r.output,
            "error": r.error,
        })
    if limit is not None:
        out = out[: int(limit)]
    return out


@router.post("/{run_id}/cancel")
def cancel_benchmark_run(
    run_id: int,
    user=Depends(require_admin) if _DEPS_OK else None,
    db: Session = Depends(get_db) if _DEPS_OK else None,
):
    if db is None or user is None:
        raise HTTPException(status_code=501, detail="Auth/db unavailable")
    try:
        from app.models import BenchmarkRun as BRun
    except Exception:
        raise HTTPException(status_code=501, detail="Models unavailable")
    run = db.get(BRun, int(run_id))
    if run is None:
        raise HTTPException(status_code=404, detail="Benchmark run not found")
    run.status = "cancelled"
    run.finished_at = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
    db.commit()
    db.refresh(run)
    return {"id": run.id, "status": run.status, "cancelled": True}