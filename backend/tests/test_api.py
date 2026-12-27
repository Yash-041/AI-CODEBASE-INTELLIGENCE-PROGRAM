import uuid
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import func, select

from app.errors import TransientError
from app.models import (
    AnalysisRun,
    CallSite,
    Export,
    File,
    FileContent,
    Import,
    Node,
    Repository,
    Route,
    Symbol,
    User,
    Workspace,
)  # fmt: skip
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
    for model in (
        Repository,
        AnalysisRun,
        File,
        FileContent,
        Symbol,
        Import,
        Export,
        CallSite,
        Route,
    ):
        assert db.scalar(select(func.count()).select_from(model)) == 0


def test_only_the_newest_scans_of_a_branch_are_kept(api, github, queue, db):
    repo = connect(api)

    def scanned(ref):
        run = start(api, repo, ref=ref).json()
        execute_run(queue[-1], github.client())
        assert get_run(api, run)["status"] == "completed"
        return run["id"]

    other = scanned("feature/login")
    runs = [scanned("main") for _ in range(3)]
    # A scan that fails takes no place.
    github.archive_status = 404
    failed = start(api, repo).json()["id"]
    execute_run(queue[-1], github.client())
    left = {r["id"] for r in api.get(f"/api/v1/repositories/{repo['id']}/analyses").json()}
    assert left == {other, *runs[1:], failed}
    assert {str(i) for i in db.scalars(select(File.analysis_run_id))} == {other, *runs[1:]}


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
    db.flush()
    file = File(analysis_run_id=run.id, path="a.py", status="included", size=1)
    db.add(file)
    db.flush()
    symbol = Symbol(
        analysis_run_id=run.id, file_id=file.id, kind="function", name="f", qualified_name="f",
        start_line=1, end_line=1, signature="def f()", details={},
    )  # fmt: skip
    db.add(symbol)
    db.flush()
    db.add(Node(id=symbol.id, analysis_run_id=run.id, kind="function", name="f", details={}))
    db.commit()

    assert api.get("/api/v1/repositories").json() == []
    base, analysis = f"/api/v1/repositories/{repo.id}", f"/api/v1/analyses/{run.id}"
    for method, url in [
        ("GET", base), ("DELETE", base), ("GET", f"{base}/branches"), ("GET", f"{base}/analyses"),
        ("POST", f"{base}/analyses"), ("GET", analysis), ("GET", f"{analysis}/tree"),
        ("POST", f"{analysis}/cancel"), ("GET", f"{analysis}/symbols"),
        ("GET", f"{analysis}/routes"),
        ("GET", f"{analysis}/architecture"),
        ("GET", f"{analysis}/architecture/details?id=root"),
        ("GET", f"{analysis}/architecture/evidence?source=a&target=b"),
        ("GET", f"{analysis}/architecture/search?q=f"),
        ("GET", f"/api/v1/files/{file.id}"), ("GET", f"/api/v1/symbols/{symbol.id}"),
        ("GET", f"/api/v1/symbols/{symbol.id}/relationships"),
        ("GET", f"/api/v1/nodes/{symbol.id}/relationships"),
        ("GET", f"/api/v1/nodes/{symbol.id}/neighborhood"),
    ]:  # fmt: skip
        response = api.request(method, url, json={} if method == "POST" else None)
        assert response.status_code == 404, (method, url)


def test_refuses_to_run_without_auth_outside_development(api, monkeypatch):
    from app.config import Settings

    monkeypatch.setattr("app.api.deps.get_settings", lambda: Settings(environment="production"))
    assert code(api.get("/api/v1/repositories")) == "auth_not_configured"


SERVICE = b"""from fastapi import APIRouter
router = APIRouter(prefix="/users")

class UserRepo:
    def find_user(self, id):
        return self.db.get(id)

@router.get("/{id}")
def find(id):
    return UserRepo().find_user(id)
"""


