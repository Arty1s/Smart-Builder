"""Seed demo data for the AI orchestration platform.

DEMO DATA ONLY - not for production use.

Idempotent: safe to run multiple times. Creates:
  - a demo organization
  - an admin user (admin@example.com / admin123)
  - a basic routing policy
  - one mock provider with 3 mock models

No database side effects occur at import time; everything runs inside seed_demo().
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from passlib.context import CryptContext
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.models import (
    Base,
    Conversation,
    Entitlement,
    Model,
    ModelCapability,
    ModelPricing,
    OptimizationProfile,
    Organization,
    OrganizationMember,
    Project,
    Provider,
    RoutingPolicy,
    Tier,
    User,
)

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def _database_url() -> str:
    return os.environ.get("DATABASE_URL", "sqlite:///./data/app.db")


def seed_demo() -> None:
    env = (os.environ.get("ENV") or os.environ.get("APP_ENV") or "dev").strip().lower()
    if env in {"production", "prod"} and os.environ.get("SEED_ALLOW_PROD") != "1":
        raise RuntimeError("Refusing to seed demo data in production unless SEED_ALLOW_PROD=1")
    url = _database_url()
    if url.startswith("sqlite:///"):
        db_path = url.replace("sqlite:///", "", 1)
        parent = os.path.dirname(db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)

    engine = create_engine(url, future=True)
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        # Demo organization
        org = session.query(Organization).filter(Organization.slug == "demo").first()
        if org is None:
            org = Organization(
                name="Demo Organization (DEMO)",
                slug="demo",
                is_active=True,
            )
            session.add(org)
            session.flush()

        # Admin user
        user = session.query(User).filter(User.email == "admin@example.com").first()
        if user is None:
            user = User(
                email="admin@example.com",
                hashed_password=pwd_context.hash("admin123"),
                full_name="Demo Admin (DEMO)",
                is_active=True,
                is_admin=True,
                organization_id=org.id,
            )
            session.add(user)
            session.flush()

        # Membership
        member = (
            session.query(OrganizationMember)
            .filter(
                OrganizationMember.organization_id == org.id,
                OrganizationMember.user_id == user.id,
            )
            .first()
        )
        if member is None:
            session.add(
                OrganizationMember(
                    organization_id=org.id,
                    user_id=user.id,
                    role="admin",
                )
            )

        # Entitlement (ultra for demo)
        ent = (
            session.query(Entitlement)
            .filter(Entitlement.organization_id == org.id, Entitlement.user_id == user.id)
            .first()
        )
        if ent is None:
            session.add(
                Entitlement(
                    organization_id=org.id,
                    user_id=user.id,
                    tier=Tier.ULTRA,
                    allowed_modes=["SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI", "AUTO"],
                    limits={"demo": True},
                )
            )

        # Mock provider
        provider = (
            session.query(Provider)
            .filter(Provider.name == "DEMO Mock Provider", Provider.organization_id == org.id)
            .first()
        )
        if provider is None:
            provider = Provider(
                organization_id=org.id,
                name="DEMO Mock Provider",
                kind="mock",
                base_url=None,
                is_enabled=True,
                is_healthy=True,
                is_mock=True,
                extra={"demo": True},
            )
            session.add(provider)
            session.flush()

        # 3 mock models
        mock_models = [
            ("demo-mock-small", 8192, 0.10, 0.20),
            ("demo-mock-medium", 32768, 0.50, 1.00),
            ("demo-mock-large", 131072, 2.00, 4.00),
        ]
        for name, ctx, in_cost, out_cost in mock_models:
            model = (
                session.query(Model)
                .filter(Model.provider_id == provider.id, Model.name == name)
                .first()
            )
            if model is None:
                model = Model(
                    provider_id=provider.id,
                    organization_id=org.id,
                    name=name,
                    display_name=f"{name} (DEMO)",
                    is_enabled=True,
                    is_verified=True,
                    context_window=ctx,
                    max_output_tokens=ctx // 4,
                    supports_tools=True,
                    supports_vision=False,
                    extra={"demo": True},
                )
                session.add(model)
                session.flush()

                session.add(ModelCapability(model_id=model.id, capability="chat"))
                session.add(
                    ModelPricing(
                        model_id=model.id,
                        input_cost_per_1m=in_cost,
                        output_cost_per_1m=out_cost,
                        cached_cost_per_1m=in_cost / 2,
                        currency="USD",
                    )
                )

        # Basic routing policy
        policy = (
            session.query(RoutingPolicy)
            .filter(RoutingPolicy.name == "DEMO Default Policy", RoutingPolicy.organization_id == org.id)
            .first()
        )
        if policy is None:
            session.add(
                RoutingPolicy(
                    organization_id=org.id,
                    name="DEMO Default Policy",
                    profile=OptimizationProfile.BALANCED,
                    is_default=True,
                    is_active=True,
                    weights={"quality": 0.4, "reliability": 0.2, "cost": 0.2, "latency": 0.2},
                    thresholds={"min_quality": 0.5},
                )
            )

        session.commit()

        # Optional demo projects (DEMO ONLY, never seeded by default).
        # Enable with SKEPT_SEED_DEMO_PROJECTS=1. All rows are prefixed [Demo]
        # and scoped to the demo org so real accounts stay clean.
        if os.environ.get("SKEPT_SEED_DEMO_PROJECTS") == "1":
            seed_demo_projects(session, org, user)
            session.commit()

    print("Demo seed complete.")


DEMO_PROJECTS: list[dict] = [
    {
        "name": "[Demo] Marketing Website",
        "description": "Demo company landing page with pricing and FAQ.",
        "instructions": "Prefer concise copy. Match the Skept brand voice.",
        "type": "website",
        "icon": "globe",
        "is_favorite": True,
        "is_archived": False,
        "conversations": ["Homepage hero copy", "Pricing section draft"],
    },
    {
        "name": "[Demo] Usage Analytics",
        "description": "Demo dashboard for usage, costs and model mix.",
        "instructions": "Aggregate costs in USD. Never invent numbers.",
        "type": "data",
        "icon": "bar-chart-3",
        "is_favorite": False,
        "is_archived": False,
        "conversations": ["Q4 cost breakdown"],
    },
    {
        "name": "[Demo] LLM Routing Research",
        "description": "Demo study of routing strategies and trade-offs.",
        "instructions": "Cite sources. Mark estimates as estimates.",
        "type": "research",
        "icon": "flask-conical",
        "is_favorite": True,
        "is_archived": False,
        "conversations": ["Routing strategy notes", "Benchmark reading list"],
    },
    {
        "name": "[Demo] API Refactor",
        "description": "Demo cleanup of the billing endpoints.",
        "instructions": "Keep backward compatibility. Add tests for new code.",
        "type": "coding",
        "icon": "code",
        "is_favorite": False,
        "is_archived": False,
        "conversations": ["Refactor plan"],
    },
    {
        "name": "[Demo] Launch Blog Draft",
        "description": "Demo announcement post draft.",
        "instructions": "Short paragraphs. No hype words.",
        "type": "writing",
        "icon": "pen-line",
        "is_favorite": False,
        "is_archived": False,
        "conversations": [],
    },
    {
        "name": "[Demo] Old Prototype (archived)",
        "description": "Demo archived prototype for filter testing.",
        "instructions": None,
        "type": "application",
        "icon": "app-window",
        "is_favorite": False,
        "is_archived": True,
        "conversations": [],
    },
]


def seed_demo_projects(session: Session, org: Organization, user: User) -> None:
    """Create clearly-marked demo projects + conversations (idempotent)."""
    for spec in DEMO_PROJECTS:
        project = (
            session.query(Project)
            .filter(Project.organization_id == org.id, Project.name == spec["name"])
            .first()
        )
        if project is None:
            project = Project(
                organization_id=org.id,
                user_id=user.id,
                name=spec["name"],
                description=spec["description"],
                instructions=spec["instructions"],
                type=spec["type"],
                icon=spec["icon"],
                is_favorite=spec["is_favorite"],
                is_archived=spec["is_archived"],
            )
            session.add(project)
            session.flush()
        for title in spec.get("conversations", []):
            exists = (
                session.query(Conversation)
                .filter(
                    Conversation.organization_id == org.id,
                    Conversation.project_id == project.id,
                    Conversation.title == f"[Demo] {title}",
                )
                .first()
            )
            if exists is None:
                session.add(
                    Conversation(
                        organization_id=org.id,
                        user_id=user.id,
                        project_id=project.id,
                        title=f"[Demo] {title}",
                    )
                )


if __name__ == "__main__":
    seed_demo()
