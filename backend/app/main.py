from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.db import init_db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("app.main")

# Routers
from app.api.admin import router as admin_router
from app.api.platform_analytics import router as platform_analytics_router
from app.api.platform_monitor import router as platform_monitor_router
from app.api.my_usage import router as my_usage_router
from app.api.progress import router as progress_router
from app.api.cost_intelligence import router as cost_intelligence_router
from app.api.auth import router as auth_router
from app.api.conversations import router as conversations_router
from app.api.executions import router as executions_router
from app.api.health import router as health_router
from app.api.models_registry import router as models_router
from app.api.projects import router as projects_router
from app.api.providers import router as providers_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        init_db()
        logger.info("Database initialized")
    except Exception as exc:
        logger.warning("init_db failed: %s", exc)
    # worker recovery hook
    for modname in ("app.workers.runner", "workers.runner"):
        try:
            mod = __import__(modname, fromlist=["*"])
            fn = getattr(mod, "recovery_on_startup", None)
            if callable(fn):
                try:
                    from app.db import SessionLocal

                    store_cls = getattr(mod, "SqlAlchemyExecutionStore", None)
                    if store_cls is not None:
                        store = store_cls(SessionLocal)
                        fn(store)
                    else:
                        # fallback: in-memory store
                        store_cls2 = getattr(mod, "InMemoryExecutionStore", None)
                        if store_cls2 is not None:
                            fn(store_cls2())
                except Exception as exc:
                    logger.debug("Worker recovery call failed: %s", exc)
                logger.info("Worker recovery hook completed via %s", modname)
            break
        except Exception as exc:
            logger.debug("Worker recovery hook unavailable (%s): %s", modname, exc)
    stop_monitor = None
    try:
        from app.services.opencode_monitor import start_background_monitor

        stop_monitor = start_background_monitor(poll=True)
    except Exception as exc:  # monitoring must never break boot
        logger.warning("OpenCode monitor unavailable: %s", exc)
    yield
    if stop_monitor is not None:
        stop_monitor()


app = FastAPI(
    title=settings.APP_NAME,
    version="0.1.0",
    docs_url="/docs",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

# CORS
origins = [o.strip() for o in settings.CORS_ORIGINS.split(",")] if settings.CORS_ORIGINS else ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router)
app.include_router(auth_router)
app.include_router(projects_router)
app.include_router(conversations_router)
app.include_router(providers_router)
app.include_router(models_router)
app.include_router(executions_router)
app.include_router(admin_router)
app.include_router(platform_analytics_router)
app.include_router(platform_monitor_router)
app.include_router(my_usage_router)
app.include_router(progress_router)
app.include_router(cost_intelligence_router)
try:
    from app.api.benchmarks import router as benchmarks_router

    app.include_router(benchmarks_router)
except Exception as exc:  # benchmarks optional in minimal installs
    logger.warning("benchmarks router unavailable: %s", exc)

try:
    from app.api.artifacts import router as artifacts_router

    app.include_router(artifacts_router)
except Exception as exc:
    logger.warning("artifacts router unavailable: %s", exc)

# --- Architecture completion routers (wave 1) -------------------------------
for _mod, _name in (
    ("app.api.context", "context_router"),
    ("app.api.billing", "billing_router"),
    ("app.api.webhooks", "webhooks_router"),
    ("app.api.keys", "keys_router"),
    ("app.api.v1", "v1_router"),
    ("app.api.deliverables", "deliverables_router"),
    ("app.api.ws", "ws_router"),
    ("app.api.intelligence", "intelligence_router"),
    ("app.api.onboarding", "onboarding_router"),
    ("app.api.feedback", "feedback_router"),
    ("app.api.integrations", "integrations_router"),
    ("app.api.public", "public_router"),
    ("app.api.social", "social_router"),
    ("app.api.content", "content_router"),
    ("app.api.contact", "contact_router"),
    ("app.api.sharing", "sharing_router"),
):
    try:
        _module = __import__(_mod, fromlist=["router"])
        app.include_router(_module.router)
    except Exception as exc:  # optional modules must never break boot
        logger.warning("%s unavailable: %s", _mod, exc)

try:
    from app.core.body_limit import setup_body_limit

    setup_body_limit(app)
except Exception as exc:
    logger.warning("body limit middleware unavailable: %s", exc)

try:
    from app.api.ops import router as ops_router

    app.include_router(ops_router)
except Exception as exc:
    logger.warning("ops router unavailable: %s", exc)

try:
    from app.core.correlation import setup_correlation

    setup_correlation(app)
except Exception as exc:
    logger.warning("correlation middleware unavailable: %s", exc)

try:
    from app.services.audit_middleware import setup_audit_logging

    setup_audit_logging(app)
except Exception as exc:  # audit middleware must never break boot
    logger.warning("audit middleware unavailable: %s", exc)

try:
    from app.core.csrf_middleware import setup_csrf

    setup_csrf(app)
except Exception as exc:  # CSRF must never break boot; endpoints enforce individually too
    logger.warning("csrf middleware unavailable: %s", exc)


@app.get("/")
def root():
    return {"name": settings.APP_NAME, "status": "ok"}

