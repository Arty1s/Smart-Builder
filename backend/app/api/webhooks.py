"""Webhook endpoints (billing)."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.deps import get_db
from app.services import billing as billing_svc
from app.services.audit import log_event, redact_metadata

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
logger = logging.getLogger("skept.webhooks")


def _billing_event_model():
    try:
        from app.models import BillingEvent as BE

        return BE
    except Exception:
        return getattr(billing_svc, "BillingEvent", None)


def _verify_signature(signature: str | None, payload: Any, raw: bytes) -> bool:
    if not signature:
        return False
    secret = __import__("os").getenv("BILLING_WEBHOOK_SECRET", "")
    sig = signature.strip()
    if sig.lower().startswith("sha256="):
        sig = sig.split("=", 1)[1].strip()

    candidates = []
    try:
        candidates.append(json.dumps(payload, sort_keys=True, separators=(",", ":")))
    except Exception:
        pass
    try:
        candidates.append(json.dumps(payload))
    except Exception:
        pass
    try:
        candidates.append(raw.decode("utf-8"))
    except Exception:
        pass

    for cand in candidates:
        expected = hmac.new(secret.encode("utf-8"), cand.encode("utf-8"), hashlib.sha256).hexdigest()
        if hmac.compare_digest(expected, sig):
            return True
    return False


def _extract_event_id(payload: dict) -> str:
    for key in ("event_id", "id", "eventId", "eventID"):
        v = payload.get(key)
        if v is not None and str(v).strip() != "":
            return str(v)
    # deterministic fallback
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _find_subscription(db: Session, payload: dict):
    m = __import__("app.models", fromlist=["*"])
    Subscription = getattr(m, "Subscription", None)
    if Subscription is None:
        return None
    provider_ref = payload.get("subscription_id") or payload.get("provider_ref") or payload.get("provider_subscription_id")
    org_id = payload.get("organization_id") or payload.get("org_id")
    try:
        if provider_ref is not None:
            row = db.query(Subscription).filter(Subscription.provider_ref == provider_ref).first()
            if row is not None:
                return row
        if org_id is not None:
            row = db.query(Subscription).filter(Subscription.organization_id == int(org_id)).first()
            if row is not None:
                return row
    except Exception:
        pass
    return None


def _process_event(db: Session, payload: dict, event_type: str) -> None:
    BE = None
    m = __import__("app.models", fromlist=["*"])
    Subscription = getattr(m, "Subscription", None)
    Invoice = getattr(m, "Invoice", None) or getattr(billing_svc, "Invoice", None)
    Entitlement = getattr(m, "Entitlement", None)
    Tier = getattr(m, "Tier", None)

    org_id = payload.get("organization_id") or payload.get("org_id")
    try:
        org_id = int(org_id) if org_id is not None else None
    except (TypeError, ValueError):
        org_id = None

    Subscription = getattr(m, "Subscription", None)
    if org_id is not None and Subscription is not None:
        try:
            billing_svc._get_subscription(db, org_id)
        except Exception:
            pass

    if event_type in ("subscription.updated", "subscription.canceled"):
        sub = _find_subscription(db, payload)
        if sub is not None:
            if event_type == "subscription.canceled":
                try:
                    sub.status = "canceled"
                except Exception:
                    pass
                billing_svc._set_if_present(sub, "cancel_at_period_end", False)
            else:
                if "status" in payload:
                    try:
                        sub.status = payload["status"]
                    except Exception:
                        pass
                plan = payload.get("plan") or payload.get("tier")
                if plan is not None:
                    tier_str = billing_svc._normalize_plan(plan)
                    billing_svc._set_if_present(sub, "tier", billing_svc._tier_enum(tier_str))
                    if org_id is None:
                        org_id = getattr(sub, "organization_id", None)
                    try:
                        billing_svc._update_entitlements(db, int(org_id), tier_str)
                    except Exception:
                        pass
                if "current_period_end" in payload:
                    try:
                        cp = payload["current_period_end"]
                        if isinstance(cp, str):
                            cp = datetime.fromisoformat(cp.replace("Z", "+00:00"))
                        billing_svc._set_if_present(sub, "current_period_end", cp)
                    except Exception:
                        pass
                if "cancel_at_period_end" in payload:
                    billing_svc._set_if_present(sub, "cancel_at_period_end", bool(payload["cancel_at_period_end"]))
            db.flush()

    elif event_type == "invoice.paid":
        if Invoice is not None:
            try:
                inv = None
                ref = payload.get("invoice_id") or payload.get("provider_ref")
                if ref is not None and hasattr(Invoice, "provider_ref"):
                    inv = db.query(Invoice).filter(Invoice.provider_ref == ref).first()
                if inv is None:
                    inv = Invoice(
                        organization_id=org_id,
                        created_at=datetime.now(timezone.utc),
                    )
                    db.add(inv)
                billing_svc._set_if_present(inv, "organization_id", org_id)
                billing_svc._set_if_present(inv, "status", "paid")
                if "amount" in payload or "amount_eur" in payload:
                    amt = payload.get("amount_eur", payload.get("amount"))
                    billing_svc._set_if_present(inv, "amount_eur", amt)
                if "provider_ref" in payload or "invoice_id" in payload:
                    billing_svc._set_if_present(inv, "provider_ref", payload.get("provider_ref", payload.get("invoice_id")))
                db.flush()
            except Exception:
                logger.warning("invoice.paid webhook could not be persisted", exc_info=True)

    elif event_type == "invoice.payment_failed":
        if Invoice is not None:
            try:
                ref = payload.get("invoice_id") or payload.get("provider_ref")
                inv = None
                if ref is not None and hasattr(Invoice, "provider_ref"):
                    inv = db.query(Invoice).filter(Invoice.provider_ref == ref).first()
                if inv is None and org_id is not None:
                    # mark latest invoice for org as payment_failed (best-effort)
                    try:
                        inv = (
                            db.query(Invoice)
                            .filter(Invoice.organization_id == org_id)
                            .order_by(Invoice.id.desc())
                            .first()
                        )
                    except Exception:
                        inv = None
                if inv is not None:
                    billing_svc._set_if_present(inv, "status", "payment_failed")
                    db.flush()
            except Exception:
                pass
        # mark subscription status
        sub = _find_subscription(db, payload)
        if sub is None and org_id is not None:
            try:
                sub = db.query(Subscription).filter(Subscription.organization_id == org_id).first()
            except Exception:
                sub = None
        if sub is not None:
            try:
                sub.status = "payment_failed"
            except Exception:
                pass
            db.flush()


@router.post("/billing")
async def billing_webhook(request: Request, db: Session = Depends(get_db)):
    raw = await request.body()
    try:
        payload = await request.json()
    except Exception:
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            payload = {}
    if not isinstance(payload, dict):
        payload = {"data": payload}

    signature = request.headers.get("X-Billing-Signature") or request.headers.get("x-billing-signature")
    if not _verify_signature(signature, payload, raw):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid signature")

    event_id = _extract_event_id(payload)
    BE = _billing_event_model()
    if BE is not None:
        try:
            existing = db.query(BE).filter(BE.event_id == event_id).first()
        except Exception:
            existing = None
        if existing is not None:
            return {"duplicate": True}

    event_type = payload.get("type") or payload.get("event_type") or payload.get("event")

    try:
        _process_event(db, payload, str(event_type))
    except Exception:
        pass

    if BE is not None:
        try:
            row = BE(
                provider=str(payload.get("provider", "webhook")),
                event_id=event_id,
                type=str(event_type) if event_type is not None else None,
                payload=redact_metadata(payload),
                processed_at=datetime.now(timezone.utc),
                created_at=datetime.now(timezone.utc),
            )
            db.add(row)
        except Exception:
            pass

    log_event(db, action="billing.webhook", org_id=payload.get("organization_id") or payload.get("org_id"), metadata={"event_type": event_type, "event_id": event_id})
    db.commit()
    return {"status": "ok", "event_id": event_id}