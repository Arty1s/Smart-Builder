"""User feedback / satisfaction endpoints.

Mounted by the coordinator at prefix ``/feedback``.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api._tenant import get_execution
from app.core.deps import get_current_user, get_db
from app.models import ExecutionTask, Model, RoutingDecision
from app.services.feedback import model_outcomes, record_quality_feedback, satisfaction_stats

router = APIRouter(prefix="/feedback", tags=["feedback"])


class FeedbackCreate(BaseModel):
    execution_id: int
    rating: int | None = Field(default=None, ge=1, le=5)
    accepted: bool | None = None
    regenerated: bool = False
    corrected: bool = False
    comment: str | None = None


def _resolve_model_id(db: Session, execution_id: int) -> int | None:
    decision = (
        db.query(RoutingDecision)
        .filter(RoutingDecision.execution_id == execution_id)
        .order_by(RoutingDecision.id.desc())
        .first()
    )
    if decision is not None and getattr(decision, "selected_model_id", None) is not None:
        return int(decision.selected_model_id)

    task = (
        db.query(ExecutionTask)
        .filter(ExecutionTask.execution_id == execution_id)
        .order_by(ExecutionTask.id.desc())
        .first()
    )
    if task is not None and getattr(task, "assigned_model_id", None) is not None:
        return int(task.assigned_model_id)

    row = (
        db.execute(
            model_outcomes.select()
            .where(model_outcomes.c.execution_id == execution_id)
            .order_by(model_outcomes.c.id.desc())
        )
        .mappings()
        .first()
    )
    if row is not None and row.get("model_id") is not None:
        return int(row["model_id"])
    return None


def _resolve_domain(db: Session, execution_id: int) -> str | None:
    row = (
        db.execute(
            model_outcomes.select()
            .where(model_outcomes.c.execution_id == execution_id)
            .order_by(model_outcomes.c.id.desc())
        )
        .mappings()
        .first()
    )
    if row is not None:
        return row.get("domain")
    return None


@router.post("", status_code=status.HTTP_201_CREATED)
def submit_feedback(
    payload: FeedbackCreate,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    execution = get_execution(db, payload.execution_id, user)

    model_id = _resolve_model_id(db, execution.id)
    if model_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Model not found")

    domain = _resolve_domain(db, execution.id)

    created: list[dict[str, Any]] = []

    if payload.rating is not None:
        record_quality_feedback(
            db,
            execution_id=execution.id,
            model_id=model_id,
            domain=domain,
            outcome_kind="user",
            success=True,
            user_rating=payload.rating,
            accepted=None,
            regenerated=payload.regenerated,
            corrected=payload.corrected,
        )
        created.append({"outcome_kind": "user"})

    if payload.accepted is not None:
        record_quality_feedback(
            db,
            execution_id=execution.id,
            model_id=model_id,
            domain=domain,
            outcome_kind="acceptance",
            success=bool(payload.accepted),
            user_rating=None,
            accepted=payload.accepted,
            regenerated=payload.regenerated,
            corrected=payload.corrected,
        )
        created.append({"outcome_kind": "acceptance"})

    if payload.rating is None and payload.accepted is None and (
        payload.regenerated or payload.corrected or payload.comment
    ):
        record_quality_feedback(
            db,
            execution_id=execution.id,
            model_id=model_id,
            domain=domain,
            outcome_kind="user",
            success=True,
            user_rating=None,
            accepted=None,
            regenerated=payload.regenerated,
            corrected=payload.corrected,
        )
        created.append({"outcome_kind": "user"})

    return {
        "execution_id": execution.id,
        "model_id": model_id,
        "rating": payload.rating,
        "accepted": payload.accepted,
        "regenerated": payload.regenerated,
        "corrected": payload.corrected,
        "comment": payload.comment,
        "stored": created,
        "stats": satisfaction_stats(db, model_id),
    }


@router.get("/models/{model_id}/stats")
def get_model_satisfaction_stats(
    model_id: int,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    # V4-005: the model must be visible to the caller's tenant (global models
    # have organization_id NULL; admins may view any).  Otherwise 404 — never
    # leak another tenant's model existence or aggregates.
    from sqlalchemy import text as _text

    try:
        _row = db.execute(
            _text("SELECT organization_id FROM models WHERE id=:id"), {"id": model_id}
        ).first()
    except Exception:
        _row = None
    _is_admin = bool(getattr(user, "is_admin", False))
    if _row is None:
        # Outcome-only model id: scope to the caller's org outcomes; if the
        # caller has none for this model (and is not admin), 404 rather than
        # leaking another tenant's aggregates (V4-005).
        _scoped = satisfaction_stats(
            db, model_id, organization_id=None if _is_admin else getattr(user, "organization_id", None)
        )
        if not _is_admin and not _scoped.get("n_outcomes"):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="model not found")
        return _scoped
    _model_org = _row[0]
    if (
        _model_org is not None
        and not _is_admin
        and _model_org != getattr(user, "organization_id", None)
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="model not found")
    return satisfaction_stats(
        db, model_id, organization_id=None if _is_admin else getattr(user, "organization_id", None)
    )