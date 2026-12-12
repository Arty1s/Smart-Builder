"""Model profile construction -- evidence grounded, tenant aware."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.models import Model, ModelCapability, ModelPricing, Organization, Provider
from app.services.model_profile import ModelProfile, build_profiles


def _provider(db, name="provider-a", org_id=None, enabled=True, healthy=True):
    provider = Provider(
        name=name,
        kind="openai-compatible",
        organization_id=org_id,
        is_enabled=enabled,
        is_healthy=healthy,
    )
    db.add(provider)
    db.flush()
    return provider


def _model(db, provider, name, org_id=None, **kwargs):
    model = Model(provider_id=provider.id, organization_id=org_id, name=name, **kwargs)
    db.add(model)
    db.flush()
    return model


def _org(db, name):
    org = Organization(name=name, slug=name, is_active=True)
    db.add(org)
    db.flush()
    return org


def test_build_profile_from_db_with_pricing_and_children(db_session):
    provider = _provider(db_session)
    model = _model(
        db_session,
        provider,
        "gpt-x",
        display_name="GPT X",
        is_enabled=True,
        is_verified=True,
        context_window=128000,
        max_output_tokens=4096,
        supports_tools=True,
        supports_vision=True,
        extra={
            "capabilities": ["code"],
            "modalities": ["text", "image"],
            "benchmark": {"code": 0.9, "general": 0.8},
            "benchmark_samples": {"code": 120},
        },
    )
    db_session.add(ModelCapability(model_id=model.id, capability="reasoning"))
    db_session.add(
        ModelPricing(
            model_id=model.id,
            input_cost_per_1m=10.0,
            output_cost_per_1m=30.0,
            cached_cost_per_1m=2.5,
            currency="USD",
        )
    )
    db_session.commit()

    profiles = build_profiles(db_session)
    assert len(profiles) == 1
    profile = profiles[0]
    assert isinstance(profile, ModelProfile)
    assert (profile.model_id, profile.name, profile.display_name) == (model.id, "gpt-x", "GPT X")
    assert (profile.provider_id, profile.provider_name) == (provider.id, "provider-a")
    assert profile.context_window == 128000
    assert profile.max_output == 4096
    assert profile.input_cost == 10.0
    assert profile.output_cost == 30.0
    assert profile.cached_cost == 2.5
    assert profile.benchmark == {"code": 0.9, "general": 0.8}
    assert profile.benchmark_samples == {"code": 120}
    assert {"code", "reasoning", "tools", "vision"} <= profile.capabilities
    assert profile.modalities == {"text", "image"}
    assert profile.enabled is True and profile.healthy is True
    assert profile.extra["provider_enabled"] is True


def test_profile_without_pricing_never_invents_costs(db_session):
    provider = _provider(db_session)
    _model(db_session, provider, "unpriced", is_verified=True)
    db_session.commit()

    profile = build_profiles(db_session)[0]
    assert profile.input_cost is None
    assert profile.output_cost is None
    assert profile.cached_cost is None
    assert profile.pricing_verified_at is None
    assert profile.benchmark == {}
    assert profile.benchmark_samples == {}
    assert profile.capabilities == set()
    assert profile.modalities == set()


def test_status_inference_and_lifecycle_override(db_session):
    provider = _provider(db_session)
    active = _model(db_session, provider, "active", is_enabled=True, is_verified=True)
    discovered = _model(db_session, provider, "discovered", is_enabled=True, is_verified=False)
    disabled = _model(db_session, provider, "disabled", is_enabled=False, is_verified=True)
    deprecated = _model(
        db_session,
        provider,
        "deprecated",
        is_enabled=True,
        is_verified=True,
        extra={"lifecycle_status": "deprecated", "pricing_verified_at": "2026-01-02T00:00:00+00:00"},
    )
    db_session.commit()

    statuses = {profile.name: profile.status for profile in build_profiles(db_session)}
    assert statuses == {
        "active": "active",
        "discovered": "discovered",
        "disabled": "disabled",
        "deprecated": "deprecated",
    }
    deprecated_profile = next(p for p in build_profiles(db_session) if p.name == "deprecated")
    assert deprecated_profile.pricing_verified_at == "2026-01-02T00:00:00+00:00"
    assert active.id > 0 and discovered.id > 0 and disabled.id > 0


def test_capabilities_merge_rows_extra_and_derived_flags(db_session):
    provider = _provider(db_session)
    model = _model(
        db_session,
        provider,
        "rich",
        supports_tools=False,
        supports_vision=True,
        extra={
            "capabilities": ["code", "vision"],
            "supports_tools": True,
            "supports_streaming": True,
            "supports_structured": True,
            "capability_tags": ["math"],
        },
    )
    db_session.add(ModelCapability(model_id=model.id, capability="reasoning"))
    db_session.commit()

    profile = build_profiles(db_session)[0]
    assert {"code", "math", "reasoning", "tools", "vision", "structured", "streaming"} <= profile.capabilities
    assert profile.supports_tools is True
    assert "vision" in profile.capabilities and "image" in profile.modalities
    assert profile.supports_streaming is True
    assert profile.supports_structured is True


def test_modalities_from_extra_or_vision_flag(db_session):
    provider = _provider(db_session)
    _model(db_session, provider, "explicit", extra={"modalities": ["audio"]})
    _model(db_session, provider, "vision-only", supports_vision=True)
    db_session.commit()

    by_name = {profile.name: profile for profile in build_profiles(db_session)}
    assert by_name["explicit"].modalities == {"audio"}
    assert by_name["vision-only"].modalities == {"image"}
    assert by_name["vision-only"].capabilities >= {"vision"}


def test_tenant_org_filter_includes_global_and_owned_only(db_session):
    org_a = _org(db_session, "org-a")
    org_b = _org(db_session, "org-b")
    provider_a = _provider(db_session, "provider-a", org_id=org_a.id)
    provider_global = _provider(db_session, "provider-global")
    provider_b = _provider(db_session, "provider-b", org_id=org_b.id)
    _model(db_session, provider_a, "owned", org_id=org_a.id)
    _model(db_session, provider_global, "global")
    _model(db_session, provider_b, "other-org", org_id=org_b.id)
    _model(db_session, provider_b, "cross-tenant-model", org_id=org_a.id)
    db_session.commit()

    visible = {profile.name for profile in build_profiles(db_session, organization_id=org_a.id)}
    assert visible == {"owned", "global"}
    assert len(build_profiles(db_session)) == 4


def test_migration_0010_is_additive_and_idempotent(monkeypatch):
    versions = Path(__file__).resolve().parents[1] / "alembic" / "versions"
    path = versions / "0010_model_intelligence.py"
    spec = importlib.util.spec_from_file_location("migration_0010", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "0010_model_intelligence"
    assert module.down_revision == "0009_pgvector_memory"

    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(sa.text("CREATE TABLE models (id INTEGER PRIMARY KEY, name VARCHAR(255))"))
        monkeypatch.setattr(module, "op", Operations(MigrationContext.configure(connection)))
        module.upgrade()
        module.upgrade()  # second application must be a no-op
        inspector = sa.inspect(connection)
        columns = {column["name"] for column in inspector.get_columns("models")}
        assert {"lifecycle_status", "capability_tags", "release_info", "verified_at"} <= columns
        assert "model_outcomes" in inspector.get_table_names()
        outcome_indexes = {index["name"] for index in inspector.get_indexes("model_outcomes")}
        assert {
            "ix_model_outcomes_model_id",
            "ix_model_outcomes_domain",
            "ix_model_outcomes_created_at",
        } <= outcome_indexes
        module.downgrade()
        assert "model_outcomes" not in sa.inspect(connection).get_table_names()
        columns_after = {column["name"] for column in sa.inspect(connection).get_columns("models")}
        assert "lifecycle_status" not in columns_after
    engine.dispose()
