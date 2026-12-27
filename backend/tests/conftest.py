"""Tests use a separate database on the docker-compose Postgres, and never call GitHub."""

import os

TEST_DB = os.environ.get("TEST_DB", "codeintel_test")
BASE = "postgresql+psycopg://codeintel:codeintel@127.0.0.1:5440"
os.environ["DATABASE_URL"] = f"{BASE}/{TEST_DB}"
os.environ["GITHUB_TOKEN"] = ""
os.environ["GROQ_API_KEY"] = ""
os.environ["ENVIRONMENT"] = "development"

import hashlib  # noqa: E402
import io  # noqa: E402
import tarfile  # noqa: E402
from pathlib import Path  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from app.api import repositories  # noqa: E402
from app.api.deps import github_client  # noqa: E402
from app.db import get_engine, new_session  # noqa: E402
from app.main import app  # noqa: E402
from app.services.github import GitHubClient  # noqa: E402

SHA = "a" * 40


class FakeGitHub:
    """Answers the handful of GitHub endpoints the app uses, for octo/demo."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {
            "README.md": b"# Demo\n",
            "package-lock.json": b"{}",
            ".env": b"SECRET=1",
            "src/app.py": b"import os\nprint(os.name)\n",
            "src/logo.png": b"\x89PNG",
            "src/data.txt": b"a\0b",
            "web/index.ts": b"export const x = 1\n",
            "web/node_modules/a/index.js": b"x",
            "web/node_modules/b/index.js": b"y",
        }
        self.extra_tree: list[dict] = []
        self.not_archived: set[str] = set()
        self.repo = {
            "id": 7,
            "name": "demo",
            "owner": {"login": "octo"},
            "private": False,
            "default_branch": "main",
            "description": "A demo",
        }
        self.branches = ["feature/login", "main"]
        self.truncated = False
        self.archive_status = 200
        self.archive_override: bytes | None = None
        self.api_response: httpx.Response | None = None
        self.on_archive = lambda: None

    def client(self) -> GitHubClient:
        return GitHubClient(httpx.MockTransport(self.handle))

    def archive(self) -> bytes:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
            for path, data in self.files.items():
                if path in self.not_archived:
                    continue
                info = tarfile.TarInfo(f"demo-{SHA}/{path}")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        return buffer.getvalue()

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "codeload.github.com":
            self.on_archive()
            body = self.archive() if self.archive_override is None else self.archive_override
            # An iterator keeps the body unread, like a real network stream.
            return httpx.Response(self.archive_status, content=iter([body]))
        if self.api_response is not None:
            return self.api_response
        path = request.url.path
        if path == "/repos/octo/demo":
            return httpx.Response(200, json=self.repo)
        if path == "/repos/octo/demo/branches":
            return httpx.Response(200, json=[{"name": b} for b in self.branches])
        if path.startswith("/repos/octo/demo/commits/"):
            ref = path.removeprefix("/repos/octo/demo/commits/")
            known = ref in (*self.branches, SHA)
            return httpx.Response(200, text=SHA) if known else httpx.Response(422)
        if path.startswith("/repos/octo/demo/git/trees/"):
            tree = [
                {
                    "path": p,
                    "mode": "100644",
                    "type": "blob",
                    "sha": hashlib.sha1(d).hexdigest(),
                    "size": len(d),
                }
                for p, d in self.files.items()
            ]
            return httpx.Response(
                200, json={"tree": tree + self.extra_tree, "truncated": self.truncated}
            )
        return httpx.Response(404)


@pytest.fixture
def github() -> FakeGitHub:
    return FakeGitHub()


def fresh_database() -> Config:
    """An empty test database. Refuses to go on if the app would use any other one."""
    used = get_engine().url.database
    if used != TEST_DB or TEST_DB == "codeintel" or not TEST_DB.startswith("codeintel_"):
        raise RuntimeError(f"The app is set to use {used!r}, not the test database {TEST_DB!r}.")
    admin = create_engine(f"{BASE}/codeintel", isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
        connection.execute(text(f"CREATE DATABASE {TEST_DB}"))
    admin.dispose()
    config = Config(Path(__file__).parents[1] / "alembic.ini")
    command.upgrade(config, "head")
    return config


@pytest.fixture(scope="session")
def database():
    yield fresh_database()
    get_engine().dispose()


@pytest.fixture
def db(database):
    with new_session() as session:
        session.execute(text("TRUNCATE users CASCADE"))
        session.commit()
        yield session


@pytest.fixture
def queue(monkeypatch) -> list:
    sent: list = []
    monkeypatch.setattr(repositories, "enqueue_scan", sent.append)
    return sent


@pytest.fixture
def api(db, github, queue):
    app.dependency_overrides[github_client] = github.client
    with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
        yield client
    app.dependency_overrides.clear()
