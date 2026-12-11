"""Semantic embedding provider tests (REAL_INTELLIGENCE_CONTRACT.md).

Covers: provider factory (default local, explicit hash test-only, unknown
raises), LSA fit+embed determinism, terminology-variance retrieval
(money-back/refund), version-mismatch exclusion + reindex repair,
tenant/project isolation, empty-corpus handling, OpenAI no-key health/error,
vector-column absence tolerance, eval metric computation.
"""

from __future__ import annotations

import os
import sys

import pytest

from app.core.security import hash_password
from app.models import Organization, OrganizationMember, Project, User
from app.services import retrieval as R
from app.services.embeddings_providers import (
    HashProvider,
    LsaProvider,
    OpenAIProvider,
    analyze,
    get_embedding_provider,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _make_user(db_session, email: str, slug: str):
    org = Organization(name="Org %s" % slug, slug=slug, is_active=True)
    db_session.add(org)
    db_session.flush()
    user = User(
        email=email,
        hashed_password=hash_password("pass"),
        is_active=True,
        is_admin=False,
        organization_id=org.id,
    )
    db_session.add(user)
    db_session.flush()
    org.owner_id = user.id
    db_session.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="member"))
    db_session.commit()
    db_session.refresh(user)
    db_session.refresh(org)
    return user, org


@pytest.fixture
def local():
    return LsaProvider()


@pytest.fixture(autouse=True)
def _isolate_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path / "storage"))


# ---------------------------------------------------------------- factory

@pytest.mark.mock
def test_factory_default_is_local(monkeypatch):
    monkeypatch.delenv("EMBEDDINGS_PROVIDER", raising=False)
    provider = get_embedding_provider()
    assert isinstance(provider, LsaProvider)
    assert provider.version == "local-lsa-v1"
    assert provider.dim == 256


@pytest.mark.mock
def test_factory_explicit_hash_labeled_test_only(monkeypatch):
    monkeypatch.setenv("EMBEDDINGS_PROVIDER", "hash")
    provider = get_embedding_provider()
    assert isinstance(provider, HashProvider)
    assert provider.version == "hashv1"
    assert provider.dim == 512
    vecs = provider.embed(["hello world"])
    assert len(vecs) == 1 and len(vecs[0]) == 512
    assert provider.embed(["hello world"]) == vecs  # deterministic
    assert provider.health()["ok"] is True


@pytest.mark.mock
def test_factory_unknown_raises_no_silent_fallback(monkeypatch):
    monkeypatch.setenv("EMBEDDINGS_PROVIDER", "word2vec")
    with pytest.raises(ValueError):
        get_embedding_provider()


# ---------------------------------------------------------------- LSA core

@pytest.mark.mock
def test_lsa_fit_embed_deterministic():
    corpus = [
        "Our refund policy allows reimbursements within thirty days.",
        "The recruitment pipeline covers sourcing and interviews.",
        "Paid time off requests need two weeks notice.",
    ]
    a = LsaProvider().fit(corpus).embed(["money back"])
    b = LsaProvider().fit(corpus).embed(["money back"])
    assert len(a[0]) == 256
    assert a == b


@pytest.mark.mock
def test_lsa_unfitted_embed_is_deterministic_tf_mode():
    p = LsaProvider()
    assert not p.fitted
    a = p.embed(["money back refund"])
    b = p.embed(["money back refund"])
    assert a == b and len(a[0]) == 256
    import math

    assert math.sqrt(sum(v * v for v in a[0])) == pytest.approx(1.0, abs=1e-6)


@pytest.mark.mock
def test_lsa_synonym_normalization():
    assert "refund" in analyze("Can I get my money back?")
    assert "recruit" in analyze("hiring engineers")
    assert "remote" in analyze("work from home policy")
    assert analyze("money back") != analyze("banana telescope")


@pytest.mark.mock
def test_lsa_empty_corpus_handled():
    p = LsaProvider().fit([])
    assert p.fitted
    vecs = p.embed(["anything"])
    assert vecs == [[0.0] * 256]
    assert p.embed([""]) == [[0.0] * 256]


@pytest.mark.mock
def test_lsa_missing_numpy_raises_clear_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "numpy", None)
    with pytest.raises(RuntimeError, match="numpy"):
        LsaProvider().fit(["some corpus text"])


# ---------------------------------------------------------------- retrieval

@pytest.mark.mock
def test_terminology_variance_money_back_finds_refund(db_session, local):
    u, org = _make_user(db_session, "var@t.com", "var-org")
    R.index_document(db_session, org.id, None, u.id, "refund-policy",
                     "Our refund policy allows reimbursements within thirty days of purchase.",
                     provider=local)
    R.index_document(db_session, org.id, None, u.id, "other",
                     "The deployment pipeline runs automated tests before each release.",
                     provider=local)
    hits = R.search(db_session, "can I get my money back?", org.id,
                    k=5, min_score=0.0, provider=LsaProvider())
    assert hits, "expected at least one hit"
    assert hits[0]["name"] == "refund-policy"
    assert hits[0]["provider"] == "local-lsa-v1"


