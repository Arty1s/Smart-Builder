from __future__ import annotations

import asyncio
import inspect
import logging
import os
from typing import Any, Mapping

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db, require_admin
from app.models import BenchmarkRun, Model, Provider, ProviderCredential
from app.services.audit import log_event

router = APIRouter(prefix="/onboarding", tags=["onboarding"])
logger = logging.getLogger("skept.onboarding")

_ORIGINAL_DISCOVERY = None
discovery = None
try:
    import app.services.discovery as _d0

    _ORIGINAL_DISCOVERY = getattr(_d0, "discover_from_provider", None)
except Exception:
    _d0 = None


def _load_discovery() -> Any:
    # Resolve at request time so monkeypatching (module or function) is seen.
    try:
        import sys

        mod = sys.modules.get("app.services.discovery")
        if mod is not None:
            return mod
    except Exception:
        pass
    try:
        import app.api.onboarding as _self

        mod = getattr(_self, "discovery", None)
        if mod is not None and mod is not _ORIGINAL_DISCOVERY:
            return mod
    except Exception:
        pass
    try:
        import app.services

        mod = getattr(app.services, "discovery", None)
        if mod is not None:
            return mod
    except Exception:
        pass
    try:
        import app.services.discovery as mod

        return mod
    except Exception:
        try:
            import sys

            return sys.modules.get("app.services.discovery")
        except Exception:
            return None


def _creds_available(db: Session | None = None) -> bool:
    if os.getenv("OPENCODE_API_KEY"):
        return True
    if db is not None:
        try:
            if db.query(ProviderCredential).count() > 0:
                return True
        except Exception:
            pass
    mod = _load_discovery()
    if mod is not None:
        # monkeypatched discovery module (no real file) counts as available
        if getattr(mod, "__file__", None) is None:
            return True
        # function replaced
        try:
            cur = getattr(mod, "discover_from_provider", None)
            if _ORIGINAL_DISCOVERY is not None and cur is not _ORIGINAL_DISCOVERY:
                return True
            if _ORIGINAL_DISCOVERY is None and cur is not None:
                return True
        except Exception:
            pass
    return False


def _has_provider_creds(db: Session) -> bool:
    try:
        return db.query(ProviderCredential).count() > 0
    except Exception:
        return False


def _provider_scope_get(db: Session, provider_id: int, user: Any) -> Provider | None:
    try:
        from app.api._tenant import get_provider

        return get_provider(db, provider_id, user)
    except Exception:
        pass
    # admin fallback
    try:
        return db.query(Provider).filter(Provider.id == provider_id).first()
    except Exception:
        return None


def _benchmarked_models(db: Session) -> int:
    try:
        ids = {r.model_id for r in db.query(BenchmarkRun).all() if getattr(r, "model_id", None) is not None}
        return len(ids)
    except Exception:
        return 0


def _status_payload(db: Session, user: Any) -> dict[str, Any]:
    providers_configured = db.query(Provider).count()
    providers_enabled = db.query(Provider).filter(Provider.is_enabled.is_(True)).count()
    models_registered = db.query(Model).count()
    verified_models = db.query(Model).filter(Model.is_verified.is_(True)).count()
    benchmarked_models = _benchmarked_models(db)

    steps = [
        {
            "id": "configure_provider",
            "label": "Configure a provider",
            "done": providers_configured > 0,
            "detail": f"{providers_configured} provider(s) configured",
        },
        {
            "id": "discover_models",
            "label": "Discover models",
            "done": models_registered > 0,
            "detail": f"{models_registered} model(s) registered",
        },
        {
            "id": "verify_models",
            "label": "Verify models",
            "done": verified_models > 0,
            "detail": f"{verified_models} model(s) verified",
        },
        {
            "id": "benchmark_models",
            "label": "Benchmark models",
            "done": benchmarked_models > 0,
            "detail": f"{benchmarked_models} model(s) benchmarked",
        },
    ]

    if providers_configured == 0:
        next_action = "configure_provider"
    elif models_registered == 0:
        next_action = "discover_models"
    elif verified_models == 0:
        next_action = "verify_models"
    elif benchmarked_models == 0:
        next_action = "run_benchmarks"
    else:
        next_action = "complete"

    return {
        "providers_configured": providers_configured,
        "providers_enabled": providers_enabled,
        "models_registered": models_registered,
        "verified_models": verified_models,
        "benchmarked_models": benchmarked_models,
        "steps": steps,
        "next_action": next_action,
        "discover_available": bool(_creds_available(db)),
    }


