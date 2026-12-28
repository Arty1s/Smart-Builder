from datetime import date, datetime, timedelta, timezone

import pytest

from app.api.progress import level_for, streaks
from app.models import (
    Conversation, Execution, ExecutionEvent, ExecutionStatus, Model, Project, Provider, RoutingDecision, User,
)

pytestmark = pytest.mark.mock

D = date(2026, 12, 28)


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _ago(*days):
    return [D - timedelta(days=n) for n in days]


@pytest.mark.parametrize("active,current,best", [
    ([], 0, 0),
    (_ago(0), 1, 1),
    (_ago(1, 2, 3), 3, 3),              # today is still open
    (_ago(0, 1, 3, 4), 4, 4),           # one rest day
    (_ago(2, 3), 2, 2),                 # yesterday can still be the rest day
    (_ago(3, 4), 0, 2),                 # two missed days end it
    (_ago(0, 2, 4), 1, 2),              # a second rest within the week starts a new streak
    (_ago(0, 2, 3, 4, 5, 6, 7, 8, 9, 11), 10, 10),  # rest days a week apart both count
])
def test_streaks(active, current, best):
    s = streaks(active, D)
    assert (s["current"], s["best"]) == (current, best)


@pytest.mark.parametrize("total,number,following", [(0, 1, 1), (1, 2, 3), (999, 15, 1000), (1000, 16, 1500), (1500, 17, 2000)])
def test_levels(total, number, following):
    level = level_for(total)
    assert (level["number"], level["next"]) == (number, following)
    assert level["floor"] <= total < level["next"]


def _user(db, email="user@test.com"):
    return db.query(User).filter(User.email == email).one()


def _run(db, user, when, status=ExecutionStatus.COMPLETED, **kw):
    e = Execution(user_id=user.id, organization_id=user.organization_id, status=status, prompt="p", created_at=when, **kw)
    db.add(e)
    db.flush()
    return e


def test_progress_counts_only_own_finished_runs(client, db_session, admin_token, user_token):
    u = _user(db_session)
    now = datetime.now(timezone.utc)
    chat = Conversation(title="Launch plan", user_id=u.id, organization_id=u.organization_id)
    db_session.add_all([chat, Project(name="Site", user_id=u.id, organization_id=u.organization_id, instructions="Be brief")])
    db_session.flush()
    for i in range(5):
        _run(db_session, u, now - timedelta(seconds=i), conversation_id=chat.id)
    _run(db_session, u, now, status=ExecutionStatus.FAILED, conversation_id=chat.id)
    db_session.commit()

    d = client.get("/progress/me?tz=Asia/Karachi", headers=_h(user_token)).json()
    assert d["total"] == 5 and d["level"] == {"number": 3, "floor": 3, "next": 7}
    assert len(d["week"]) == 7 and date.fromisoformat(d["week"][0]["day"]).weekday() == 0
    earned = {m["id"] for m in d["milestones"] if m["earned"]}
    assert {"tasks_1", "project_1"} <= earned and "tasks_10" not in earned
    assert {s["id"]: s["done"] for s in d["setup"]}["instructions"] is True
    assert [(c["title"], c["status"]) for c in d["recent_chats"]] == [("Launch plan", "FAILED")]

    empty = client.get("/progress/me?tz=Not/AZone", headers=_h(admin_token)).json()
    assert empty["total"] == 0 and empty["best_day"] is None and empty["recent_chats"] == []
    assert client.get("/progress/me").status_code == 401


def test_days_follow_the_users_time_zone(client, db_session, user_token):
    u = _user(db_session)
    _run(db_session, u, datetime(2026, 12, 1, 22, 0, tzinfo=timezone.utc))
    db_session.commit()
    day = lambda tz: client.get(f"/progress/me?tz={tz}", headers=_h(user_token)).json()["best_day"]["day"]
    assert day("UTC") == "2026-12-01"
    assert day("Asia/Karachi") == "2026-12-02"


def test_receipt_states_real_facts(client, db_session, admin_token, user_token):
    u = _user(db_session)
    real = Provider(name="Acme", kind="openai", is_mock=False)
    fake = Provider(name="stand-in", kind="mock", is_mock=True)
    db_session.add_all([real, fake])
    db_session.flush()
    big = Model(provider_id=real.id, name="big", display_name="Big One")
    db_session.add_all([big, Model(provider_id=real.id, name="small"), Model(provider_id=fake.id, name="mock-echo")])
    db_session.flush()
    t = datetime.now(timezone.utc)
    e = _run(db_session, u, t, started_at=t, finished_at=t + timedelta(seconds=4), total_cost=0.02)
    cand = lambda name, score, bench, cost: {
        "model_id": name, "score": score, "bench_score": bench, "cost_estimate": cost, "latency_estimate": 0}
    db_session.add(RoutingDecision(
        execution_id=e.id, selected_model_id=big.id,
        candidates=[cand("small", 0.6, 0.5, 0.001), cand("big", 0.9, 0.8, 0.02), cand("mock-echo", 1, 1, 0)],
    ))
    db_session.commit()

    url = f"/executions/{e.id}/receipt"
    r = client.get(url, headers=_h(user_token)).json()
    assert r["model"] == {"name": "Big One", "provider": "Acme"}
    assert r["considered"] == 2 and [c["picked"] for c in r["ranking"]] == [True, False]
    assert r["reasons"] == ["best_overall", "strongest"]  # not the cheapest, so it must not say so
    assert (r["seconds"], r["task_number"], r["simulated"]) == (4, 1, True)

    db_session.add(ExecutionEvent(execution_id=e.id, event_type="COMPLETED", payload={"simulated": False}, sequence=9))
    db_session.commit()
    assert client.get(url, headers=_h(user_token)).json()["simulated"] is False
    assert client.get(url, headers=_h(admin_token)).status_code == 404


def test_receipt_without_a_real_model(client, db_session, user_token):
    e = _run(db_session, _user(db_session), datetime.now(timezone.utc))
    db_session.commit()
    r = client.get(f"/executions/{e.id}/receipt", headers=_h(user_token)).json()
    assert r["model"] is None and r["considered"] == 0 and r["simulated"] is True


def test_worker_records_that_the_stand_in_answered():
    from app.workers.runner import ExecutionWorker

    assert ExecutionWorker(lambda: None).answers_are_simulated is True
    real = type("Real", (), {"is_mock": False})()
    assert ExecutionWorker(lambda: None, provider=real).answers_are_simulated is False
