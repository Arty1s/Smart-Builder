"""Watches OpenCode and raises an alert before, and when, it runs out.

Three sources, from most to least certain:

1. **Live plan meters.** ``GET https://opencode.ai/inference/go/v1/usage``
   returns how much of the 5-hour, weekly and monthly Go limits is used.
   Documented at https://opencode.ai/docs/go/ (Usage).
2. **Real answers to our own calls.** OpenCode has no balance API, but paid
   calls fail with HTTP 402 at zero credit, 401 for a bad key and 429 when a
   limit is hit. Adapters queue those in ``provider_signals``.
3. **Estimates** from top-ups and allowances entered under Operating costs,
   used only for keys that have no live plan meters.

Keys are only ever sent to opencode.ai and never returned or logged.
"""
from __future__ import annotations

import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import (
    Execution,
    ExecutionStatus,
    OperatingCost,
    PlatformAlert,
    Provider,
    ProviderCredential,
    UsageRecord,
)
from app.services.platform_alerts import open_alert, raise_alert, resolve, resolve_key
from app.services.provider_signals import drain, is_opencode_host

logger = logging.getLogger("app.opencode_monitor")

GO_USAGE_URL = "https://opencode.ai/inference/go/v1/usage"
METER_NAMES = {"rolling": "5-hour", "weekly": "weekly", "monthly": "monthly"}
RATE_LIMIT_QUIET = timedelta(hours=1)
SIGNAL_FLUSH_S = 15

_lock = threading.Lock()
_snapshot: dict[str, Any] = {"checked_at": None, "keys": []}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Keys
# ---------------------------------------------------------------------------
def _provider_key(db: Session, provider: Provider) -> str | None:
    from app.core.security import decrypt_credentials

    cred = db.query(ProviderCredential).filter(ProviderCredential.provider_id == provider.id).first()
    if cred is None or not cred.encrypted_blob:
        return None
    try:
        value = decrypt_credentials(cred.encrypted_blob)
    except Exception:
        return None
    if isinstance(value, dict):
        value = value.get("api_key")
    return str(value) if value else None


def configured_keys(db: Session) -> list[tuple[str, str]]:
    """``(label, key)`` for each distinct OpenCode key the platform uses."""
    found: list[tuple[str, str]] = []

    def add(label: str, key: str | None) -> None:
        key = (key or "").strip()
        if key and key not in {k for _, k in found}:
            found.append((label, key))

    add("Server key", os.getenv("OPENCODE_API_KEY"))
    add("Landing page trial key", os.getenv("TRIAL_API_KEY"))
    for p in db.query(Provider).filter(Provider.is_enabled.is_(True), Provider.is_mock.is_(False)).order_by(Provider.id):
        host = urlsplit(p.base_url or "").hostname
        # A self-hosted endpoint's key must not be sent to opencode.ai.
        if is_opencode_host(host) or ((p.kind or "").lower() == "opencode" and not host):
            add(f"{p.name} (provider {p.id})", _provider_key(db, p))
    return found


# ---------------------------------------------------------------------------
# Live plan meters
# ---------------------------------------------------------------------------
def fetch_go_usage(key: str) -> dict[str, Any]:
    """Ask OpenCode how much of the Go plan is used.

    ``state`` is ``live``, ``no_plan`` (valid key without Go, so pay as you
    go), ``bad_key`` or ``unreachable``.
    """
    try:
        r = httpx.get(GO_USAGE_URL, headers={"Authorization": f"Bearer {key}"}, timeout=10)
        if r.status_code == 401:
            return {"state": "bad_key", "meters": []}
        if r.status_code == 403:
            return {"state": "no_plan", "meters": []}
        r.raise_for_status()
        usage = r.json()["usage"]
        meters = [
            {
                "window": window,
                "percent": float(usage[window]["percent"]),
                "limited": usage[window]["status"] != "ok",
                "resets_at": usage[window].get("resetsAt"),
            }
            for window in METER_NAMES
            if window in usage
        ]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        logger.warning("OpenCode usage check failed: %s", type(exc).__name__)
        return {"state": "unreachable", "meters": []}
    return {"state": "live", "meters": meters}


def _reset_text(resets_at: str | None) -> str:
    try:
        when = datetime.fromisoformat(str(resets_at).replace("Z", "+00:00"))
    except ValueError:
        return ""
    return f" It resets on {when.strftime('%d %b at %H:%M')} UTC."


