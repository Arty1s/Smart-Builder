"""Open, refresh and close alerts for the internal dashboard."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import PlatformAlert, User

logger = logging.getLogger("app.platform_alerts")

SEVERITY_RANK = {"warning": 1, "critical": 2}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def open_alert(db: Session, key: str) -> PlatformAlert | None:
    return db.query(PlatformAlert).filter(PlatformAlert.open_key == key).first()


def raise_alert(db: Session, key: str, severity: str, title: str, detail: str) -> PlatformAlert:
    """Open an alert, or refresh the open one. Admins are emailed when it opens or gets worse."""
    alert = open_alert(db, key)
    notify = False
    if alert is None:
        alert = PlatformAlert(
            key=key, open_key=key, severity=severity, title=title, detail=detail, last_seen_at=_now()
        )
        db.add(alert)
        try:
            db.commit()
            notify = True
        except IntegrityError:  # the other process opened it first
            db.rollback()
            alert = open_alert(db, key)
            if alert is None:
                raise
    if not notify:
        if SEVERITY_RANK.get(severity, 0) > SEVERITY_RANK.get(alert.severity, 0):
            notify = True
            alert.acknowledged_at = None  # worse than what was acknowledged
        alert.severity = severity
        alert.title = title
        alert.detail = detail
        alert.occurrences = (alert.occurrences or 0) + 1
        alert.last_seen_at = _now()
        db.commit()
    if notify:
        _email_admins(db, alert)
    return alert


def resolve(db: Session, alert: PlatformAlert) -> None:
    alert.open_key = None
    alert.resolved_at = _now()
    db.commit()


def resolve_key(db: Session, key: str) -> None:
    alert = open_alert(db, key)
    if alert is not None:
        resolve(db, alert)


def admin_emails(db: Session) -> list[str]:
    allowed = {e.strip().lower() for e in (settings.PLATFORM_ADMIN_EMAILS or "").split(",") if e.strip()}
    rows = db.query(User.email).filter(User.is_admin.is_(True), User.is_active.is_(True)).all()
    return sorted(e for (e,) in rows if e and (not allowed or e.lower() in allowed))


def _email_admins(db: Session, alert: PlatformAlert) -> None:
    """Best effort: does nothing until EMAIL_SMTP_HOST is configured."""
    from app.services import email

    subject = f"[{alert.severity.upper()}] {alert.title}"
    body = f"{alert.detail or ''}\n\nOpen the internal dashboard: Admin > Monitoring."
    for to in admin_emails(db):
        try:
            if not email.send(to, subject, body).get("sent"):
                return
        except Exception as exc:
            logger.warning("alert email failed: %s", type(exc).__name__)
            return


def alert_out(a: PlatformAlert) -> dict[str, Any]:
    def iso(dt: datetime | None) -> str | None:
        if dt is None:
            return None
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()

    return {
        "id": a.id,
        "key": a.key,
        "severity": a.severity,
        "title": a.title,
        "detail": a.detail,
        "occurrences": a.occurrences,
        "is_open": a.open_key is not None,
        "opened_at": iso(a.created_at),
        "last_seen_at": iso(a.last_seen_at),
        "acknowledged_at": iso(a.acknowledged_at),
        "resolved_at": iso(a.resolved_at),
    }
