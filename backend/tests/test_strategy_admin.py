"""Coordinator integration tests: strategy passthrough + new admin reads."""
import pytest

from app.core.security import hash_password
from app.models import Entitlement, Organization, OrganizationMember, Tier, User
from test_admin_reads import _login, _make_org_user


def _basic_headers(client, db_session):
    _make_org_user(db_session, "strat@test.com", False, "Strat Org")
    return {"Authorization": f"Bearer {_login(client, 'strat@test.com')}"}


@pytest.mark.mock
def test_strategy_automatic_passthrough(client, db_session):
    h = _basic_headers(client, db_session)
    r = client.post(
        "/executions", headers=h,
        json={"prompt": "summarize the quarterly report", "mode": "SINGLE",
              "profile": "BALANCED", "strategy": "AUTOMATIC"},
    )
    assert r.status_code == 201, r.text


@pytest.mark.mock
def test_strategy_max_quality_passthrough(client, db_session):
    h = _basic_headers(client, db_session)
    r = client.post(
        "/executions", headers=h,
        json={"prompt": "summarize the quarterly report with care", "mode": "SINGLE",
              "profile": "BALANCED", "strategy": "MAX_QUALITY"},
    )
    assert r.status_code == 201, r.text


@pytest.mark.mock
def test_strategy_manual_unknown_model_rejected(client, db_session):
    h = _basic_headers(client, db_session)
    r = client.post(
        "/executions", headers=h,
        json={"prompt": "summarize the quarterly report now please", "mode": "SINGLE",
              "profile": "BALANCED", "strategy": "MANUAL",
              "manual_model": "nonexistent-model-xyz"},
    )
    assert r.status_code == 400, r.text
    assert "Manual model rejected" in r.text


@pytest.mark.mock
def test_admin_orgs_users_policies(client, db_session):
    org, admin = _make_org_user(db_session, "boss@test.com", True, "Boss Org")
    h = {"Authorization": f"Bearer {_login(client, 'boss@test.com')}"}
    for path in ["/admin/orgs", "/admin/users", "/admin/routing-policies"]:
        r = client.get(path, headers=h)
        assert r.status_code == 200, (path, r.text)
    users = client.get("/admin/users", headers=h).json()
    assert users and all("hashed_password" not in u for u in users)
    assert any(u["email"] == "boss@test.com" for u in users)
    # regular user blocked
    _make_org_user(db_session, "peon@test.com", False, "Peon Org")
    uh = {"Authorization": f"Bearer {_login(client, 'peon@test.com')}"}
    assert client.get("/admin/orgs", headers=uh).status_code in (401, 403)
