"""Collaborators on a project, and public share links."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.models import Artifact, Execution, ExecutionStatus, Message, ProjectInvite, ShareLink
from app.services.rate_limit import reset_rate_limits


@pytest.fixture(autouse=True)
def _fresh_limits():
    reset_rate_limits()
    yield
    reset_rate_limits()


@pytest.fixture
def people(client):
    """Three separate accounts: call as people["ann"]("GET", path, json)."""

    def account(name):
        body = {"email": f"{name}@example.com", "password": "secret-pass-1", "full_name": name.title()}
        client.post("/auth/register", json=body)
        token = client.post("/auth/login", json=body).json()["access_token"]
        client.cookies.clear()

        def call(method, path, json=None, **kw):
            return client.request(method, path, json=json, headers={"Authorization": f"Bearer {token}"}, **kw)

        call.id = call("GET", "/auth/me").json()["id"]
        return call

    return {n: account(n) for n in ("ann", "bob", "cat")}


@pytest.fixture
def project(people):
    return people["ann"]("POST", "/projects", {"name": "Lamp shop", "instructions": "Be brief"}).json()["id"]


def _join(people, project, who, role, **kw):
    path = people["ann"]("POST", f"/projects/{project}/invites", {"role": role, **kw}).json()["path"]
    return people[who]("POST", f"/invites/{path.rsplit('/', 1)[1]}/accept")


def _chat(call, project=None, title="Plan"):
    return call("POST", "/conversations", {"title": title, "project_id": project}).json()["id"]


def _say(call, chat, *texts):
    for i, t in enumerate(texts):
        assert call("POST", f"/conversations/{chat}/messages", {"role": ("user", "assistant")[i % 2], "content": t}).status_code == 201


def test_a_stranger_sees_nothing(people, project):
    bob, chat = people["bob"], _chat(people["ann"], project)
    for path in (f"/projects/{project}", f"/projects/{project}/files", f"/projects/{project}/members",
                 f"/projects/{project}/documents", f"/conversations/{chat}", f"/conversations/{chat}/messages",
                 f"/artifacts?project_id={project}"):
        assert bob("GET", path).status_code == 404, path
    assert bob("GET", f"/conversations?project_id={project}").json() == []
    assert bob("POST", f"/projects/{project}/invites", {}).status_code == 404


def test_viewer_reads_and_cannot_change(people, project):
    ann, bob = people["ann"], people["bob"]
    chat = _chat(ann, project)
    _say(ann, chat, "Hello")
    assert _join(people, project, "bob", "viewer").json() == {"project_id": project}

    mine = bob("GET", "/projects").json()
    assert [(p["id"], p["role"], p["owner_name"], p["member_count"]) for p in mine] == [(project, "viewer", "Ann", 1)]
    assert bob("GET", f"/conversations/{chat}/messages").json()[0]["content"] == "Hello"
    assert [c["author_name"] for c in bob("GET", f"/conversations?project_id={project}").json()] == ["Ann"]

    for method, path, body in (
        ("PATCH", f"/projects/{project}", {"name": "Mine now"}),
        ("DELETE", f"/projects/{project}", None),
        ("POST", "/conversations", {"project_id": project}),
        ("POST", f"/conversations/{chat}/messages", {"content": "x"}),
        ("PATCH", f"/conversations/{chat}", {"title": "x"}),
        ("DELETE", f"/conversations/{chat}", None),
        ("POST", "/executions", {"prompt": "hi", "project_id": project}),
        ("POST", "/executions", {"prompt": "hi", "conversation_id": chat}),
        ("POST", f"/projects/{project}/documents", {"name": "a", "content": "b"}),
        ("POST", f"/projects/{project}/workspaces", {"name": "a"}),
        ("POST", f"/projects/{project}/invites", {"role": "editor"}),
        ("POST", "/shares", {"kind": "chat", "conversation_id": chat}),
        ("PATCH", f"/projects/{project}/members/{bob.id}", {"role": "editor"}),
    ):
        assert bob(method, path, body).status_code == 403, (method, path)


def test_editor_works_in_the_project_but_does_not_own_it(people, project):
    ann, bob = people["ann"], people["bob"]
    anns = _chat(ann, project, "Ann's")
    _join(people, project, "bob", "editor")
    bobs = _chat(bob, project, "Bob's")

    run = bob("POST", "/executions", {"prompt": "Write a slogan", "conversation_id": bobs, "mode": "SINGLE"})
    assert run.status_code == 201, run.text
    assert run.json()["project_id"] == project
    sent = ann("GET", f"/conversations/{bobs}/messages").json()[0]
    assert (sent["author_id"], sent["author_name"]) == (bob.id, "Bob")
    assert ann("GET", f"/executions/{run.json()['id']}").status_code == 200
    assert bob("GET", f"/executions/{run.json()['id']}/events/list").status_code == 200
    assert run.json()["id"] in [e["id"] for e in bob("GET", "/executions").json()]

    assert bob("PATCH", f"/projects/{project}", {"instructions": "Be bold"}).json()["role"] == "editor"
    assert bob("PATCH", f"/conversations/{bobs}", {"title": "New name"}).status_code == 200
    for method, path, body in (
        ("PATCH", f"/projects/{project}", {"is_archived": True}),
        ("DELETE", f"/projects/{project}", None),
        ("POST", f"/projects/{project}/duplicate", None),
        ("DELETE", f"/conversations/{anns}", None),
        ("POST", f"/conversations/{bobs}/move", {"project_id": None}),
        ("PATCH", f"/conversations/{bobs}", {"project_id": 0}),
    ):
        assert bob(method, path, body).status_code == 403, (method, path)

    # Ann's own list stays hers; Bob's chat is found inside the project.
    assert [c["id"] for c in ann("GET", "/conversations").json()] == [anns]
    assert [c["id"] for c in bob("GET", "/conversations").json()] == [bobs]
    assert {c["id"] for c in ann("GET", f"/conversations?project_id={project}").json()} == {anns, bobs}


def test_a_shared_project_opens_nothing_else(people, project):
    ann, bob = people["ann"], people["bob"]
    private, other = _chat(ann), ann("POST", "/projects", {"name": "Other"}).json()["id"]
    _join(people, project, "bob", "editor")
    assert bob("GET", f"/conversations/{private}").status_code == 404
    assert bob("GET", f"/projects/{other}").status_code == 404
    # A chat from elsewhere can't be tied to the shared project.
    bobs_own = _chat(bob)
    r = bob("POST", "/executions", {"prompt": "x", "project_id": project, "conversation_id": bobs_own})
    assert r.status_code == 400


def test_removing_or_leaving_ends_access(people, project):
    ann, bob, cat = people["ann"], people["bob"], people["cat"]
    _join(people, project, "bob", "editor")
    _join(people, project, "cat", "viewer")
    bobs = _chat(bob, project)
    assert cat("DELETE", f"/projects/{project}/members/{bob.id}").status_code == 403
    assert ann("DELETE", f"/projects/{project}/members/{bob.id}").status_code == 204
    assert bob("GET", f"/projects/{project}").status_code == 404
    assert bob("GET", f"/conversations/{bobs}").status_code == 404
    assert bob("GET", "/conversations").json() == [] and bob("GET", "/projects").json() == []
    assert cat("DELETE", f"/projects/{project}/members/{cat.id}").status_code == 204
    assert cat("GET", f"/projects/{project}").status_code == 404


def test_invites(client, people, project, db_session):
    ann, bob, cat = people["ann"], people["bob"], people["cat"]
    link = ann("POST", f"/projects/{project}/invites", {"role": "viewer"}).json()
    token = link["path"].rsplit("/", 1)[1]
    assert token not in str(ann("GET", f"/projects/{project}/members").json())
    assert client.get(f"/invites/{token}").json() == {
        "project": "Lamp shop", "invited_by": "Ann", "role": "viewer", "state": "open", "for_one_address": False,
    }
    assert ann("POST", f"/invites/{token}/accept").status_code == 200  # opening your own link doesn't use it up
    assert bob("POST", f"/invites/{token}/accept").status_code == 200
    assert cat("POST", f"/invites/{token}/accept").status_code == 410
    assert client.get(f"/invites/{token}").json()["project"] is None
    assert client.get("/invites/nope").status_code == 404

    # Collaborators don't see addresses; the owner does.
    assert [m["email"] for m in ann("GET", f"/projects/{project}/members").json()["members"]] == ["bob@example.com"]
    _join(people, project, "cat", "viewer")
    assert [m["email"] for m in cat("GET", f"/projects/{project}/members").json()["members"]] == [None, "cat@example.com"]


def test_invites_for_one_address_expired_and_cancelled(people, project, db_session):
    ann = people["ann"]
    assert _join(people, project, "cat", "editor", email="Bob@Example.com").status_code == 403
    assert _join(people, project, "bob", "editor", email="Bob@Example.com").status_code == 200

    old = ann("POST", f"/projects/{project}/invites", {"role": "viewer"}).json()
    db_session.query(ProjectInvite).filter_by(id=old["id"]).update({"expires_at": datetime.now(timezone.utc) - timedelta(days=1)})
    db_session.commit()
    assert people["cat"]("POST", f"/invites/{old['path'].rsplit('/', 1)[1]}/accept").status_code == 410

    gone = ann("POST", f"/projects/{project}/invites", {"role": "viewer"}).json()
    assert ann("DELETE", f"/projects/{project}/invites/{gone['id']}").status_code == 204
    assert people["cat"]("POST", f"/invites/{gone['path'].rsplit('/', 1)[1]}/accept").status_code == 404


def _open(client, link):
    return client.get("/public/shares/" + link["path"].rsplit("/", 1)[1])


def test_chat_link_stops_at_the_moment_it_was_shared(client, people, db_session):
    ann = people["ann"]
    chat = _chat(ann)
    assert ann("POST", "/shares", {"kind": "chat", "conversation_id": chat}).status_code == 400
    _say(ann, chat, "Question", "Answer")
    db_session.add(Message(conversation_id=chat, role="system", content="internal note"))
    db_session.commit()
    link = ann("POST", "/shares", {"kind": "chat", "conversation_id": chat}).json()
    _say(ann, chat, "Private follow-up")
    page = _open(client, link).json()
    assert [(m["role"], m["content"]) for m in page["messages"]] == [("user", "Question"), ("assistant", "Answer")]
    assert set(page) == {"kind", "title", "updated_at", "messages"}

    again = ann("POST", "/shares", {"kind": "chat", "conversation_id": chat}).json()
    assert again["path"] == link["path"]
    assert len(_open(client, link).json()["messages"]) == 3
    assert ann("GET", "/shares").json()[0]["views"] == 2

    assert people["bob"]("DELETE", f"/shares/{link['id']}").status_code == 404
    assert ann("DELETE", f"/shares/{link['id']}").status_code == 204
    assert _open(client, link).status_code == 404


def test_preview_link_can_be_updated_in_place(client, people, project):
    ann, bob = people["ann"], people["bob"]
    body = {"kind": "preview", "title": "Landing", "content": "<h1>One</h1>", "language": "html"}
    assert bob("POST", "/shares", {**body, "project_id": project}).status_code == 404
    _join(people, project, "bob", "editor")
    link = bob("POST", "/shares", {**body, "project_id": project}).json()
    assert bob("PATCH", f"/shares/{link['id']}", {"content": "<h1>Two</h1>", "language": "html"}).status_code == 200
    r = _open(client, link)
    assert r.headers["content-type"].startswith("application/json") and r.json()["content"] == "<h1>Two</h1>"

    # Once out of the project, Bob can switch his link off but not change it. Ann can switch it off too.
    ann("DELETE", f"/projects/{project}/members/{bob.id}")
    assert bob("PATCH", f"/shares/{link['id']}", {"content": "x", "language": "html"}).status_code == 404
    assert [s["id"] for s in ann("GET", f"/shares?project_id={project}").json()] == [link["id"]]
    assert ann("DELETE", f"/shares/{link['id']}").status_code == 204
    assert _open(client, link).status_code == 404


def test_file_and_artifact_links(client, people, project, db_session):
    ann = people["ann"]
    up = ann("POST", f"/projects/{project}/files", files={"file": ("page.html", b"<script>1</script>", "text/html")}).json()
    link = ann("POST", "/shares", {"kind": "file", "project_id": project, "project_file_id": up["id"]}).json()
    assert _open(client, link).json()["file"]["text"] == "<script>1</script>"
    r = client.get(f"/public/shares/{link['path'].rsplit('/', 1)[1]}/download")
    assert r.content == b"<script>1</script>"
    assert "html" not in r.headers["content-type"] and r.headers["content-disposition"].startswith("attachment")
    ann("DELETE", f"/projects/{project}/files/{up['id']}")
    assert _open(client, link).status_code == 404

    org = ann("GET", f"/projects/{project}").json()["organization_id"]
    run = Execution(organization_id=org, project_id=project, user_id=ann.id, status=ExecutionStatus.COMPLETED, prompt="x")
    db_session.add(run)
    db_session.flush()
    art = Artifact(execution_id=run.id, name="notes.md", content_type="text/markdown", extra={"content": "# Hi"})
    db_session.add(art)
    db_session.commit()
    assert [a["id"] for a in ann("GET", f"/artifacts?project_id={project}").json()] == [art.id]
    assert people["bob"]("POST", "/shares", {"kind": "artifact", "artifact_id": art.id}).status_code == 404
    link = ann("POST", "/shares", {"kind": "artifact", "artifact_id": art.id}).json()
    assert link["project_id"] == project
    assert _open(client, link).json()["file"]["text"] == "# Hi"


def test_platform_admin_takes_down_a_page(client, people, admin_token, db_session):
    body = {"kind": "preview", "content": "<p>bad</p>", "language": "html"}
    link = people["bob"]("POST", "/shares", body).json()
    token = link["path"].rsplit("/", 1)[1]
    assert people["ann"]("DELETE", f"/admin/shares/{token}").status_code == 403
    assert client.delete(f"/admin/shares/{token}", headers={"Authorization": f"Bearer {admin_token}"}).status_code == 204
    assert _open(client, link).status_code == 404
    assert db_session.get(ShareLink, link["id"]).content is None
