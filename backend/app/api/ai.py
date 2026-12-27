"""Explanations and answers written by a language model from evidence in the scan."""

import uuid
from collections.abc import Iterator
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends

from app.ai import answers, evidence
from app.ai.provider import ai_client, is_enabled
from app.api.deps import Db, OwnedRun, WorkspaceId
from app.api.graph import visible_node
from app.api.schemas import AiAnswer, AiStatus, QuestionIn
from app.config import get_settings
from app.errors import AppError
from app.models import AnalysisRun, Repository
from app.services.redact import redact

router = APIRouter(tags=["ai"])


def client_for_ai() -> Iterator[httpx.Client]:
    with ai_client() as client:
        yield client


Ai = Annotated[httpx.Client, Depends(client_for_ai)]
About = Literal["code", "impact"]


@router.get("/ai")
def get_status() -> AiStatus:
    settings = get_settings()
    host = httpx.URL(settings.ai_base_url).host
    return AiStatus(enabled=is_enabled(), model=settings.ai_model, host=host)


def _explain(
    node_id: uuid.UUID, about: About, db: Db, workspace_id: uuid.UUID, client: httpx.Client | None
) -> AiAnswer | None:
    node, run_id = visible_node(node_id, db, workspace_id)
    found = (
        evidence.for_node(db, node)
        if about == "code"
        else evidence.for_impact(db, node, workspace_id)
    )
    if not found:
        return answers.nothing_found()
    kind = "the API route" if node.kind == "route" else f"the {node.kind}"
    task = answers.TASKS[about].format(name=f"{kind} `{node.name}`")
    run = db.get(AnalysisRun, run_id)
    repo = db.get(Repository, run.repository_id)
    schema = answers.EXPLANATION if about == "code" else answers.REPLY
    messages = answers.build(repo, run, found, task)
    return answers.answer(db, repo.id, messages, schema, found, client)


@router.get("/nodes/{node_id}/explanation")
def get_explanation(
    node_id: uuid.UUID, db: Db, workspace_id: WorkspaceId, about: About = "code"
) -> AiAnswer | None:
    """An explanation that was written before, or null. Never asks the model."""
    return _explain(node_id, about, db, workspace_id, None)


@router.post("/nodes/{node_id}/explanation")
def create_explanation(
    node_id: uuid.UUID, db: Db, workspace_id: WorkspaceId, client: Ai, about: About = "code"
) -> AiAnswer:
    return _explain(node_id, about, db, workspace_id, client)


@router.post("/analyses/{analysis_id}/questions")
def ask_question(
    run: OwnedRun, body: QuestionIn, db: Db, workspace_id: WorkspaceId, client: Ai
) -> AiAnswer:
    if run.status != "completed":
        raise AppError(409, "analysis_not_completed", "Results are ready once the scan ends.")
    # People paste errors and settings; those must not carry secrets to the model either.
    question = redact(body.question.strip())[0]
    history = [(redact(t.question)[0], redact(t.answer)[0]) for t in body.history]
    before = history[-1][0] if history else ""
    found = evidence.for_question(db, run, question, workspace_id, body.file_id, before)
    if not found:
        return answers.nothing_found()
    repo = db.get(Repository, run.repository_id)
    task = f"Question: {question}\nSuggest up to 3 short next questions about this repository."
    messages = answers.build(repo, run, found, task, history)
    return answers.answer(db, repo.id, messages, answers.REPLY, found, client)
