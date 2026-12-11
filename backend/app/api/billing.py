"""Billing lifecycle HTTP API (test mode by default)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api._tenant import primary_org_id
from app.core.deps import get_current_user, get_db
def _invoice_model():
    try:
        from app.models import Invoice as InvoiceModel

        return InvoiceModel
    except Exception:
        pass
    try:
        from app.services import billing as _b

        return getattr(_b, "Invoice", None)
    except Exception:
        return None
from app.services import billing as billing_svc
from app.services.audit import log_event
from app.services.billing_provider import get_billing_provider

router = APIRouter(prefix="/billing", tags=["billing"])


class PlanRequest(BaseModel):
    plan: str


def _org_id(user, db) -> int:
    oid = primary_org_id(db, user)
    if oid is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No organization")
    return int(oid)


def _user_id(user) -> Optional[int]:
    try:
        return int(getattr(user, "id", None))
    except (TypeError, ValueError):
        return None


@router.get("/plans")
def list_plans(user=Depends(get_current_user), db: Session = Depends(get_db)):
    from app.services.billing import SKEPT_BASIC_EUR, SKEPT_PRO_EUR, SKEPT_ULTRA_EUR, TIER_MODES, TIER_PRICE_EUR

    order = ["BASIC", "PRO", "ULTRA"]
    plans = []
    for tier in order:
        price = TIER_PRICE_EUR.get(tier)
        if price is None:
            price = {"BASIC": SKEPT_BASIC_EUR, "PRO": SKEPT_PRO_EUR, "ULTRA": SKEPT_ULTRA_EUR}[tier]
        plans.append(
            {
                "name": tier,
                "plan": tier.lower(),
                "tier": tier,
                "price_eur": float(price),
                "modes": list(TIER_MODES.get(tier, [])),
                "provisional": True,
            }
        )
    return {"plans": plans, "provisional": True, "unvalidated": True}


@router.get("/subscription")
def get_subscription(user=Depends(get_current_user), db: Session = Depends(get_db)):
    org_id = _org_id(user, db)
    state = billing_svc.get_subscription_state(db, org_id)
    return state


@router.post("/subscribe")
def subscribe(payload: PlanRequest, user=Depends(get_current_user), db: Session = Depends(get_db)):
    org_id = _org_id(user, db)
    uid = _user_id(user)
    try:
        receipt = billing_svc.start_subscription(db, org_id, payload.plan)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    state = billing_svc.get_subscription_state(db, org_id)
    log_event(db, action="billing.subscribe", org_id=org_id, actor_user_id=uid, metadata={"plan": payload.plan, "test_mode": True})
    db.commit()
    return {"receipt": receipt, "subscription": state, "test_mode": True}


@router.post("/change-plan")
def change_plan(payload: PlanRequest, user=Depends(get_current_user), db: Session = Depends(get_db)):
    org_id = _org_id(user, db)
    uid = _user_id(user)
    try:
        receipt = billing_svc.change_plan(db, org_id, payload.plan)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    state = billing_svc.get_subscription_state(db, org_id)
    log_event(db, action="billing.change_plan", org_id=org_id, actor_user_id=uid, metadata={"plan": payload.plan, "test_mode": True})
    db.commit()
    return {"receipt": receipt, "subscription": state, "test_mode": True}


@router.post("/cancel")
def cancel(user=Depends(get_current_user), db: Session = Depends(get_db)):
    org_id = _org_id(user, db)
    uid = _user_id(user)
    try:
        receipt = billing_svc.cancel(db, org_id, at_period_end=True)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    state = billing_svc.get_subscription_state(db, org_id)
    log_event(db, action="billing.cancel", org_id=org_id, actor_user_id=uid, metadata={"test_mode": True})
    db.commit()
    return {"receipt": receipt, "subscription": state, "test_mode": True}


@router.post("/reactivate")
def reactivate(user=Depends(get_current_user), db: Session = Depends(get_db)):
    org_id = _org_id(user, db)
    uid = _user_id(user)
    try:
        receipt = billing_svc.reactivate(db, org_id)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    state = billing_svc.get_subscription_state(db, org_id)
    log_event(db, action="billing.reactivate", org_id=org_id, actor_user_id=uid, metadata={"test_mode": True})
    db.commit()
    return {"receipt": receipt, "subscription": state, "test_mode": True}


@router.get("/invoices")
def list_invoices(user=Depends(get_current_user), db: Session = Depends(get_db)):
    org_id = _org_id(user, db)
    InvoiceModel = _invoice_model()
    if InvoiceModel is None:
        return {"invoices": [], "provisional": True}
    try:
        rows = db.query(InvoiceModel).filter(InvoiceModel.organization_id == org_id).order_by(InvoiceModel.id.desc()).all()
    except Exception:
        rows = []
    out = []
    for r in rows:
        amount = getattr(r, "amount_eur", None)
        try:
            amount = float(amount) if amount is not None else 0.0
        except (TypeError, ValueError):
            amount = 0.0
        period_start = getattr(r, "period_start", None)
        period_end = getattr(r, "period_end", None)
        out.append(
            {
                "id": getattr(r, "id", None),
                "organization_id": getattr(r, "organization_id", None),
                "user_id": getattr(r, "user_id", None),
                "period_start": period_start.isoformat() if hasattr(period_start, "isoformat") and period_start is not None else period_start,
                "period_end": period_end.isoformat() if hasattr(period_end, "isoformat") and period_end is not None else period_end,
                "amount_eur": amount,
                "status": getattr(r, "status", None),
                "provider_ref": getattr(r, "provider_ref", None),
                "created_at": (
                    getattr(r, "created_at", None).isoformat()
                    if hasattr(getattr(r, "created_at", None), "isoformat")
                    else getattr(r, "created_at", None)
                ),
            }
        )
    return {"invoices": out, "provisional": True}


@router.get("/usage-summary")
def usage_summary(user=Depends(get_current_user), db: Session = Depends(get_db)):
    org_id = _org_id(user, db)
    return billing_svc.get_usage_summary(db, org_id)