@pytest.mark.mock
def test_results_carry_provider_label(db_session, local):
    u, org = _make_user(db_session, "lbl@t.com", "lbl-org")
    R.index_document(db_session, org.id, None, u.id, "d1",
                     "quantum banana telescope manual", provider=local)
    hits = R.search(db_session, "quantum banana telescope", org.id, provider=LsaProvider())
    assert hits and hits[0]["provider"] == "local-lsa-v1"


@pytest.mark.mock
def test_version_mismatch_excludes_chunks(db_session):
    u, org = _make_user(db_session, "mm@t.com", "mm-org")
    R.index_document(db_session, org.id, None, u.id, "d1",
                     "quantum banana telescope manual", provider=HashProvider())
    hits = R.search(db_session, "quantum banana telescope", org.id, provider=LsaProvider())
    assert hits == []
    status = R.needs_reindex(db_session, provider=LsaProvider(), org_id=org.id)
    assert status["total"] == 1 and status["mismatched"] == 1
    assert status["needs_reindex"] is True


@pytest.mark.mock
def test_reindex_repairs_and_is_idempotent(db_session):
    u, org = _make_user(db_session, "rx@t.com", "rx-org")
    R.index_document(db_session, org.id, None, u.id, "d1",
                     "quantum banana telescope manual", provider=HashProvider())
    first = R.reindex_org(db_session, org.id, provider=LsaProvider())
    assert first["reindexed"] == 1
    hits = R.search(db_session, "quantum banana telescope", org.id, provider=LsaProvider())
    assert len(hits) >= 1
    second = R.reindex_org(db_session, org.id, provider=LsaProvider())
    assert second["reindexed"] == 0  # idempotent rerun
    status = R.needs_reindex(db_session, provider=LsaProvider(), org_id=org.id)
    assert status["needs_reindex"] is False


@pytest.mark.mock
def test_tenant_isolation_local(db_session, local):
    ua, orga = _make_user(db_session, "la@t.com", "la-org")
    _ub, orgb = _make_user(db_session, "lb@t.com", "lb-org")
    R.index_document(db_session, orga.id, None, ua.id, "secret",
                     "quantum banana telescope vault", provider=local)
    assert R.search(db_session, "quantum banana telescope", orgb.id, provider=LsaProvider()) == []
    assert len(R.search(db_session, "quantum banana telescope", orga.id, provider=LsaProvider())) >= 1


@pytest.mark.mock
def test_project_isolation_local(db_session, local):
    u, org = _make_user(db_session, "lp@t.com", "lp-org")
    p1 = Project(organization_id=org.id, user_id=u.id, name="P1")
    p2 = Project(organization_id=org.id, user_id=u.id, name="P2")
    db_session.add_all([p1, p2])
    db_session.commit()
    R.index_document(db_session, org.id, p1.id, u.id, "d1",
                     "quantum banana telescope alpha", provider=local)
    assert R.search(db_session, "quantum banana telescope", org.id,
                    project_id=p2.id, provider=LsaProvider()) == []
    hits = R.search(db_session, "quantum banana telescope", org.id,
                    project_id=p1.id, provider=LsaProvider())
    assert len(hits) >= 1 and hits[0]["project_id"] == p1.id


@pytest.mark.mock
def test_search_empty_org_returns_empty(db_session):
    _u, org = _make_user(db_session, "eo@t.com", "eo-org")
    assert R.search(db_session, "anything at all", org.id, provider=LsaProvider()) == []


@pytest.mark.mock
def test_vector_column_absence_tolerated(db_session, local):
    from sqlalchemy import inspect as sa_inspect

    cols = [c["name"] for c in sa_inspect(db_session.get_bind()).get_columns("memory_chunks")]
    assert "embedding_vec" not in cols  # sqlite dev DB has no vector column
    u, org = _make_user(db_session, "vc@t.com", "vc-org")
    R.index_document(db_session, org.id, None, u.id, "d1",
                     "quantum banana telescope manual", provider=local)
    hits = R.search(db_session, "quantum banana telescope", org.id, provider=LsaProvider())
    assert len(hits) >= 1


# ---------------------------------------------------------------- openai

@pytest.mark.mock
def test_openai_no_key_health_false_and_clear_error(monkeypatch):
    monkeypatch.delenv("EMBEDDINGS_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    provider = OpenAIProvider()
    health = provider.health()
    assert health["ok"] is False and "EMBEDDINGS_API_KEY" in health["reason"]
    with pytest.raises(RuntimeError, match="EMBEDDINGS_API_KEY"):
        provider.embed(["hello"])


@pytest.mark.mock
def test_openai_label_includes_model(monkeypatch):
    monkeypatch.setenv("EMBEDDINGS_API_KEY", "sk-test")
    provider = OpenAIProvider(model="text-embedding-3-small")
    assert provider.version == "openai-text-embedding-3-small"
    assert provider.health()["ok"] is True


# ---------------------------------------------------------------- eval

@pytest.mark.mock
def test_eval_metrics_computed():
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import eval_retrieval

    report = eval_retrieval.evaluate("local", k=5)
    assert report["provider"] == "local-lsa-v1"
    assert report["n"] == 10
    assert 0.0 <= report["mrr"] <= 1.0
    assert 0.0 <= report["recall_at_k"] <= 1.0
    assert 0.0 <= report["precision_at_k"] <= 1.0
    assert report["recall_at_k"] >= 0.7
    assert all(q["rank"] is not None and q["rank"] <= 5 for q in report["per_query"])