def test_code_endpoints(api, github, queue):
    github.files["src/users.py"] = SERVICE
    run = start(api, connect(api)).json()
    execute_run(queue[0], github.client())
    base = f"/api/v1/analyses/{run['id']}"

    found = api.get(f"{base}/symbols", params={"q": "FIND"}).json()
    assert found["total"] == 2
    assert [(s["qualified_name"], s["path"]) for s in found["items"]] == [
        ("find", "src/users.py"),
        ("UserRepo.find_user", "src/users.py"),
    ]
    assert api.get(f"{base}/symbols", params={"q": "f_nd"}).json()["total"] == 0
    page = api.get(f"{base}/symbols", params={"kind": "method", "limit": 1}).json()
    assert (page["total"], len(page["items"])) == (1, 1)

    symbol = api.get(f"/api/v1/symbols/{found['items'][0]['id']}").json()
    assert (symbol["start_line"], symbol["end_line"], symbol["commit_sha"]) == (8, 10, SHA)
    assert [c["callee"] for c in symbol["calls"]] == ["UserRepo", "UserRepo().find_user"]

    [route] = api.get(f"{base}/routes").json()["items"]
    assert (route["method"], route["prefix"], route["path"]) == ("GET", "/users", "/{id}")
    assert route["handler_id"] == symbol["id"]

    file = api.get(f"/api/v1/files/{symbol['file_id']}").json()
    assert file["content"].encode() == SERVICE
    assert [s["qualified_name"] for s in file["symbols"]] == [
        "UserRepo", "UserRepo.find_user", "find",
    ]  # fmt: skip
    assert file["symbols"][1]["parent_id"] == file["symbols"][0]["id"]
    assert (len(file["imports"]), len(file["routes"])) == (1, 1)

    root = api.get(f"{base}/tree").json()["children"]
    secret = next(c for c in root if c["name"] == ".env")
    skipped = api.get(f"/api/v1/files/{secret['file_id']}").json()
    assert (skipped["content"], skipped["skip_reason"]) == (None, "sensitive")


@pytest.mark.parametrize("outcome", ["cancelled", "failed"])
def test_unfinished_scans_leave_no_partial_results(api, github, queue, db, monkeypatch, outcome):
    monkeypatch.setattr("app.services.store.MAX_ROWS", 1)  # write after every file
    run = start(api, connect(api)).json()

    def interrupt():
        assert db.scalar(select(func.count()).select_from(File)) > 0
        db.rollback()
        if outcome == "cancelled":
            api.post(f"/api/v1/analyses/{run['id']}/cancel")
        else:
            raise RuntimeError

    github.on_archive = interrupt
    execute_run(queue[0], github.client())
    assert get_run(api, run)["status"] == outcome
    assert db.scalar(select(func.count()).select_from(File)) == 0


def test_typescript_facts_are_stored(api, github, queue):
    github.files["web/App.tsx"] = b"""import { load } from "./api"
export const App = () => <Page onOpen={() => load(new Date())} />
export * from "./api"
"""
    github.files["web/broken.ts"] = b"export const a = = 1\nfunction ok() {}\n"
    run = start(api, connect(api)).json()
    execute_run(queue[0], github.client())
    summary = get_run(api, run)["summary"]
    assert (summary["files_partial"], summary["exports"]) == (1, 4)

    search = f"/api/v1/analyses/{run['id']}/symbols"
    [app_symbol] = api.get(search, params={"q": "App"}).json()["items"]
    assert app_symbol["details"] == {"component": True, "exported": True}
    calls = api.get(f"/api/v1/symbols/{app_symbol['id']}").json()["calls"]
    assert [(c["kind"], c["callee"]) for c in calls] == [
        ("new", "Date"), ("call", "load"), ("jsx", "Page"),
    ]  # fmt: skip
    file = api.get(f"/api/v1/files/{app_symbol['file_id']}").json()
    assert [(e["name"], e["module"]) for e in file["exports"]] == [("App", None), ("*", "./api")]