def _check_keys(db: Session) -> None:
    previous = {k["label"]: k for k in _snapshot["keys"]}
    threshold = settings.OPENCODE_ALERT_THRESHOLD * 100
    results = []
    active: set[str] = set()
    unknown_labels: set[str] = set()
    for label, key in configured_keys(db):
        result = {"label": label, **fetch_go_usage(key)}
        if result["state"] == "unreachable":
            # Keep the last known meters on screen, marked as stale.
            unknown_labels.add(label)
            result["meters"] = previous.get(label, {}).get("meters", [])
        results.append(result)

        if result["state"] == "bad_key":
            k = f"opencode:{label}:key"
            active.add(k)
            raise_alert(
                db, k, "critical", "OpenCode rejected our API key",
                f"{label} is no longer accepted, so every call that uses it fails. Create a new key in the OpenCode console and replace it.",
            )
        was_live = previous.get(label, {}).get("state") == "live"
        ended_key = f"opencode:{label}:plan"
        if result["state"] == "no_plan" and (was_live or open_alert(db, ended_key)):
            active.add(ended_key)
            raise_alert(
                db, ended_key, "critical", "The OpenCode Go plan has ended",
                f"{label} had a Go plan and no longer does. Calls now use pay-as-you-go credit, or fail if there is none.",
            )
        if result["state"] == "live":
            for m in result["meters"]:
                if not m["limited"] and m["percent"] < threshold:
                    continue
                name = METER_NAMES[m["window"]]
                k = f"opencode:{label}:{m['window']}"
                active.add(k)
                if m["limited"]:
                    severity, title = "critical", f"OpenCode has run out: {name} limit reached"
                    detail = (
                        f"{label} used its whole {name} allowance. Paid models stop until it resets, "
                        "unless Use balance is on in the OpenCode console."
                    )
                else:
                    severity, title = "warning", f"OpenCode is running low: {m['percent']:.0f}% of the {name} limit used"
                    detail = f"{label} is close to its {name} allowance."
                raise_alert(db, k, severity, title, detail + _reset_text(m["resets_at"]))

    # Close alerts that no longer apply, except for keys we could not check.
    for alert in db.query(PlatformAlert).filter(
        PlatformAlert.open_key.isnot(None), PlatformAlert.key.like("opencode:%")
    ).all():
        label = alert.key.split(":", 1)[1].rsplit(":", 1)[0]
        if alert.key not in active and label not in unknown_labels:
            resolve(db, alert)
    _snapshot["keys"] = results
    _snapshot["checked_at"] = _now().isoformat()


# ---------------------------------------------------------------------------
# Problems hit by real calls
# ---------------------------------------------------------------------------
def flush_signals(db: Session) -> None:
    for kind in dict.fromkeys(drain()):  # each kind once, in the order first seen
        if kind == "no_credit":
            raise_alert(
                db, "opencode-call:no_credit", "critical", "OpenCode has run out of credit",
                "A paid call was refused because the OpenCode balance is empty (HTTP 402). Add credit or turn on Auto top-up under Billing in the OpenCode console.",
            )
        elif kind == "auth":
            raise_alert(
                db, "opencode-call:auth", "critical", "OpenCode refused a call: key not accepted",
                "A model call was refused with HTTP 401. Check the key saved for the OpenCode provider and the server key.",
            )
        elif kind == "rate_limited":
            raise_alert(
                db, "opencode-call:rate_limited", "warning", "OpenCode is limiting our calls",
                "A model call was refused with HTTP 429, which means a plan limit, a free-model limit or too many calls at once.",
            )
        elif kind == "paid_ok":
            for k in ("no_credit", "auth"):
                resolve_key(db, f"opencode-call:{k}")
    limited = open_alert(db, "opencode-call:rate_limited")
    if limited is not None and _now() - _utc(limited.last_seen_at) > RATE_LIMIT_QUIET:
        resolve(db, limited)


# ---------------------------------------------------------------------------
# Estimates from hand-entered costs
# ---------------------------------------------------------------------------
def _metered_since(db: Session, start: datetime) -> float:
    ids = [
        p.id
        for p in db.query(Provider.id, Provider.kind, Provider.base_url).all()
        if (p.kind or "").lower() == "opencode" or is_opencode_host(urlsplit(p.base_url or "").hostname)
    ]
    if not ids:
        return 0.0
    total = (
        db.query(func.coalesce(func.sum(UsageRecord.cost_estimate), 0))
        .filter(UsageRecord.provider_id.in_(ids), UsageRecord.created_at >= start)
        .scalar()
    )
    return float(total or 0)


