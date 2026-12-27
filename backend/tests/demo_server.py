"""The API for the browser tests, on port 8011: its own database, and a faked GitHub and AI model.

Run with: uv run python -m tests.demo_server
"""

import os
import threading
from textwrap import dedent

os.environ["TEST_DB"] = "codeintel_e2e"

# This must be the first import: it points the app at the test database before the app is loaded.
from tests.conftest import FakeGitHub, fresh_database  # isort: skip  # noqa: E402

import httpx  # noqa: E402
import uvicorn  # noqa: E402
from pydantic import SecretStr  # noqa: E402

from app.api import repositories  # noqa: E402
from app.api.ai import client_for_ai  # noqa: E402
from app.api.deps import github_client  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.main import app  # noqa: E402
from app.services.runs import execute_run  # noqa: E402
from tests.test_ai import SYSTEM, FakeModel, claim, reply  # noqa: E402

github = FakeGitHub()
github.files = {path: dedent(text).lstrip().encode() for path, text in SYSTEM.items()}


class Model(FakeModel):
    """Tells a flow of two steps when it is asked for one, and gives the same answer to the rest."""

    def handle(self, request: httpx.Request) -> httpx.Response:
        if b"flow_title" not in request.content:
            return super().handle(request)
        told = FakeModel()
        told.content = FLOW
        return told.handle(request)


def step(title: str, evidence: int) -> dict:
    source = {"evidence": evidence, "first_line": 1, "last_line": 999}
    return {
        "title": title, "call": "", "receives": "Nothing", "returns": "Notes",
        "text": f"This is where it does: {title}.", "place": "server", "sources": [source],
    }  # fmt: skip


FLOW = {
    "found": True, "places": [], "flow_title": "How notes load", "summary": "Notes are read.",
    "steps": [step("Take the request", 1), step("Read the notes", 2)],
    "caveats": [], "next_questions": [],
}  # fmt: skip
model = Model()
model.content = reply(claim("The answer starts at the first piece of evidence.", (1, 1, 999))) | {
    "boxes": ["web", "Backend"]
}


def model_client():
    with httpx.Client(base_url="http://ai/", transport=httpx.MockTransport(model.handle)) as client:
        yield client


def scan(run_id) -> None:
    threading.Thread(target=execute_run, args=(run_id, github.client()), daemon=True).start()


if __name__ == "__main__":
    fresh_database()
    get_settings().groq_api_key = SecretStr("test-key")
    repositories.enqueue_scan = scan
    app.dependency_overrides[github_client] = github.client
    app.dependency_overrides[client_for_ai] = model_client
    uvicorn.run(app, host="127.0.0.1", port=8011)
