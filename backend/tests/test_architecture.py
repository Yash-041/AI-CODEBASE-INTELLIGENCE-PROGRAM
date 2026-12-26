"""The architecture map of small projects, and the signals behind it."""

import pytest

from app.architecture import map as maps
from app.architecture.classify import compose_images, find_apps, is_test
from tests.test_graph import build  # noqa: F401

PROJECT = {
    "server/pyproject.toml": """
        [project]
        name = "server"
        dependencies = ["fastapi>=1", "psycopg[binary]"]
    """,
    "server/app/main.py": """
        from fastapi import FastAPI
        from app.models import User
        from app.helpers import clean
        app = FastAPI()
        @app.get("/api/users")
        def users():
            clean()
            return User()
    """,
    "server/app/models.py": """
        from sqlalchemy.orm import DeclarativeBase
        class Base(DeclarativeBase): ...
        class User(Base): ...
    """,
    "server/app/helpers.py": "def clean(): ...",
    "server/app/migrations/0001.py": "x = 1",
    "server/tests/test_main.py": "from app.main import users\nusers()",
    "web/package.json": '{"name": "web", "dependencies": {"react": "1", "@sentry/react": "1"}}',
    "web/src/App.tsx": """
        import { load } from "./api"
        export const App = () => <Page onOpen={() => load()} />
    """,
    "web/src/api.ts": 'export const load = () => fetch("/api/users")',
    "web/src/style.css": "a {}",
    "compose.yml": """
        services:
          db:
            image: pgvector/pgvector:pg17
          web:
            image: "nginx"
    """,
    "docs/guide.md": "# Not code",
    "tools/run.sh": "echo",
}


@pytest.fixture
def project(build, api):  # noqa: F811
    maps._maps.clear()
    run = build(files=PROJECT)
    base = f"/api/v1/analyses/{run['id']}/architecture"

    def get(path="", **params):
        response = api.get(base + path, params=params)
        assert response.status_code == 200, response.text
        return response.json()

    return get


def edges(data):
    names = {n["id"]: n["label"] for n in data["nodes"]}
    return {(names[e["source"]], names[e["target"]]): set(e["types"]) for e in data["edges"]}


def test_layers_and_reasons(project):
    everything = project(open=["app:server", "app:web", "layer:server:data"])
    assert everything["layers"] == {
        "frontend": 3, "backend": 2, "data": 2, "infrastructure": 1, "tests": 1, "other": 1,
    }  # fmt: skip
    assert everything["files_on_map"] == 10

    def reasons(group):
        found = project("/details", id=group)["signals"]
        return {(s["rule"], s["detail"], s["line"]) for s in found}

    assert reasons("layer:server:data") == {
        ("defines_model", "Base", 2), ("migration_file", "", None),
    }  # fmt: skip
    assert reasons("layer:server:backend") == {
        ("declares_routes", "1 (fastapi)", 5), ("application_uses", "fastapi", None),
    }  # fmt: skip
    assert reasons("app:web") == {
        ("defines_component", "App", 2), ("ui_language", "CSS", None),
        ("application_uses", "react", None),
    }  # fmt: skip
    assert project("/details", id="layer::other")["unclassified"] == 1


def test_first_view_and_opening(project):
    data = project()
    nodes = {n["id"]: n for n in data["nodes"]}
    assert nodes["app:server"]["open"]
    assert nodes["layer:server:backend"]["parent"] == "app:server"
    assert {n["label"] for n in data["nodes"] if n["kind"] in ("database", "service")} == {
        "PostgreSQL", "Sentry",
    }  # fmt: skip

    closed = project(open=[""])
    assert not any(n["open"] for n in closed["nodes"])
    links = edges(closed)
    assert links["web", "server"] == {"REQUESTS"}
    assert links["server", "PostgreSQL"] == {"CONNECTS"}  # listed, never imported
    # The image in compose.yml, which belongs to no application.
    assert links["Other files", "PostgreSQL"] == {"CONNECTS"}
    assert not nodes["outside"]["open"]
    assert links["web", "Sentry"] == {"CONNECTS"}

    opened = edges(project(open=["app:server"]))
    assert opened["Backend", "Data"] == {"CALLS", "IMPORTS"}
    assert opened["Tests", "Backend"] == {"CALLS", "IMPORTS"}
    # An open box keeps the links that belong to it as a whole.
    assert opened["server", "PostgreSQL"] == {"CONNECTS"}


