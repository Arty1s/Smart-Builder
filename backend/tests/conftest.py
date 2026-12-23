from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ["DATABASE_URL"] = "sqlite:///:memory:"  # force: never let tests touch the dev DB file
os.environ.setdefault("JWT_SECRET", "test-secret-key")
os.environ.setdefault("CREDENTIALS_KEY", "t7XE1fKUhd70eoUdZcDNA-fK9FPbgowRRydwqR_FIPU=")
os.environ.setdefault("ALLOW_DEV_DEFAULTS", "true")
os.environ.setdefault("OPENCODE_BASE_URL", "https://api.opencode.example")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.db import _make_engine, engine, init_db, SessionLocal
from app.models import Base
from app.main import app
from app.core.deps import get_db


@pytest.fixture(scope="session", autouse=True)
def _init_schema():
    init_db()
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(autouse=True)
def _clean_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture
def db_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def threaded_sessions(tmp_path):
    """Session factory for tests that race threads against the database.

    The suite's ``:memory:`` engine hands every thread the same connection, so
    one thread closing its session rolls back another's open transaction. A
    file database gives each thread its own connection, as in production.
    """
    file_engine = _make_engine(f"sqlite:///{tmp_path / 'threads.db'}")
    Base.metadata.create_all(bind=file_engine)
    yield sessionmaker(bind=file_engine, autoflush=False, future=True)
    file_engine.dispose()


@pytest.fixture
def client():
    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def admin_token(client, db_session):
    # register a user then promote to admin + ultra entitlement
    from app.models import Entitlement, Organization, Tier, User
    from app.core.security import hash_password

    org = Organization(name="Test Org", slug="test-org", is_active=True)
    db_session.add(org)
    db_session.flush()
    user = User(
        email="admin@test.com",
        hashed_password=hash_password("adminpass"),
        full_name="Admin",
        is_active=True,
        is_admin=True,
        organization_id=org.id,
    )
    db_session.add(user)
    db_session.flush()
    org.owner_id = user.id
    from app.models import OrganizationMember

    db_session.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="admin"))
    db_session.add(
        Entitlement(
            organization_id=org.id,
            user_id=user.id,
            tier=Tier.ULTRA,
            allowed_modes=["SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI", "AUTO"],
            limits={},
        )
    )
    db_session.commit()

    resp = client.post("/auth/login", json={"email": "admin@test.com", "password": "adminpass"})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.fixture
def user_token(client, db_session):
    from app.models import Entitlement, Organization, Tier, User
    from app.core.security import hash_password

    org = Organization(name="User Org", slug="user-org", is_active=True)
    db_session.add(org)
    db_session.flush()
    user = User(
        email="user@test.com",
        hashed_password=hash_password("userpass"),
        full_name="User",
        is_active=True,
        is_admin=False,
        organization_id=org.id,
    )
    db_session.add(user)
    db_session.flush()
    org.owner_id = user.id
    from app.models import OrganizationMember

    db_session.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="member"))
    db_session.add(
        Entitlement(
            organization_id=org.id,
            user_id=user.id,
            tier=Tier.BASIC,
            allowed_modes=["SINGLE"],
            limits={},
        )
    )
    db_session.commit()

    resp = client.post("/auth/login", json={"email": "user@test.com", "password": "userpass"})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}
