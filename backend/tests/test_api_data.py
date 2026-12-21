from pathlib import Path

from fastapi.testclient import TestClient

from vector.api.app import AppContext, build_context, create_app
from vector.kernel.config import load_settings

API = "/api/v1"


def test_data_endpoints_require_token(client: TestClient) -> None:
    for method, path in [
        ("get", "/projects"),
        ("post", "/projects"),
        ("get", "/conversations"),
        ("post", "/conversations"),
        ("get", "/conversations/x/messages"),
        ("get", "/database/status"),
        ("post", "/database/backup"),
    ]:
        assert getattr(client, method)(API + path).status_code == 401, path


def test_conversation_flow_over_http(
    client: TestClient, auth: dict[str, str], ctx: AppContext
) -> None:
    project = client.post(f"{API}/projects", json={"name": "Fusion"}, headers=auth)
    assert project.status_code == 201
    pid = project.json()["id"]
    conv = client.post(
        f"{API}/conversations", json={"title": "Plasma", "project_id": pid}, headers=auth
    ).json()
    for text in ("first", "second"):
        r = client.post(
            f"{API}/conversations/{conv['id']}/messages",
            json={"role": "user", "content": text},
            headers=auth,
        )
        assert r.status_code == 201
    msgs = client.get(f"{API}/conversations/{conv['id']}/messages?after_seq=1", headers=auth)
    assert [m["content"] for m in msgs.json()["items"]] == ["second"]
    listed = client.get(f"{API}/conversations?project_id={pid}", headers=auth).json()["items"]
    assert listed[0]["message_count"] == 2

    renamed = client.patch(
        f"{API}/conversations/{conv['id']}",
        json={"expected_version": 1, "title": "Ions"},
        headers=auth,
    )
    assert renamed.json()["title"] == "Ions" and renamed.json()["version"] == 2
    stale = client.patch(
        f"{API}/conversations/{conv['id']}",
        json={"expected_version": 1, "title": "x"},
        headers=auth,
    )
    assert stale.status_code == 409

    assert client.delete(f"{API}/conversations/{conv['id']}", headers=auth).status_code == 204
    assert client.get(f"{API}/conversations/{conv['id']}", headers=auth).status_code == 404
    actions = [r.action for r in ctx.guardian.audit.recent(20)]
    assert {"project.create", "conversation.create", "conversation.delete"} <= set(actions)
    assert ctx.guardian.audit.verify().ok


def test_validation_and_forged_roles_rejected(client: TestClient, auth: dict[str, str]) -> None:
    conv = client.post(f"{API}/conversations", json={}, headers=auth).json()
    url = f"{API}/conversations/{conv['id']}/messages"
    assert (
        client.post(url, json={"role": "assistant", "content": "x"}, headers=auth).status_code
        == 422
    )
    assert client.post(url, json={"role": "user", "content": " "}, headers=auth).status_code == 422
    assert client.post(f"{API}/projects", json={"name": ""}, headers=auth).status_code == 422
    assert (
        client.post(f"{API}/projects", json={"name": "x", "evil": 1}, headers=auth).status_code
        == 422
    )
    assert client.get(f"{API}/projects?limit=500", headers=auth).status_code == 422
    assert (
        client.post(
            f"{API}/conversations/missing/messages",
            json={"role": "user", "content": "x"},
            headers=auth,
        ).status_code
        == 404
    )


def test_database_status_and_backup(
    client: TestClient, auth: dict[str, str], ctx: AppContext
) -> None:
    status = client.get(f"{API}/database/status", headers=auth).json()
    assert status["ok"] and status["integrity"] == "ok" and status["pending_migrations"] == []
    assert status["path_name"] == "vector.db"  # never the absolute path
    r = client.post(f"{API}/database/backup", headers=auth)
    assert r.status_code == 200 and "/" not in r.json()["file"]
    assert client.get(f"{API}/database/status", headers=auth).json()["backups"] == 1
    sys_status = client.get(f"{API}/system/status", headers=auth).json()
    assert sys_status["database"]["ok"] is True


def test_preview_cannot_delete_or_backup(tmp_path: Path) -> None:
    s = load_settings(
        profile="preview", data_dir=str(tmp_path / "d"), frontend_dist=str(tmp_path / "x")
    )
    pctx = build_context(s)
    headers = {"Authorization": f"Bearer {pctx.token}"}
    try:
        with TestClient(create_app(s, pctx), base_url="http://127.0.0.1:8765") as c:
            conv = c.post(f"{API}/conversations", json={}, headers=headers).json()
            assert c.delete(f"{API}/conversations/{conv['id']}", headers=headers).status_code == 403
            assert c.post(f"{API}/database/backup", headers=headers).status_code == 403
            assert c.get(f"{API}/conversations/{conv['id']}", headers=headers).status_code == 200
        denied = [r for r in pctx.guardian.audit.recent(10) if r.outcome == "denied"]
        assert {r.action for r in denied} == {"conversation.delete", "database.backup"}
    finally:
        pctx.close()


def test_a_project_privacy_mark_is_kept_unless_removed_explicitly_and_changes_are_audited(
    client: TestClient, ctx: AppContext, auth: dict[str, str]
) -> None:
    """Security audit: a metadata PATCH that left out "privacy" silently dropped a project's
    local-only mark, and lowering it was not audited."""
    p = client.post(
        "/api/v1/projects",
        headers=auth,
        json={"name": "Private", "metadata": {"privacy": "confidential"}},
    ).json()
    r = client.patch(
        f"/api/v1/projects/{p['id']}",
        headers=auth,
        json={"expected_version": p["version"], "metadata": {"color": "amber"}},
    )
    assert r.status_code == 200
    assert r.json()["metadata"] == {"color": "amber", "privacy": "confidential"}
    r = client.patch(
        f"/api/v1/projects/{p['id']}",
        headers=auth,
        json={"expected_version": r.json()["version"], "metadata": {"privacy": "personal"}},
    )
    assert r.json()["metadata"]["privacy"] == "personal"
    audited = [a for a in ctx.guardian.audit.recent(20) if a.action == "project.privacy"]
    assert len(audited) == 1 and audited[0].payload == {
        "id": p["id"],
        "from": "confidential",
        "to": "personal",
    }
