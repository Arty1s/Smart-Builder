"""Public, unauthenticated endpoints that power the marketing site.

* ``POST /public/route``  -- run Skept's real analyzer, strategy estimator and
  router on a visitor's prompt and return the decision.  No model is called,
  so this costs nothing.
* ``POST /public/try``    -- one short trial answer from a **$0 OpenCode
  model**.  Refuses (never charges) when no free model is available, when the
  per-visitor or global daily cap is reached, or when no key is configured.
* ``GET  /public/stats``  -- live aggregates for the landing page: enabled
  providers and models, completed runs, and the median measured saving versus
  single-model estimates once there are enough receipts to be meaningful.

Everything here is rate limited and returns only non-sensitive aggregates.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import statistics
import threading
import time
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.deps import get_db
from app.services.rate_limit import check_rate_limit

logger = logging.getLogger("app.api.public")

router = APIRouter(prefix="/public", tags=["public"])

DAY = 86_400

TRIAL_BASE_URL_ENV = "TRIAL_BASE_URL"
TRIAL_API_KEY_ENV = "TRIAL_API_KEY"
TRIAL_MODELS_ENV = "TRIAL_MODELS"
TRIAL_DAILY_CAP_ENV = "TRIAL_DAILY_CAP"
TRIAL_PER_VISITOR_ENV = "TRIAL_PER_VISITOR_PER_DAY"

DEFAULT_TRIAL_BASE_URL = "https://opencode.ai/zen/v1"
DEFAULT_TRIAL_MODELS = "big-pickle"
TRIAL_MAX_TOKENS = 700
PROMPT_MAX_CHARS = 2000
MIN_RECEIPTS_FOR_SAVINGS = 25

TRIAL_SYSTEM_PROMPT = (
    "You are Skept's free trial assistant on a landing page. Give a genuinely "
    "useful, well-structured answer in at most about 250 words using short "
    "Markdown (headings, bullets). If the task needs more (a full codebase, "
    "long report, files), deliver a strong first part or plan and say the full "
    "multi-model run is available after sign-up. Never ask follow-up questions."
)


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


def visitor_ip(request: Request) -> str:
    """Real client IP behind Cloudflare / Caddy.

    Proxy headers are only honoured when the direct peer is a private or
    loopback address (our own reverse proxy); a direct internet caller cannot
    spoof them.
    """
    peer = request.client.host if request.client else "unknown"
    try:
        trusted = ipaddress.ip_address(peer).is_private or ipaddress.ip_address(peer).is_loopback
    except ValueError:
        trusted = False
    if trusted:
        cf = request.headers.get("cf-connecting-ip")
        if cf:
            return cf.strip()
        xff = request.headers.get("x-forwarded-for")
        if xff:
            # Caddy appends the address it saw; the last hop is the one it vouches for.
            return xff.split(",")[-1].strip()
    return peer


class PromptIn(BaseModel):
    prompt: str = Field(min_length=3, max_length=PROMPT_MAX_CHARS)


def _clean(prompt: str) -> str:
    text_ = " ".join(prompt.split())
    if len(text_) < 3:
        raise HTTPException(status_code=422, detail="Describe your task in a few words.")
    return text_[:PROMPT_MAX_CHARS]


def _as_dict(obj: Any) -> dict[str, Any]:
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    return dict(getattr(obj, "__dict__", {}))


def _public_candidates(db: Session) -> list[dict]:
    from app.api.executions import _routing_candidates

    return [c for c in _routing_candidates(db) if not c.get("is_mock")]


# --------------------------------------------------------------------------- #
# /public/route
# --------------------------------------------------------------------------- #


@router.post("/route")
def public_route(payload: PromptIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    check_rate_limit(f"public-route:{visitor_ip(request)}", limit=30, window_seconds=3600)
    prompt = _clean(payload.prompt)

    from app.services.analyzer import TaskAnalyzer

    analysis = _as_dict(TaskAnalyzer().analyze(prompt))
    profile = analysis.get("task_profile") or {}
    candidates = _public_candidates(db)

    strategy: dict[str, Any] = {}
    try:
        from app.api.executions import _task_profile
        from app.services.strategy import select_strategy

        if candidates:
            strategy = _as_dict(select_strategy(_task_profile(analysis), candidates, policy="AUTO"))
    except Exception as exc:  # estimation is additive
        logger.info("public route strategy unavailable: %s", exc)

    picks: list[dict[str, Any]] = []
    explanation = ""
    estimated_cost = None
    if candidates:
        try:
            from app.services.router import ModelRouter

            decision = ModelRouter().route(analysis, None, "BALANCED", None, candidates)
            explanation = decision.explanation_human_readable or decision.rationale or ""
            estimated_cost = float(decision.estimated_cost)
            ranked = sorted(decision.candidates, key=lambda c: c.score, reverse=True)
            seen: set[str] = set()
            for c in ranked:
                if c.model_id in seen:
                    continue
                seen.add(c.model_id)
                if len(picks) >= 4:
                    break
                picks.append(
                    {
                        "model": c.model_id,
                        "score": round(float(c.score), 3),
                        "cost_estimate_usd": round(float(c.cost_estimate), 5),
                        "selected": c.model_id == decision.selected_model_id,
                    }
                )
        except Exception as exc:
            logger.info("public route ranking unavailable: %s", exc)

    return {
        "category": analysis.get("task_category"),
        "domain": profile.get("primary_domain") or analysis.get("task_category"),
        "complexity": analysis.get("complexity"),
        "capabilities": list(analysis.get("required_capabilities") or [])[:6],
        "deliverable": analysis.get("expected_deliverable"),
        "needs_validation": bool(profile.get("needs_validation") or analysis.get("needs_validation")),
        "mode": strategy.get("mode") or analysis.get("recommended_mode") or "SINGLE",
        "strategy_rationale": strategy.get("rationale"),
        "expected_quality": strategy.get("expected_quality"),
        "expected_cost_usd": strategy.get("expected_cost", estimated_cost),
        "expected_latency_s": strategy.get("expected_latency_s"),
        "models": picks,
        "explanation": explanation,
        "candidate_count": len(candidates),
    }


# --------------------------------------------------------------------------- #
# /public/try
# --------------------------------------------------------------------------- #

_free_cache: dict[str, Any] = {"at": 0.0, "ids": set()}
_free_lock = threading.Lock()


def _trial_config() -> tuple[str, str | None, list[str]]:
    base = (os.getenv(TRIAL_BASE_URL_ENV) or DEFAULT_TRIAL_BASE_URL).rstrip("/")
    key = os.getenv(TRIAL_API_KEY_ENV) or os.getenv("OPENCODE_API_KEY") or None
    models = [m.strip() for m in (os.getenv(TRIAL_MODELS_ENV) or DEFAULT_TRIAL_MODELS).split(",") if m.strip()]
    return base, key, models


def _int_env(name: str, default: int) -> int:
    try:
        return max(0, int(os.getenv(name) or default))
    except ValueError:
        return default


async def _free_model_ids(base: str) -> set[str]:
    """IDs the provider currently lists at $0 input and output (cached 10 min)."""
    with _free_lock:
        if time.time() - _free_cache["at"] < 600 and _free_cache["ids"]:
            return set(_free_cache["ids"])
    async with httpx.AsyncClient(timeout=10) as client:
        res = await client.get(f"{base}/models")
        res.raise_for_status()
        data = res.json().get("data") or []
    free: set[str] = set()
    for m in data:
        cost = ((m.get("cost") or {}).get("text") or {}) if isinstance(m, dict) else {}
        try:
            inp = float(((cost.get("input") or {}).get("price")))
            out = float(((cost.get("output") or {}).get("price")))
        except (TypeError, ValueError):
            continue
        if inp == 0 and out == 0 and m.get("id"):
            free.add(str(m["id"]))
    with _free_lock:
        _free_cache.update(at=time.time(), ids=set(free))
    return free


@router.post("/try")
async def public_try(payload: PromptIn, request: Request) -> dict[str, Any]:
    base, key, wanted = _trial_config()
    if not key:
        raise HTTPException(status_code=503, detail="trial_unavailable")
    prompt = _clean(payload.prompt)
    ip = visitor_ip(request)

    try:
        free = await _free_model_ids(base)
    except Exception as exc:
        logger.warning("trial model list failed: %s", exc)
        raise HTTPException(status_code=503, detail="trial_unavailable")
    models = [m for m in wanted if m in free]
    if not models:
        # Never fall back to a priced model.
        raise HTTPException(status_code=503, detail="trial_unavailable")

    # Per-visitor first, then the global cap, so one visitor can't drain it.
    check_rate_limit(f"public-try:{ip}", limit=_int_env(TRIAL_PER_VISITOR_ENV, 2), window_seconds=DAY)
    check_rate_limit("public-try:global", limit=_int_env(TRIAL_DAILY_CAP_ENV, 300), window_seconds=DAY)

    from app.services.providers.base import ChatRequest
    from app.services.providers.openai_compatible import OpenAICompatibleAdapter

    adapter = OpenAICompatibleAdapter(base_url=base, api_key=key, timeout=60, max_retries=0)
    last_error = ""
    for model in models:
        try:
            res = await adapter.chat(
                ChatRequest(
                    model=model,
                    messages=[
                        {"role": "system", "content": TRIAL_SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                    max_tokens=TRIAL_MAX_TOKENS,
                    temperature=0.4,
                )
            )
            content = (getattr(res, "content", None) or "").strip()
            if content:
                return {"model": model, "answer": content, "free": True}
        except Exception as exc:  # try the next free model
            last_error = type(exc).__name__
            logger.info("trial model %s failed: %s", model, last_error)
    raise HTTPException(status_code=503, detail="trial_unavailable")


# --------------------------------------------------------------------------- #
# /public/stats
# --------------------------------------------------------------------------- #

_stats_cache: dict[str, Any] = {"at": 0.0, "data": None}


@router.get("/stats")
def public_stats(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    check_rate_limit(f"public-stats:{visitor_ip(request)}", limit=60, window_seconds=60)
    if _stats_cache["data"] is not None and time.time() - _stats_cache["at"] < 300:
        return _stats_cache["data"]

    providers: list[str] = []
    model_count = 0
    runs = 0
    savings: list[float] = []
    try:
        providers = sorted(
            {
                str(r[0])
                for r in db.execute(
                    text(
                        "SELECT DISTINCT p.name FROM providers p JOIN models m ON m.provider_id = p.id "
                        "WHERE p.is_enabled = TRUE AND p.is_mock = FALSE AND m.is_enabled = TRUE"
                    )
                ).all()
            }
        )
        model_count = int(
            db.execute(
                text(
                    "SELECT COUNT(*) FROM models m JOIN providers p ON p.id = m.provider_id "
                    "WHERE m.is_enabled = TRUE AND p.is_enabled = TRUE AND p.is_mock = FALSE"
                )
            ).scalar()
            or 0
        )
        runs = int(
            db.execute(text("SELECT COUNT(*) FROM executions WHERE status = 'COMPLETED'")).scalar() or 0
        )
        for actual, cfs in db.execute(
            text("SELECT actual_cost_usd, counterfactuals FROM efficiency_reports WHERE actual_cost_usd IS NOT NULL")
        ).all():
            if isinstance(cfs, str):
                import json

                try:
                    cfs = json.loads(cfs)
                except ValueError:
                    cfs = None
            centrals = [
                float(c["cost_central_usd"])
                for c in (cfs or [])
                if isinstance(c, dict) and c.get("cost_central_usd") not in (None, 0)
            ]
            if centrals and actual is not None:
                ref = statistics.median(centrals)
                if ref > 0:
                    savings.append((ref - float(actual)) / ref)
    except Exception as exc:
        logger.info("public stats partial: %s", exc)

    data = {
        "providers": providers,
        "model_count": model_count,
        "completed_runs": runs,
        "receipts": len(savings),
        "median_saving_pct": round(statistics.median(savings) * 100)
        if len(savings) >= MIN_RECEIPTS_FOR_SAVINGS
        else None,
    }
    _stats_cache.update(at=time.time(), data=data)
    return data
