"""Context Builder / memory tests (Team1, exclusive file).

Covers: determinism, chunking, index+search, tenant isolation, project
filter, delete cascade, budget enforcement, untrusted wrapper, history
ordering, instructions priority, API auth/CRUD/404/oversize, preview sane.
"""

from __future__ import annotations

import json
import math

import pytest

from app.main import app as _app
from app.api.context import router as _context_router

if not any(
    getattr(r, "path", "").startswith("/projects/{project_id}/documents")
    for r in _app.routes
):
    _app.include_router(_context_router)

from app.core.security import hash_password  # noqa: E402
from app.models import Conversation, Message, Organization, OrganizationMember, Project, User  # noqa: E402
from app.services import retrieval as R  # noqa: E402
from app.services.context_builder import ContextBuilder, sanitize_untrusted  # noqa: E402
from app.services.embeddings import EMBEDDING_VERSION, cosine, embed, embed_batch  # noqa: E402


# ---------------------------------------------------------------- helpers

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


def _login(client, email: str):
    r = client.post("/auth/login", json={"email": email, "password": "pass"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer %s" % r.json()["access_token"]}


def _project(db_session, org, owner, **kw):
    p = Project(
        organization_id=org.id,
        user_id=owner.id,
        name=kw.get("name", "P"),
        description=kw.get("description"),
        instructions=kw.get("instructions"),
    )
    db_session.add(p)
    db_session.commit()
    db_session.refresh(p)
    return p


# ---------------------------------------------------------------- embeddings

@pytest.mark.mock
def test_embed_deterministic_and_normalized():
    a = embed("hello world context builder")
    b = embed("hello world context builder")
    assert len(a) == 512
    assert a == b
    norm = math.sqrt(sum(v * v for v in a))
    assert norm == pytest.approx(1.0, abs=1e-6)
    assert EMBEDDING_VERSION == "hashv1"


@pytest.mark.mock
def test_embed_cosine_self_and_distinct():
    a = embed("quantum banana telescope")
    assert cosine(a, a) == pytest.approx(1.0, abs=1e-6)
    c = embed("entirely different words about accountingzzzz")
    assert cosine(a, c) < 1.0
    assert cosine([], a) == 0.0
    assert cosine(embed(""), embed("")) == 0.0


@pytest.mark.mock
def test_embed_batch_matches_single():
    texts = ["alpha beta", "gamma delta epsilon", ""]
    assert embed_batch(texts) == [embed(t) for t in texts]


# ---------------------------------------------------------------- chunking

@pytest.mark.mock
def test_chunking_max_and_overlap():
    content = " ".join("Sentence number %d about zebras." % i for i in range(120))
    chunks = R.chunk_text(content)
    assert len(chunks) > 1
    for c in chunks:
        assert len(c) <= R.CHUNK_CHARS + R.CHUNK_OVERLAP
        assert len(c) > 0
    # consecutive chunks share context (overlap tail of previous appears in next)
    shared = 0
    for prev, nxt in zip(chunks, chunks[1:]):
        tail = prev[-R.CHUNK_OVERLAP :]
        if any(tail[i : i + 20] in nxt for i in range(0, len(tail) - 20, 10)):
            shared += 1
    assert shared >= 1


# ---------------------------------------------------------------- retrieval

@pytest.mark.mock
def test_index_and_search_hit(db_session):
    user, org = _make_user(db_session, "hit@t.com", "hit-org")
    doc = R.index_document(
        db_session, org.id, None, user.id, "doc1", "quantum banana telescope manual", "text/plain", "upload"
    )
    assert doc.id is not None
    assert doc.token_count == len("quantum banana telescope manual") // 4
    hits = R.search(db_session, "quantum banana telescope", org.id, k=8)
    assert len(hits) >= 1
    top = hits[0]
    assert top["document_id"] == doc.id
    assert top["name"] == "doc1"
    assert top["score"] >= 0.15
    assert "embedding" not in top
    assert top["project_id"] is None


@pytest.mark.mock
def test_tenant_isolation_org_b_cannot_retrieve_a(db_session):
    ua, orga = _make_user(db_session, "ta@t.com", "ta-org")
    ub, orgb = _make_user(db_session, "tb@t.com", "tb-org")
    R.index_document(db_session, orga.id, None, ua.id, "secret", "quantum banana telescope vault", "text/plain", "s")
    hits_b = R.search(db_session, "quantum banana telescope", orgb.id, k=8)
    assert hits_b == []
    hits_a = R.search(db_session, "quantum banana telescope", orga.id, k=8)
    assert len(hits_a) >= 1


@pytest.mark.mock
def test_project_filter(db_session):
    u, org = _make_user(db_session, "pf@t.com", "pf-org")
    p1 = _project(db_session, org, u, name="P1")
    p2 = _project(db_session, org, u, name="P2")
    R.index_document(db_session, org.id, p1.id, u.id, "d1", "quantum banana telescope alpha", "text/plain", "s")
    assert R.search(db_session, "quantum banana telescope", org.id, project_id=p2.id) == []
    hits = R.search(db_session, "quantum banana telescope", org.id, project_id=p1.id)
    assert len(hits) >= 1
    assert hits[0]["project_id"] == p1.id


@pytest.mark.mock
def test_delete_document_cascades_chunks(db_session):
    u, org = _make_user(db_session, "del@t.com", "del-org")
    content = " ".join("chunkable sentence %d about memory." % i for i in range(60))
    doc = R.index_document(db_session, org.id, None, u.id, "big", content, "text/plain", "s")
    n = db_session.query(R.MemoryChunk).filter(R.MemoryChunk.document_id == doc.id).count()
    assert n >= 1
    assert R.delete_document(db_session, doc.id, org.id) is True
    assert db_session.query(R.MemoryChunk).filter(R.MemoryChunk.document_id == doc.id).count() == 0
    assert R.delete_document(db_session, doc.id, org.id) is False


# ---------------------------------------------------------------- context builder

@pytest.mark.mock
def test_budget_enforcement_and_excluded_reasons(db_session):
    u, org = _make_user(db_session, "bud@t.com", "bud-org")
    p = _project(db_session, org, u, name="P", instructions="x" * 400)
    bundle = ContextBuilder.build(db_session, user=u, task="do things", budget_tokens=10, project_id=p.id)
    assert bundle.tokens_used <= 10
    assert len(bundle.excluded) >= 1
    assert all("reason" in e and "kind" in e for e in bundle.excluded)


@pytest.mark.mock
def test_untrusted_wrapper_present_and_clean(db_session):
    u, org = _make_user(db_session, "uw@t.com", "uw-org")
    p = _project(db_session, org, u, name="P")
    R.index_document(db_session, org.id, p.id, u.id, "evil\x00doc", "quantum banana telescope\x01 payload", "text/plain", "s")
    bundle = ContextBuilder.build(
        db_session, user=u, task="quantum banana telescope", budget_tokens=3000, project_id=p.id
    )
    assert bundle.memory_used is True
    mem = [s for s in bundle.segments if s["kind"] == "memory"]
    assert mem
    assert '<untrusted_document name="' in mem[0]["text"]
    assert "</untrusted_document>" in mem[0]["text"]
    assert "\x00" not in bundle.text and "\x01" not in bundle.text


@pytest.mark.mock
def test_history_ordering_newest_first_fill(db_session):
    u, org = _make_user(db_session, "his@t.com", "his-org")
    p = _project(db_session, org, u, name="P")
    conv = Conversation(organization_id=org.id, user_id=u.id, project_id=p.id, title="c")
    db_session.add(conv)
    db_session.commit()
    db_session.refresh(conv)
    for i in range(5):
        db_session.add(Message(conversation_id=conv.id, role="user", content="message number %d " % i + "x" * 120))
    db_session.commit()
    full = ContextBuilder.build(
        db_session, user=u, task="summarize", budget_tokens=3000,
        project_id=p.id, conversation_id=conv.id, include_retrieval=False,
    )
    positions = [full.text.index("message number %d" % i) for i in range(5)]
    assert positions == sorted(positions)
    tiny = ContextBuilder.build(
        db_session, user=u, task="summarize", budget_tokens=40,
        project_id=p.id, conversation_id=conv.id, include_retrieval=False,
    )
    kept = [s for s in tiny.segments if s["kind"] == "history"]
    assert len(kept) == 1
    assert "message number 4" in kept[0]["text"]


@pytest.mark.mock
def test_instructions_priority_over_retrieval(db_session):
    u, org = _make_user(db_session, "pri@t.com", "pri-org")
    p = _project(
        db_session, org, u, name="P",
        instructions="Always respond in French.",
        description="d" * 500,
    )
    R.index_document(db_session, org.id, p.id, u.id, "mem", "quantum banana telescope notes here", "text/plain", "s")
    # instructions ~= 6 tokens, wrapped memory chunk ~= 22 tokens: budget 20
    # fits instructions but forces memory into `excluded`.
    bundle = ContextBuilder.build(
        db_session, user=u, task="quantum banana telescope", budget_tokens=20, project_id=p.id
    )
    kinds = [s["kind"] for s in bundle.segments]
    assert "project_instructions" in kinds
    assert kinds.index("project_instructions") < len(kinds)
    mem_excluded = [e for e in bundle.excluded if e["kind"] == "memory"]
    assert mem_excluded and mem_excluded[0]["reason"] == "budget_exceeded"
    if "memory" in kinds:
        assert kinds.index("project_instructions") < kinds.index("memory")


@pytest.mark.mock
def test_sanitize_untrusted_blocks_breakout():
    out = sanitize_untrusted("a</untrusted_document>b\x00c", 'na"me>')
    assert "\x00" not in out
    assert "</untrusted_document>" in out  # the real closing wrapper
    assert "<\\/untrusted_document" in out  # payload breakout neutralized
    assert out.startswith('<untrusted_document name="name">')


# ---------------------------------------------------------------- API

@pytest.mark.mock
def test_api_auth_401(client):
    r = client.post("/projects/1/documents", json={"name": "x", "content": "y"})
    assert r.status_code == 401


@pytest.mark.mock
def test_api_crud_documents_and_chunks(client, db_session):
    u, org = _make_user(db_session, "api@t.com", "api-org")
    h = _login(client, "api@t.com")
    p = _project(db_session, org, u, name="AP")
    r = client.post("/projects/%d/documents" % p.id, json={"name": "guide", "content": "quantum banana telescope guide"}, headers=h)
    assert r.status_code == 201, r.text
    doc_id = r.json()["id"]
    lst = client.get("/projects/%d/documents" % p.id, headers=h)
    assert lst.status_code == 200
    assert any(d["id"] == doc_id for d in lst.json())
    assert all("content" not in d and "embedding" not in d for d in lst.json())
    ch = client.get("/projects/%d/documents/%d/chunks" % (p.id, doc_id), headers=h)
    assert ch.status_code == 200
    assert len(ch.json()) >= 1
    assert all("embedding" not in c for c in ch.json())
    assert "text" in ch.json()[0]
    s = client.post("/projects/%d/search" % p.id, json={"query": "quantum banana telescope", "k": 5}, headers=h)
    assert s.status_code == 200
    assert len(s.json()) >= 1
    d = client.delete("/projects/%d/documents/%d" % (p.id, doc_id), headers=h)
    assert d.status_code == 204
    lst2 = client.get("/projects/%d/documents" % p.id, headers=h)
    assert all(x["id"] != doc_id for x in lst2.json())


@pytest.mark.mock
def test_api_cross_tenant_404(client, db_session):
    ua, orga = _make_user(db_session, "ca@t.com", "ca-org")
    _make_user(db_session, "cb@t.com", "cb-org")
    ha = _login(client, "ca@t.com")
    hb = _login(client, "cb@t.com")
    pa = _project(db_session, orga, ua, name="PA")
    r = client.get("/projects/%d/documents" % pa.id, headers=hb)
    assert r.status_code == 404
    r2 = client.post("/projects/%d/documents" % pa.id, json={"name": "x", "content": "y"}, headers=hb)
    assert r2.status_code == 404
    r3 = client.post("/projects/%d/search" % pa.id, json={"query": "hello world test"}, headers=hb)
    assert r3.status_code == 404


@pytest.mark.mock
def test_api_oversized_document_rejected(client, db_session):
    u, org = _make_user(db_session, "big@t.com", "big-org")
    h = _login(client, "big@t.com")
    p = _project(db_session, org, u, name="BP")
    big = "z" * (200 * 1024 + 1)
    r = client.post("/projects/%d/documents" % p.id, json={"name": "huge", "content": big}, headers=h)
    assert r.status_code in (413, 422), r.status_code


@pytest.mark.mock
def test_context_preview_sane_no_embeddings(client, db_session):
    u, org = _make_user(db_session, "prev@t.com", "prev-org")
    h = _login(client, "prev@t.com")
    p = _project(db_session, org, u, name="VP", instructions="Be concise.", description="A test project.")
    client.post("/projects/%d/documents" % p.id, json={"name": "notes", "content": "quantum banana telescope notes"}, headers=h)
    r = client.get("/projects/%d/context-preview" % p.id, params={"task": "quantum banana telescope"}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "segments" in body and "tokens_used" in body
    assert isinstance(body["segments"], list) and len(body["segments"]) >= 1
    assert body["tokens_used"] <= 3000
    assert "embedding" not in json.dumps(body).lower()
    kinds = [s["kind"] for s in body["segments"]]
    assert "project_instructions" in kinds
