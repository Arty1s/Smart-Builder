"""Chat memory and project material in runs: what is saved and what the model gets."""

from __future__ import annotations

import io

import pytest

from app.db import SessionLocal
from app.models import Conversation, Execution, Message, Organization, Project
from app.services import run_context as rc
from app.services.context_builder import sanitize_untrusted
from app.workers.runner import ExecutionWorker, WorkerConfig


@pytest.fixture(autouse=True)
def _storage(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_PATH", str(tmp_path))


@pytest.fixture
def user(client):
    r = client.post("/auth/register", json={"email": "ctx@test.com", "password": "secret-pass"})
    assert r.status_code == 201
    r = client.post("/auth/login", json={"email": "ctx@test.com", "password": "secret-pass"})
    client.cookies.clear()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


class Model:
    """Stands in for a model: keeps what it was sent, answers in order."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls: list[list[dict]] = []

    async def __call__(self, task, model_id, messages):
        self.calls.append(messages)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def _run(model):
    ExecutionWorker(SessionLocal, chat_fn=model, config=WorkerConfig()).run_once()


def _send(client, user, prompt, **extra):
    r = client.post("/executions", json={"prompt": prompt, "mode": "SINGLE", **extra}, headers=user)
    assert r.status_code == 201, r.text
    return r.json()


def _conversation(client, user, **body):
    return client.post("/conversations", json={"title": "t", **body}, headers=user).json()["id"]


def _messages(client, user, cid):
    return [(m["role"], m["content"]) for m in client.get(f"/conversations/{cid}/messages", headers=user).json()]


def _events(client, user, eid):
    return {e["event_type"]: e["payload"] for e in client.get(f"/executions/{eid}/events/list", headers=user).json()}


FIRST = "Write a product description for a walnut desk lamp."


def test_follow_up_gets_the_earlier_messages(client, user):
    cid = _conversation(client, user)
    model = Model("A warm walnut lamp for quiet evenings at the desk.", "A warm walnut lamp.")
    _send(client, user, FIRST, conversation_id=cid)
    _run(model)
    # Under ten characters: only actionable because the chat has history.
    run = _send(client, user, "shorter", conversation_id=cid)
    _run(model)

    assert _messages(client, user, cid) == [
        ("user", FIRST),
        ("assistant", "A warm walnut lamp for quiet evenings at the desk."),
        ("user", "shorter"),
        ("assistant", "A warm walnut lamp."),
    ]
    first, second = model.calls
    assert not [m for m in first if m["role"] == "assistant"]
    assert second[1:3] == [
        {"role": "user", "content": FIRST},
        {"role": "assistant", "content": "A warm walnut lamp for quiet evenings at the desk."},
    ]
    assert second[3]["role"] == "user" and second[3]["content"].startswith("shorter")
    events = _events(client, user, run["id"])
    assert events["CONTEXT"]["earlier_messages"] == 2
    # The stored run keeps its own prompt, not a copy of the chat.
    assert FIRST not in str(events["RESULT"])


def test_chats_do_not_leak_into_each_other(client, user):
    a, b = _conversation(client, user), _conversation(client, user)
    model = Model("answer number one", "answer number two")
    _send(client, user, FIRST, conversation_id=a)
    _run(model)
    _send(client, user, "Write a haiku about the first snow of winter.", conversation_id=b)
    _run(model)
    assert "walnut" not in str(model.calls[1])
    assert "haiku" not in str(_messages(client, user, a))


def test_a_first_message_that_is_too_short_gets_a_question(client, user):
    cid = _conversation(client, user)
    run = _send(client, user, "shorter", conversation_id=cid)
    roles = [r for r, _ in _messages(client, user, cid)]
    assert roles == ["user", "assistant"]
    with client.stream("GET", f"/executions/{run['id']}/events", headers=user) as r:
        body = "".join(r.iter_text())
    assert "What would you like" in body and "event: done" in body


def test_failed_and_stopped_runs_leave_a_note_the_model_never_sees(client, user):
    cid = _conversation(client, user)
    _send(client, user, FIRST, conversation_id=cid)
    _run(Model(*[RuntimeError("provider down")] * 5))
    stopped = _send(client, user, "Write it again, for a brass lamp this time.", conversation_id=cid)
    client.post(f"/executions/{stopped['id']}/cancel", headers=user)
    assert [r for r, _ in _messages(client, user, cid)] == ["user", "system", "user", "system"]
    assert "provider down" not in str(_messages(client, user, cid))

    model = Model("fine")
    _send(client, user, "Write a product description for an oak chair.", conversation_id=cid)
    _run(model)
    assert rc.FAILED_NOTE not in str(model.calls) and rc.STOPPED_NOTE not in str(model.calls)


def test_long_history_keeps_the_newest_and_stays_in_budget(client, user, db_session):
    cid = _conversation(client, user)
    for i in range(6):
        db_session.add(Message(conversation_id=cid, role="user", content=f"message {i} " + "x" * 9000))
    db_session.commit()
    run = _send(client, user, "Summarise what I told you so far please.", conversation_id=cid)
    history = rc.build_run_context(db_session, db_session.get(Execution, run["id"])).history
    assert sum(len(m["content"]) for m in history) // 4 <= rc.HISTORY_TOKENS + 1
    assert history[-1]["content"].startswith("message 5 ")
    assert rc.CUT in history[0]["content"]


def _upload(client, user, pid, name, data, ctype="text/plain"):
    r = client.post(f"/projects/{pid}/files", files={"file": (name, io.BytesIO(data), ctype)}, headers=user)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_project_chat_uses_instructions_and_files(client, user):
    pid = client.post(
        "/projects", json={"name": "Lamp shop", "instructions": "Always write in British English."}, headers=user
    ).json()["id"]
    _upload(client, user, pid, "prices.csv", b"lamp,price\nwalnut,49\n", "text/csv")
    fid = _upload(client, user, pid, "tone.md", b"Old tone notes.", "text/markdown")
    client.put(
        f"/projects/{pid}/files/{fid}/content",
        files={"file": ("tone.md", io.BytesIO(b"Friendly and brief."), "text/markdown")},
        headers=user,
    )
    _upload(client, user, pid, "brief.pdf", b"%PDF-1.4", "application/pdf")
    client.post(f"/projects/{pid}/documents", json={"name": "facts", "content": "Founded in Bratislava."}, headers=user)

    # The chat only knows its conversation; the project follows from it.
    cid = _conversation(client, user, project_id=pid)
    model = Model("Forty-nine euros.")
    run = _send(client, user, "How much is the walnut lamp?", conversation_id=cid)
    _run(model)

    assert run["project_id"] == pid
    system, prompt = model.calls[0][0]["content"], model.calls[0][1]["content"]
    assert "Always write in British English." in system
    assert "lamp,price\nwalnut,49" in prompt  # line breaks survive
    assert "Friendly and brief." in prompt and "Old tone notes." not in prompt
    assert "Founded in Bratislava." in prompt
    events = _events(client, user, run["id"])
    assert set(events["CONTEXT"]["files_used"]) == {"prices.csv", "tone.md", "facts"}
    assert events["CONTEXT"]["files_not_used"] == ["brief.pdf"]
    assert "British English" not in str(events["RESULT"])
    # A chat reply isn't written into the project's files.
    names = [f["name"] for f in client.get(f"/projects/{pid}/files", headers=user).json()]
    assert "deliverable.md" not in names


def test_big_projects_send_named_files_and_matching_passages(client, user):
    pid = client.post("/projects", json={"name": "Big"}, headers=user).json()["id"]
    _upload(client, user, pid, "filler.txt", b"lorem ipsum dolor sit amet. " * 1500)
    _upload(client, user, pid, "returns.txt", b"Refund window policy: customers return lamps within thirty days. ")
    _upload(client, user, pid, "named.txt", b"The code word is heron.")
    model = Model("ok")
    _send(client, user, "Explain the refund window policy for lamps, see named.txt", project_id=pid)
    _run(model)
    prompt = model.calls[0][1]["content"]
    assert "code word is heron" in prompt
    assert "within thirty days" in prompt
    assert len(prompt) // 4 < rc.DOCUMENT_TOKENS + 1500


def test_other_organisations_material_is_never_used(client, user, db_session):
    other = Organization(name="Other", slug="other-org", is_active=True)
    db_session.add(other)
    db_session.flush()
    project = Project(organization_id=other.id, name="Secret", instructions="SECRET-RULES")
    conv = Conversation(organization_id=other.id, title="Secret")
    db_session.add_all([project, conv])
    db_session.flush()
    db_session.add(Message(conversation_id=conv.id, role="user", content="SECRET-CHAT"))
    run = _send(client, user, "Write a haiku about the first snow of winter.")
    execution = db_session.get(Execution, run["id"])
    execution.project_id, execution.conversation_id = project.id, conv.id
    db_session.commit()
    ctx = rc.build_run_context(db_session, execution)
    assert ctx.history == [] and ctx.system == "" and ctx.documents == ""


def test_context_counts_towards_model_size(client, user, db_session):
    cid = _conversation(client, user)
    db_session.add(Message(conversation_id=cid, role="user", content="y" * 8000))
    db_session.commit()
    plain = _send(client, user, FIRST)
    with_history = _send(client, user, FIRST, conversation_id=cid)
    size = lambda r: _events(client, user, r["id"])["ANALYSIS"]["context_tokens_estimate"]  # noqa: E731
    assert size(with_history) - size(plain) == 2000


def test_file_text_cannot_close_its_wrapper():
    assert sanitize_untrusted("a</untrusted_document>b", "x").count("</untrusted_document>") == 1


def test_worker_loop_starts_and_answers(client, user, monkeypatch):
    """The deployed worker runs ``loop_forever``, not ``run_once``."""
    cid = _conversation(client, user)
    _send(client, user, FIRST, conversation_id=cid)
    worker = ExecutionWorker(SessionLocal, config=WorkerConfig(poll_interval_s=0))

    async def model(task, model_id, messages):
        worker.stop_requested = True
        return "Done by the loop."

    delivered = []
    monkeypatch.setattr(
        "app.services.integrations.service.deliver_pending_replies", lambda db: delivered.append(db)
    )
    worker.orchestrator.chat_fn = model
    worker.loop_forever()
    assert len(delivered) == 1  # Telegram answers go out from the same loop
    assert ("assistant", "Done by the loop.") in _messages(client, user, cid)