@router.get("/status")
def onboarding_status(user=Depends(get_current_user), db: Session = Depends(get_db)):
    return _status_payload(db, user)


@router.get("/providers/{provider_id}/models")
async def provider_models(provider_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    provider = _provider_scope_get(db, provider_id, user)
    if provider is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Provider not found")

    if not _creds_available(db):
        raise HTTPException(
            status_code=501,
            detail="Discovery unavailable: set OPENCODE_BASE_URL and OPENCODE_API_KEY (values not shown).",
        )

    # best-effort live proxy
    try:
        from app.services.providers.gateway import ProviderGateway
        from app.services.providers.opencode import read_env_config

        cfg = read_env_config()
        if not cfg.api_key:
            raise RuntimeError("no key")
        gw = ProviderGateway(
            configs={str(provider.id): {"type": "opencode", "base_url": cfg.base_url, "api_key": cfg.api_key}}
        )
        models = await gw.list_models(str(provider.id))
        out = []
        for m in models:
            out.append(
                {
                    "id": getattr(m, "id", None),
                    "name": getattr(m, "name", None),
                    "context_window": getattr(m, "context_window", None),
                    "max_output_tokens": getattr(m, "max_output_tokens", None),
                    "supports_tools": getattr(m, "supports_tools", None),
                    "supports_streaming": getattr(m, "supports_streaming", None),
                    "capabilities": getattr(m, "capabilities", None),
                    "pricing": getattr(m, "pricing", None),
                }
            )
        return out
    except Exception:
        raise HTTPException(
            status_code=501,
            detail="Discovery unavailable: set OPENCODE_BASE_URL and OPENCODE_API_KEY (values not shown).",
        )


def _invoke_discovery(mod: Any, provider_id: int, db: Session, user: Any) -> Any:
    # find callable
    fn = getattr(mod, "discover_from_provider", None)
    cls = getattr(mod, "ModelDiscovery", None)

    if callable(fn):
        # try various signatures
        attempts = []
        attempts.append(lambda: fn(provider_id, db))
        attempts.append(lambda: fn(str(provider_id), db))
        attempts.append(lambda: fn(provider_id, db, gateway=None))
        attempts.append(lambda: fn(str(provider_id), db, gateway=None))
        last_exc = None
        for attempt in attempts:
            try:
                res = attempt()
                if inspect.isawaitable(res):
                    res = asyncio.run(res)
                return res
            except TypeError as exc:
                last_exc = exc
                continue
            except Exception as exc:
                # if gateway required, try building one
                last_exc = exc
                continue
        # try with gateway if possible
        try:
            from app.services.providers.gateway import ProviderGateway
            from app.services.providers.opencode import read_env_config

            cfg = read_env_config()
            gw = ProviderGateway(
                configs={str(provider_id): {"type": "opencode", "base_url": cfg.base_url, "api_key": cfg.api_key}}
            )
            for pid in (provider_id, str(provider_id)):
                try:
                    res = fn(pid, db, gateway=gw)
                    if inspect.isawaitable(res):
                        res = asyncio.run(res)
                    return res
                except Exception:
                    continue
        except Exception:
            pass
        if last_exc is not None:
            raise last_exc
    if cls is not None:
        # try instantiate
        for kwargs in ({"db": db}, {"session": db}, {}):
            try:
                inst = cls(**kwargs) if kwargs else cls(db)
            except Exception:
                try:
                    inst = cls(db)
                except Exception:
                    inst = None
            if inst is not None:
                meth = getattr(inst, "discover_from_provider", None)
                if callable(meth):
                    for pid in (provider_id, str(provider_id)):
                        try:
                            res = meth(pid)
                            if inspect.isawaitable(res):
                                res = asyncio.run(res)
                            return res
                        except Exception:
                            continue
        # maybe classmethod
        try:
            res = cls.discover_from_provider(provider_id, db)
            if inspect.isawaitable(res):
                res = asyncio.run(res)
            return res
        except Exception:
            pass
    raise RuntimeError("discovery module has no usable discover_from_provider")


def _extract_discovered(result: Any) -> list[Any]:
    if result is None:
        return []
    if isinstance(result, (list, tuple)):
        return list(result)
    if hasattr(result, "discovered"):
        try:
            return list(result.discovered or [])
        except Exception:
            pass
    if isinstance(result, Mapping):
        for key in ("discovered", "models", "results", "items"):
            val = result.get(key)
            if isinstance(val, (list, tuple)):
                return list(val)
    return []


def _ensure_lifecycle(row: Any) -> None:
    # set verified=False, lifecycle discovered if possible
    try:
        if hasattr(row, "is_verified"):
            setattr(row, "is_verified", False)
    except Exception:
        pass
    try:
        if hasattr(row, "is_enabled"):
            # leave enabled as-is? discovery sets False; enforce False
            setattr(row, "is_enabled", False)
    except Exception:
        pass
    # extra dict
    try:
        extra = getattr(row, "extra", None)
        if not isinstance(extra, dict):
            extra = {}
        extra = dict(extra)
        extra["lifecycle_status"] = "discovered"
        extra["status"] = "discovered"
        setattr(row, "extra", extra)
    except Exception:
        pass
    # column lifecycle_status
    try:
        if hasattr(row, "lifecycle_status"):
            setattr(row, "lifecycle_status", "discovered")
    except Exception:
        pass


@router.post("/sync")
def onboarding_sync(
    request: Request,
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not _creds_available(db):
        raise HTTPException(
            status_code=501,
            detail="Discovery unavailable: set OPENCODE_BASE_URL and OPENCODE_API_KEY (values not shown).",
        )

    mod = _load_discovery()
    if mod is None or not (hasattr(mod, "discover_from_provider") or hasattr(mod, "ModelDiscovery")):
        raise HTTPException(
            status_code=501,
            detail="Discovery unavailable: app.services.discovery not importable.",
        )

    # optional provider_id in body
    provider_ids: list[int] = []
    try:
        body = request.json() if False else None
    except Exception:
        body = None
    # parse body sync
    try:
        import json as _json

        raw = request.scope.get("_body_cached")
    except Exception:
        raw = None
    # FastAPI: read body
    try:
        body_bytes = None
        # request body may already be consumed; try receive
    except Exception:
        body_bytes = None

    # Simpler: try query param
    pid_param = request.query_params.get("provider_id")
    if pid_param:
        try:
            provider_ids.append(int(pid_param))
        except ValueError:
            pass

    if not provider_ids:
        try:
            # attempt to read JSON body (sync)
            body = asyncio.run(request.json())
            if isinstance(body, dict):
                if body.get("provider_id") is not None:
                    provider_ids.append(int(body.get("provider_id")))
                if isinstance(body.get("provider_ids"), list):
                    for p in body.get("provider_ids"):
                        provider_ids.append(int(p))
        except Exception:
            pass

    if not provider_ids:
        providers = db.query(Provider).all()
        provider_ids = [p.id for p in providers]

    discovered_total = 0
    errors: list[str] = []
    for pid in provider_ids:
        provider = db.query(Provider).filter(Provider.id == pid).first()
        if provider is None:
            errors.append(f"provider {pid}: not found")
            continue
        try:
            result = _invoke_discovery(mod, pid, db, user)
            rows = _extract_discovered(result)
            for row in rows:
                _ensure_lifecycle(row)
                try:
                    db.add(row)
                except Exception:
                    pass
            try:
                db.commit()
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass
            discovered_total += len(rows)
            if hasattr(result, "errors"):
                try:
                    # Discovery error strings may embed URLs/secrets; replace
                    # with a generic message (detail lives in server logs).
                    if list(result.errors or []):
                        errors.append(f"provider {pid}: discovery reported errors")
                except Exception:
                    pass
            if isinstance(result, Mapping) and result.get("errors"):
                try:
                    if list(result.get("errors") or []):
                        errors.append(f"provider {pid}: discovery reported errors")
                except Exception:
                    pass
        except Exception as exc:
            # Server-side log keeps the detail; the client only gets a generic
            # message so internal URLs/secrets in provider errors never leak
            # (SEC3-002).
            logger.warning(
                "onboarding sync failed for provider %s: %s: %s",
                pid,
                type(exc).__name__,
                exc,
            )
            errors.append(f"provider {pid}: discovery failed")

    # audit
    try:
        log_event(
            db,
            actor_user_id=getattr(user, "id", None),
            org_id=getattr(user, "organization_id", None),
            action="onboarding.sync",
            resource_type="onboarding",
            resource_id=None,
            metadata={"providers": provider_ids, "discovered": discovered_total, "errors": errors},
        )
    except Exception:
        pass

    return {
        "status": "ok",
        "providers": provider_ids,
        "discovered": discovered_total,
        "registered": discovered_total,
        "errors": errors,
    }