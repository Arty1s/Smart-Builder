from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.deps import get_db

logger = logging.getLogger("app.api.health")

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz():
    return {"status": "ok"}


@router.get("/health")
def health():
    # Alias for generic health-checkers/monitors that default to /health.
    return {"status": "ok"}


@router.get("/readyz")
def readyz(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        db_status = "ok"
    except Exception as e:
        logger.exception("Database readiness check failed: %s", e)
        db_status = "error"
    return {"status": "ok" if db_status == "ok" else "degraded", "db": db_status}