def estimated_balance(db: Session) -> dict[str, float] | None:
    """Credit left, worked out from the top-ups entered under Operating costs."""
    topups = (
        db.query(OperatingCost)
        .filter(
            OperatingCost.vendor == "opencode",
            OperatingCost.category == "topup",
            OperatingCost.billing_period == "one_time",
            OperatingCost.starts_on <= _now(),
        )
        .all()
    )
    added = sum(float(t.amount_usd or 0) for t in topups)
    if added <= 0:
        return None
    used = _metered_since(db, min(_utc(t.starts_on) for t in topups))
    return {"added_usd": round(added, 2), "used_usd": round(used, 2), "left_usd": round(added - used, 2)}


def _check_balance_estimate(db: Session) -> None:
    key = "opencode-balance:estimate"
    est = estimated_balance(db)
    on_plan = any(k["state"] == "live" for k in _snapshot["keys"])
    if est is None or on_plan or est["used_usd"] < est["added_usd"] * settings.OPENCODE_ALERT_THRESHOLD:
        resolve_key(db, key)
        return
    raise_alert(
        db, key, "warning", f"OpenCode credit is probably low: about ${max(est['left_usd'], 0):.2f} left",
        f"${est['added_usd']:.2f} of top-ups are entered and about ${est['used_usd']:.2f} has been used since the first one. "
        "This is an estimate, because OpenCode has no balance API. Check Billing in the OpenCode console.",
    )


# ---------------------------------------------------------------------------
# Failing runs
# ---------------------------------------------------------------------------
def _check_failing_runs(db: Session) -> None:
    rows = dict(
        db.query(Execution.status, func.count(Execution.id))
        .filter(
            Execution.updated_at >= _now() - timedelta(hours=1),
            Execution.status.in_([ExecutionStatus.FAILED, ExecutionStatus.COMPLETED]),
        )
        .group_by(Execution.status)
        .all()
    )
    failed = rows.get(ExecutionStatus.FAILED, 0)
    total = failed + rows.get(ExecutionStatus.COMPLETED, 0)
    if failed >= 5 and failed * 2 >= total:
        raise_alert(
            db, "runs:failing", "critical", f"{failed} of the last {total} runs failed",
            "At least half of the runs that finished in the past hour ended in an error. See Issues for the causes.",
        )
    else:
        resolve_key(db, "runs:failing")


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------
def run_check(db: Session) -> dict[str, Any]:
    with _lock:
        flush_signals(db)
        _check_keys(db)
        _check_balance_estimate(db)
        _check_failing_runs(db)
    return status(db)


def status(db: Session) -> dict[str, Any]:
    return {
        "checked_at": _snapshot["checked_at"],
        "keys": _snapshot["keys"],
        "estimated_balance": estimated_balance(db),
        "threshold": settings.OPENCODE_ALERT_THRESHOLD,
        "interval_s": settings.OPENCODE_MONITOR_INTERVAL_S,
    }


def start_background_monitor(*, poll: bool) -> Callable[[], None] | None:
    """Start the monitor thread and return a function that stops it.

    ``poll=True`` (the API) runs every check. ``poll=False`` (the worker) only
    turns problems hit by its own calls into alerts.
    """
    if not settings.OPENCODE_MONITOR_ENABLED or ":memory:" in settings.DATABASE_URL:
        return None
    from app.db import SessionLocal

    stop = threading.Event()
    interval = timedelta(seconds=max(60, settings.OPENCODE_MONITOR_INTERVAL_S))

    def loop() -> None:
        next_poll = _now()
        while not stop.is_set():
            db = SessionLocal()
            try:
                if poll and _now() >= next_poll:
                    next_poll = _now() + interval
                    run_check(db)
                else:
                    with _lock:
                        flush_signals(db)
            except Exception:
                logger.exception("OpenCode monitor check failed")
            finally:
                db.close()
            stop.wait(SIGNAL_FLUSH_S)

    threading.Thread(target=loop, name="opencode-monitor", daemon=True).start()
    return stop.set
