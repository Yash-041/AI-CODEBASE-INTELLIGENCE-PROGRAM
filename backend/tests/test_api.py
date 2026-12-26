import uuid
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import func, select

from app.errors import TransientError
from app.models import AnalysisRun, File, Repository, User, Workspace
from app.services.runs import execute_run
from tests.conftest import SHA

URL = "https://github.com/octo/demo"


def connect(api, url=URL):
    response = api.post("/api/v1/repositories", json={"url": url})
    assert response.status_code == 201, response.text
    return response.json()


def start(api, repo, **body):
    return api.post(f"/api/v1/repositories/{repo['id']}/analyses", json=body)


def get_run(api, run):
    return api.get(f"/api/v1/analyses/{run['id']}").json()


def code(response):
    return response.json()["error"]["code"]


def test_models_match_migrations(database):
    command.check(database)


def test_connect_scan_and_browse(api, github, queue):
    repo = connect(api)
    assert (repo["owner"], repo["default_branch"]) == ("octo", "main")
    assert connect(api)["id"] == repo["id"]
    branches = api.get(f"/api/v1/repositories/{repo['id']}/branches").json()
    assert branches == {"branches": ["main", "feature/login"], "truncated": False}

    response = start(api, repo, ref="feature/login")
    assert response.status_code == 202
    run = response.json()
    assert (run["status"], run["commit_sha"], run["ref"]) == ("queued", SHA, "feature/login")
    assert start(api, repo).json()["id"] == run["id"]
    assert queue == [uuid.UUID(run["id"])]
    assert code(api.get(f"/api/v1/analyses/{run['id']}/tree")) == "analysis_not_completed"

    execute_run(queue[0], github.client())
    execute_run(queue[0], github.client())  # duplicate delivery is harmless
    done = get_run(api, run)
    assert done["status"] == "completed"
    assert done["summary"]["files_included"] == 3

    root = api.get(f"/api/v1/analyses/{run['id']}/tree").json()
    assert root["commit_sha"] == SHA
    assert [c["name"] for c in root["children"]] == [
        "src", "web", ".env", "package-lock.json", "README.md",
    ]  # fmt: skip
    web = api.get(f"/api/v1/analyses/{run['id']}/tree", params={"path": "web"}).json()["children"]
    assert [(c["path"], c["type"], c["file_count"]) for c in web] == [
        ("web/node_modules", "directory", 2),
        ("web/index.ts", "file", 1),
    ]
    missing = api.get(f"/api/v1/analyses/{run['id']}/tree", params={"path": "s%"})
    assert missing.status_code == 404

    listed = api.get("/api/v1/repositories").json()
    assert listed[0]["latest_analysis"]["id"] == run["id"]
    assert start(api, repo).json()["id"] != run["id"]  # finished scans can be repeated


def test_ref_from_url(api):
    assert connect(api, URL + "/tree/feature/login/src")["requested_ref"] == "feature/login"
    assert connect(api, URL + "/tree/v1.0")["requested_ref"] == "v1.0"


def test_errors(api, github):
    assert code(api.post("/api/v1/repositories", json={})) == "invalid_request"
    assert code(api.post("/api/v1/repositories", json={"url": "x"})) == "invalid_repository_url"
    repo = connect(api)
    assert code(start(api, repo, ref="nope")) == "ref_not_found"
    github.repo["private"] = True
    assert code(start(api, repo)) == "repository_not_accessible"
    refused = api.post("/api/v1/repositories", json={"url": URL})
    assert (refused.status_code, code(refused)) == (404, "repository_not_accessible")
    assert api.get("/api/v1/health", headers={"host": "evil.test"}).status_code == 400


def test_cancel_queued_and_running(api, github, queue):
    repo = connect(api)
    run = start(api, repo).json()
    assert api.post(f"/api/v1/analyses/{run['id']}/cancel").json()["status"] == "cancelled"
    execute_run(queue[0], github.client())
    assert get_run(api, run)["status"] == "cancelled"

    run = start(api, repo).json()
    github.on_archive = lambda: api.post(f"/api/v1/analyses/{run['id']}/cancel")
    execute_run(queue[1], github.client())
    assert get_run(api, run)["status"] == "cancelled"


def test_delete_removes_everything_even_mid_scan(api, github, queue, db):
    repo = connect(api)
    start(api, repo)
    execute_run(queue[0], github.client())
    start(api, repo)
    path = f"/api/v1/repositories/{repo['id']}"
    github.on_archive = lambda: api.delete(path)
    execute_run(queue[1], github.client())
    assert api.get(path).status_code == 404
    for model in (Repository, AnalysisRun, File):
        assert db.scalar(select(func.count()).select_from(model)) == 0


def test_transient_failure_retries_then_fails(api, github, queue):
    run = start(api, connect(api)).json()
    github.archive_status = 503
    for _ in range(2):
        with pytest.raises(TransientError):
            execute_run(queue[0], github.client())
        assert get_run(api, run)["status"] == "queued"
    execute_run(queue[0], github.client())
    failed = get_run(api, run)
    assert (failed["status"], failed["error_code"]) == ("failed", "github_unavailable")


def test_stale_run_expires(api, db):
    repo = connect(api)
    run = start(api, repo).json()
    db.get_one(AnalysisRun, uuid.UUID(run["id"])).updated_at = datetime.now(UTC) - timedelta(days=1)
    db.commit()
    assert get_run(api, run)["error_code"] == "stalled"
    assert start(api, repo).json()["id"] != run["id"]


def test_queue_outage_is_reported(api, monkeypatch):
    def broken(_):
        raise ConnectionError

    monkeypatch.setattr("app.api.repositories.enqueue_scan", broken)
    repo = connect(api)
    response = start(api, repo)
    assert (response.status_code, code(response)) == (503, "queue_unavailable")
    latest = api.get(f"/api/v1/repositories/{repo['id']}").json()["latest_analysis"]
    assert latest["status"] == "failed"


def test_other_workspaces_are_invisible(api, db):
    user = User(email="other@example.test", auth_provider="test")
    db.add(user)
    db.flush()
    workspace = Workspace(owner_user_id=user.id, name="Other")
    db.add(workspace)
    db.flush()
    repo = Repository(
        workspace_id=workspace.id, provider_repo_id=7, owner="octo", name="demo",
        visibility="public", default_branch="main",
    )  # fmt: skip
    db.add(repo)
    db.flush()
    run = AnalysisRun(
        repository_id=repo.id, ref="main", commit_sha=SHA, scanner_version="1", status="completed"
    )
    db.add(run)
    db.commit()

    assert api.get("/api/v1/repositories").json() == []
    base, analysis = f"/api/v1/repositories/{repo.id}", f"/api/v1/analyses/{run.id}"
    for method, url in [
        ("GET", base), ("DELETE", base), ("GET", f"{base}/branches"), ("GET", f"{base}/analyses"),
        ("POST", f"{base}/analyses"), ("GET", analysis), ("GET", f"{analysis}/tree"),
        ("POST", f"{analysis}/cancel"),
    ]:  # fmt: skip
        response = api.request(method, url, json={} if method == "POST" else None)
        assert response.status_code == 404, (method, url)


def test_refuses_to_run_without_auth_outside_development(api, monkeypatch):
    from app.config import Settings

    monkeypatch.setattr("app.api.deps.get_settings", lambda: Settings(environment="production"))
    assert code(api.get("/api/v1/repositories")) == "auth_not_configured"
