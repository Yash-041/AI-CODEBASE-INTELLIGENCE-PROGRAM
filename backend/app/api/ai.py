"""Explanations and answers written by a language model from evidence in the scan."""

import uuid
from collections.abc import Iterator
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.ai import answers, evidence, map_chat, tour, walkthrough
from app.ai.provider import ai_client, is_enabled
from app.api.deps import Db, OwnedRun, WorkspaceId
from app.api.graph import visible_node
from app.api.schemas import (
    AiAnswer,
    AiStatus,
    FileSummary,
    FirstFile,
    FlowQuestionIn,
    MapAnswer,
    MapQuestionIn,
    NamedFile,
    QuestionIn,
    SystemLink,
    SystemModule,
    SystemPart,
    SystemView,
    Walkthrough,
    WalkthroughIn,
)
from app.architecture.map import architecture_of
from app.architecture.parts import system_of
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
    task = (
        f"Question: {question}\nSuggest up to 3 short next questions about this repository. "
        f"Write everything in {evidence.language(question)}."
    )
    messages = answers.build(repo, run, found, task, history)
    return answers.answer(db, repo.id, messages, answers.REPLY, found, client)


@router.post("/analyses/{analysis_id}/walkthrough")
def walk_through(run: OwnedRun, body: WalkthroughIn, db: Db, client: Ai) -> Walkthrough:
    """How a feature works, as steps in the order they happen."""
    if run.status != "completed":
        raise AppError(409, "analysis_not_completed", "Results are ready once the scan ends.")
    return walkthrough.tell(db, run, redact(body.question.strip())[0], client)


@router.post("/analyses/{analysis_id}/walkthrough/questions")
def ask_about_flow(
    run: OwnedRun, body: FlowQuestionIn, db: Db, workspace_id: WorkspaceId, client: Ai
) -> AiAnswer:
    """A doubt or a follow-up about a flow, answered from the code of its steps and what fits."""
    if run.status != "completed":
        raise AppError(409, "analysis_not_completed", "Results are ready once the scan ends.")
    question = redact(body.question.strip())[0]
    history = [(redact(t.question)[0], redact(t.answer)[0]) for t in body.history]
    at = min(body.at, len(body.steps) - 1)
    found = walkthrough.for_doubt(db, run, body.steps, at, question, workspace_id)
    if not found:
        return answers.nothing_found()
    repo = db.get(Repository, run.repository_id)
    task = walkthrough.DOUBT.format(
        question=question, step=at + 1, language=evidence.language(question)
    )
    messages = answers.build(repo, run, found, task, history)
    answer = answers.answer(db, repo.id, messages, answers.REPLY, found, client)
    for claim in (c for section in answer.sections for c in section.claims):
        claim.text = walkthrough.told(claim.text)
    return answer


@router.post("/analyses/{analysis_id}/architecture/questions")
def ask_about_map(
    run: OwnedRun, body: MapQuestionIn, db: Db, workspace_id: WorkspaceId, client: Ai
) -> MapAnswer:
    """Answers from the boxes and arrows on screen, and names the boxes it is about."""
    if run.status != "completed":
        raise AppError(409, "analysis_not_completed", "Results are ready once the scan ends.")
    if not (run.summary or {}).get("graph"):
        raise AppError(409, "rescan_needed", "Scan again to ask about the map.")
    return map_chat.reply(
        db, run, redact(body.question.strip())[0], body.open, body.focus, body.picked,
        [(redact(t.question)[0], redact(t.answer)[0]) for t in body.history], workspace_id, client,
    )  # fmt: skip


def _system(run: AnalysisRun, db: Session, client: httpx.Client | None) -> SystemView:
    if run.status != "completed":
        raise AppError(409, "analysis_not_completed", "Results are ready once the scan ends.")
    if not (run.summary or {}).get("graph"):
        return SystemView(parts=[], links=[], first=[], story=None)
    system = system_of(architecture_of(db, run, db.get(Repository, run.repository_id).name))
    story = tour.explain(db, run, system, client) if system.parts else None
    return SystemView(
        parts=[
            SystemPart(
                key=p.key, model=p.model, name=p.name, path=p.path, files=len(p.files),
                packages=p.packages,
                used_in=[NamedFile(file_id=f.id, path=f.path) for f in p.used_in[:8]],
                modules=[
                    SystemModule(
                        name=m.name,
                        files=len(m.files),
                        top=[
                            FileSummary(file_id=f.id, path=f.path, symbols=f.symbols, links=0)
                            for f in m.files[:4]
                        ],
                    )
                    for m in p.modules
                ],
            )
            for p in system.parts
        ],
        links=[
            SystemLink(source=x.source, target=x.target, verb=x.verb, certain=x.certain)
            for x in system.links
        ],
        first=[
            FirstFile(file_id=f.id, path=f.path, uses=uses, used_by=used)
            for f, uses, used in system.first
        ],
        story=story,
    )  # fmt: skip


@router.get("/analyses/{analysis_id}/system")
def get_system(run: OwnedRun, db: Db) -> SystemView:
    """The parts of the whole system. The text about them is given if it was written before."""
    return _system(run, db, None)


@router.post("/analyses/{analysis_id}/system")
def explain_system(run: OwnedRun, db: Db, client: Ai) -> SystemView:
    return _system(run, db, client)
