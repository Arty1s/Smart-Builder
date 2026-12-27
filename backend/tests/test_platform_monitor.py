from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.models import (
    Execution, ExecutionStatus, Model, OperatingCost, PlatformAlert, Provider, UsageRecord, User,
)
from app.services import opencode_monitor as mon
from app.services import platform_alerts, provider_signals

pytestmark = pytest.mark.mock


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _meters(rolling=10, weekly=20, monthly=30, limited=()):
    vals = {"rolling": rolling, "weekly": weekly, "monthly": monthly}
    return {
        "state": "live",
        "meters": [
            {"window": w, "percent": p, "limited": w in limited, "resets_at": "2026-12-28T00:00:00.000Z"}
            for w, p in vals.items()
        ],
    }


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    provider_signals.drain()
    monkeypatch.setattr(mon, "_snapshot", {"checked_at": None, "keys": []})
    monkeypatch.setenv("OPENCODE_API_KEY", "sk-secret")
    monkeypatch.delenv("TRIAL_API_KEY", raising=False)


def _open(db):
    db.expire_all()
    return {a.key: a for a in db.query(PlatformAlert).filter(PlatformAlert.open_key.isnot(None))}


def test_limit_alert_opens_escalates_and_resolves(db_session, monkeypatch):
    answer = {}
    monkeypatch.setattr(mon, "fetch_go_usage", lambda key: dict(answer))
    sent = []
    monkeypatch.setattr(platform_alerts, "_email_admins", lambda db, a: sent.append(a.severity))

    answer.update(_meters())
    mon.run_check(db_session)
    assert _open(db_session) == {}

    answer.update(_meters(weekly=85))
    mon.run_check(db_session)
    mon.run_check(db_session)
    alert = _open(db_session)["opencode:Server key:weekly"]
    assert alert.severity == "warning" and alert.occurrences == 2
    assert sent == ["warning"]  # once, not on every check
    alert.acknowledged_at = datetime.now(timezone.utc)
    db_session.commit()

    answer.update(_meters(weekly=100, limited=("weekly",)))
    mon.run_check(db_session)
    alert = _open(db_session)["opencode:Server key:weekly"]
    assert alert.severity == "critical" and alert.acknowledged_at is None
    assert sent == ["warning", "critical"]

    # An outage says nothing about the limit, so the alert stays.
    answer.clear(); answer.update({"state": "unreachable", "meters": []})
    status = mon.run_check(db_session)
    assert "opencode:Server key:weekly" in _open(db_session)
    assert status["keys"][0]["meters"][1]["percent"] == 100

    answer.update(_meters())
    mon.run_check(db_session)
    assert _open(db_session) == {}


def test_plan_ended_and_bad_key(db_session, monkeypatch):
    answer = _meters()
    monkeypatch.setattr(mon, "fetch_go_usage", lambda key: dict(answer))
    mon.run_check(db_session)
    answer.update({"state": "no_plan", "meters": []})
    mon.run_check(db_session)
    mon.run_check(db_session)
    assert set(_open(db_session)) == {"opencode:Server key:plan"}
    answer["state"] = "bad_key"
    mon.run_check(db_session)
    assert set(_open(db_session)) == {"opencode:Server key:key"}


@pytest.mark.parametrize("status,body,state", [
    (200, {"usage": {"rolling": {"status": "ok", "percent": 30, "resetsAt": "x"},
                     "weekly": {"status": "rate-limited", "percent": 100, "resetsAt": "x"}}}, "live"),
    (401, {}, "bad_key"), (403, {}, "no_plan"), (500, {}, "unreachable"), (200, {"nope": 1}, "unreachable"),
])
def test_fetch_go_usage(monkeypatch, status, body, state):
    def get(url, headers, timeout):
        assert url.startswith("https://opencode.ai/") and headers["Authorization"] == "Bearer k"
        return httpx.Response(status, json=body, request=httpx.Request("GET", url))

    monkeypatch.setattr(mon.httpx, "get", get)
    out = mon.fetch_go_usage("k")
    assert out["state"] == state
    if state == "live":
        assert [m["limited"] for m in out["meters"]] == [False, True]