def test_evidence(project):
    page = project("/evidence", source="app:web", target="app:server")
    [request] = page["items"]
    assert (request["type"], request["path"], request["line"]) == ("REQUESTS", "web/src/api.ts", 1)
    assert (request["target"], request["rule"]) == ("GET /api/users", "same_url")

    listed = project("/evidence", source="app:server", target="service:PostgreSQL")["items"]
    assert [(i["rule"], i["path"], i["line"]) for i in listed] == [
        ("lists_package", "server/pyproject.toml", 3)
    ]
    image = project("/evidence", source="layer::infrastructure", target="service:PostgreSQL")
    assert [(i["rule"], i["line"]) for i in image["items"]] == [("compose_image", 3)]


def test_search_and_focus(project):
    hits = project("/search", q="user")
    assert {(h["name"], h["kind"]) for h in hits} == {
        ("User", "class"), ("users", "function"), ("GET /api/users", "route"),
    }  # fmt: skip
    assert hits[0]["name"] == "User"
    [hit, *_] = project("/search", q="helpers.py")
    file_id = hit["file_id"]
    assert (hit["id"], hit["kind"]) == (file_id, "file")
    data = project(open=[""], focus=file_id)
    assert data["focus"] == file_id
    assert file_id in {n["id"] for n in data["nodes"]}


def test_errors(project, api, build):  # noqa: F811
    run = build(files=PROJECT)
    base = f"/api/v1/analyses/{run['id']}/architecture"
    assert api.get(f"{base}/details", params={"id": "nope"}).status_code == 404
    assert api.get(f"{base}/details", params={"id": "rest:nope"}).status_code == 404
    assert api.get(f"{base}/search", params={"q": " "}).json() == []


def test_crowded_groups_are_summed_up(build, api, monkeypatch):  # noqa: F811
    monkeypatch.setattr(maps, "MAX_CHILDREN", 4)
    files = {f"lib/m{i}.py": f"def f{i}(): ..." for i in range(9)}
    files["lib/top.py"] = "from lib import m8, m7\nm8.f8()\nm7.f7()"
    run = build(files=files)
    base = f"/api/v1/analyses/{run['id']}/architecture"
    data = api.get(base).json()
    labels = [n["label"] for n in data["nodes"] if n["parent"]]
    assert labels == ["top.py", "m7.py", "m8.py", "7 more"]
    [rest] = [n for n in data["nodes"] if n["kind"] == "rest"]
    assert (rest["files"], rest["can_open"]) == (7, False)
    details = api.get(f"{base}/details", params={"id": rest["id"]}).json()
    assert len(details["key_files"]) == 7
    # Focusing on a file takes it out of the crowd.
    hidden = api.get(f"{base}/search", params={"q": "m0.py"}).json()[0]["file_id"]
    data = api.get(base, params={"focus": hidden}).json()
    assert [n["label"] for n in data["nodes"] if n["parent"]][-2:] == ["m0.py", "6 more"]


def test_apps_and_tests_are_recognised():
    apps = find_apps(
        [
            (1, "package.json", '{"type": "module"}'),
            (2, "a/package.json", '{"name": "a", "dependencies": {"next": "1", "express": "1"}}'),
            (3, "b/requirements.txt", "# comment\nDjango==5\n-r x.txt"),
            (4, "tests/fixtures/package.json", '{"name": "x"}'),
            (5, "c/pyproject.toml", "[tool.ruff]\nline-length = 1"),
            (6, "d/pyproject.toml", "broken ["),
        ]
    )
    assert {path: app.layer for path, app in apps.items()} == {"a": None, "b": "backend", "d": None}
    assert apps["b"].packages["django"] == (3, 2)
    assert compose_images('image: "docker.io/bitnami/redis:7"\n  image: ${X}') == [("redis", 1)]
    for path in ("tests/a.py", "a/test_x.py", "a/x.spec.ts", "src/__tests__/a.js", "conftest.py"):
        assert is_test(path), path
    for path in ("src/contest.py", "src/latest/a.py", "attestation.ts"):
        assert not is_test(path), path