def test_keys_of_other_hosts_are_never_used(db_session):
    from app.core.security import encrypt_credentials
    from app.models import ProviderCredential

    for name, url in (("mine", "https://opencode.ai/zen/v1"), ("selfhosted", "https://oc.example.com/v1"),
                      ("lookalike", "https://opencode.ai.evil.com/v1")):
        p = Provider(name=name, kind="opencode", base_url=url)
        db_session.add(p)
        db_session.flush()
        db_session.add(ProviderCredential(provider_id=p.id, encrypted_blob=encrypt_credentials({"api_key": f"k-{name}"})))
    db_session.commit()
    assert [k for _, k in mon.configured_keys(db_session)] == ["sk-secret", "k-mine"]


def test_402_from_a_real_call_raises_out_of_credit(db_session):
    import asyncio

    from app.services.providers.base import ChatRequest, ProviderHTTPError
    from app.services.providers.openai_compatible import OpenAICompatibleAdapter

    replies = [httpx.Response(402, json={}),
               httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}], "usage": {"cost": 0.01}})]
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: replies.pop(0)))
    adapter = OpenAICompatibleAdapter(base_url="https://opencode.ai/zen/v1", api_key="k", client=client)
    req = ChatRequest(messages=[{"role": "user", "content": "x"}], model="m")

    async def go():
        with pytest.raises(ProviderHTTPError):
            await adapter.chat(req)
        mon.flush_signals(db_session)
        assert _open(db_session)["opencode-call:no_credit"].severity == "critical"
        await adapter.chat(req)  # credit was added, a paid call works again

    asyncio.run(go())
    mon.flush_signals(db_session)
    assert _open(db_session) == {}


def test_low_balance_estimate(db_session, monkeypatch):
    monkeypatch.setattr(mon, "fetch_go_usage", lambda key: {"state": "no_plan", "meters": []})
    now = datetime.now(timezone.utc)
    p = Provider(name="OC", kind="opencode", base_url="https://opencode.ai/zen/v1")
    db_session.add(p)
    db_session.flush()
    db_session.add_all([
        OperatingCost(name="Top-up", vendor="opencode", category="topup", billing_period="one_time",
                      amount_usd=20, starts_on=now - timedelta(days=5)),
        UsageRecord(provider_id=p.id, cost_estimate=17, created_at=now),
        UsageRecord(provider_id=p.id, cost_estimate=50, created_at=now - timedelta(days=30)),
    ])
    db_session.commit()
    assert mon.run_check(db_session)["estimated_balance"] == {"added_usd": 20, "used_usd": 17, "left_usd": 3}
    assert "opencode-balance:estimate" in _open(db_session)


def _seed_runs(db):
    now = datetime.now(timezone.utc)
    u = db.query(User).filter(User.email == "user@test.com").one()
    real = Provider(name="Real", kind="openai-compatible")
    mock = Provider(name="Mock", kind="mock", is_mock=True)
    db.add_all([real, mock])
    db.flush()
    m = Model(provider_id=real.id, name="m1")
    db.add(m)
    db.flush()
    for i in range(6):
        db.add(Execution(user_id=u.id, organization_id=u.organization_id, status=ExecutionStatus.FAILED,
                         prompt="private prompt", error=f"Model 'm{i}' timed out after {i}s", created_at=now))
    db.add_all([
        UsageRecord(user_id=u.id, organization_id=u.organization_id, provider_id=real.id, model_id=m.id,
                    input_tokens=100, output_tokens=50, cost_estimate=0.9, created_at=now),
        UsageRecord(user_id=u.id, organization_id=u.organization_id, provider_id=mock.id, cost_estimate=5, created_at=now),
        UsageRecord(user_id=u.id, organization_id=u.organization_id, provider_id=real.id, model_id=m.id,
                    cost_estimate=7, created_at=now - timedelta(days=40)),
    ])
    db.commit()
    return u


def test_failing_runs_alert_and_grouped_issues(client, db_session, admin_token, user_token, monkeypatch):
    monkeypatch.setattr(mon, "fetch_go_usage", lambda key: _meters())
    u = _seed_runs(db_session)
    assert client.post("/admin/analytics/opencode/check", headers=_h(admin_token)).status_code == 200
    alerts = client.get("/admin/analytics/alerts", headers=_h(admin_token)).json()
    assert [a["key"] for a in alerts["open"]] == ["runs:failing"]
    aid = alerts["open"][0]["id"]
    assert client.post(f"/admin/analytics/alerts/{aid}/acknowledge", headers=_h(admin_token)).json()["acknowledged_at"]
    assert client.post(f"/admin/analytics/alerts/{aid}/resolve", headers=_h(admin_token)).json()["is_open"] is False

    d = client.get("/admin/analytics/issues", headers=_h(admin_token)).json()
    assert d["failed_runs"] == 6
    assert len(d["errors"]) == 1 and d["errors"][0]["count"] == 6 and d["errors"][0]["users_affected"] == 1

    r = client.get(f"/admin/analytics/users/{u.id}", headers=_h(admin_token))
    assert "private prompt" not in r.text
    assert r.json()["totals"] == {"cost_usd": 0.9, "tokens": 150, "runs": 6, "failed": 6}
    assert client.get("/admin/analytics/users/9999", headers=_h(admin_token)).status_code == 404


def test_my_usage_is_own_real_and_monthly(client, db_session, admin_token, user_token):
    u = _seed_runs(db_session)
    from app.models import Entitlement

    db_session.query(Entitlement).filter(Entitlement.user_id == u.id).one().limits = {"monthly_cap_usd": 1}
    db_session.commit()
    d = client.get("/usage/me", headers=_h(user_token)).json()
    assert d["spend"]["total_cost_usd"] == pytest.approx(0.9)
    assert d["simulated_records"] == 1
    assert d["limit"] == {"cap_usd": 1.0, "used_pct": pytest.approx(0.9), "state": "near"}
    assert d["runs"] == {"total": 6, "completed": 0, "failed": 6}
    assert d["usage_by_model"][0]["name"] == "m1"
    assert sum(x["cost_usd"] for x in d["daily"]) == pytest.approx(0.9)
    assert client.get("/usage/me", headers=_h(admin_token)).json()["spend"]["total_cost_usd"] == 0
    assert client.get("/usage/me?month=nope", headers=_h(user_token)).status_code == 400
    assert client.get("/usage/me").status_code == 401


def test_problem_reports(client, db_session, admin_token, user_token):
    r = client.post("/problem-reports", json={"message": "  The export is broken ", "page": "/chat"}, headers=_h(user_token))
    assert r.status_code == 201
    assert client.post("/problem-reports", json={"message": "     x"}, headers=_h(user_token)).status_code == 422
    assert client.post("/problem-reports", json={"message": "not my run", "execution_id": 999}, headers=_h(user_token)).status_code == 404
    rep = client.get("/admin/analytics/issues", headers=_h(admin_token)).json()["reports"]
    assert rep[0]["message"] == "The export is broken" and rep[0]["user_email"] == "user@test.com"
    rid = rep[0]["id"]
    assert client.get("/admin/analytics/alerts", headers=_h(admin_token)).json()["open_reports"] == 1
    assert client.patch(f"/admin/analytics/reports/{rid}", json={"status": "resolved"}, headers=_h(admin_token)).json()["status"] == "resolved"
    assert client.get("/admin/analytics/alerts", headers=_h(admin_token)).json()["open_reports"] == 0


@pytest.mark.parametrize("method,path", [
    ("get", "/admin/analytics/alerts"), ("get", "/admin/analytics/opencode"), ("post", "/admin/analytics/opencode/check"),
    ("get", "/admin/analytics/issues"), ("get", "/admin/analytics/users/1"),
    ("post", "/admin/analytics/alerts/1/resolve"), ("patch", "/admin/analytics/reports/1"),
])
def test_internal_endpoints_need_admin(client, user_token, method, path):
    assert getattr(client, method)(path, headers=_h(user_token)).status_code == 403
