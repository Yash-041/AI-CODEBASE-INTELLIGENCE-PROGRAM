"""Tells how a feature works as steps. The model writes them; the graph says how they are linked."""

import re
import uuid
from typing import get_args

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.ai import answers
from app.ai.evidence import SURE, WORDS, Collector, Evidence, for_flow, for_question, language
from app.api.schemas import AiSource, FlowSpot, Place, StepLink, WalkStep, Walkthrough
from app.architecture.map import architecture_of
from app.models import AnalysisRun, Edge, File, Node, Repository

TASK = """Question: {question}

Trace how this works in this repository, for an engineer who is new to the codebase: the steps of \
one execution flow in the order they happen at run time, from what starts it to its result.
- places: first list every part of the system that does part of the work, as far as the evidence \
shows it. page: code in the browser. server: routes, checks and logic. database: code saves, reads \
or commits records. ai: an AI model is called. queue: work that runs later, in a thread or a \
worker. mail: a mail is sent. file: a file is read or written. cloud: another outside service.
- steps: 5 to 8, in order. Each step is one operation in one of these places, and each place that \
takes part has a step of its own, also when one function of the server starts them all: for the \
database, cite the lines that save or read; for the AI, the lines that call it. A request from the \
page is one step in the server, which cites the function behind the route. The last step is where \
the result arrives.
- summary: two sentences on the architecture of this flow: which parts talk to each other, and how.
- title: what happens, in 3 to 6 words, starting with a verb, such as "Verify the password hash".
- call: the one function, method or request at the centre of the step, written as in the evidence, \
such as save_row() or POST /login. Nothing else.
- receives: the data that comes in, in 1 to 5 words, such as "email, password".
- returns: what comes out, or what changes, in 1 to 6 words, such as "signed JWT" or "new row".
- text: two or three precise sentences for an engineer. What the code does with the data and in \
which function, then the design decision or failure case that matters here (a status code, a \
transaction, why it runs in the background). Name code in `backticks`. No filler such as "this \
step is important".
- sources: first the lines where the step happens.
- flow_title: a name for the whole flow, in 2 to 6 words.
- If the feature is not in the evidence, set found to false. Do not describe something else instead.
- Suggest up to 3 short questions about other features seen in the evidence.
- caveats: at most 2, on what the evidence leaves open.
- Write everything in {language}, but keep technical terms in English."""

DOUBT = """The developer follows an execution flow through this repository, and step {step} is on \
screen. The evidence starts with the code of that step, then the other steps in their order.

Their question: {question}

- "This", "here" or "ye" means step {step}, unless the question names something else.
- The first statement is the answer itself, starting with yes or no if they ask so. Then give the \
reasons from the code, in at most 5 statements in all.
- If they assume something that the code does not do, say so first and show the lines.
- If they ask about a concept, explain it with basis "general", and show where this code uses it.
- Suggest up to 2 short next questions about this flow, in the words of the developer.
- Write everything in {language}, but keep technical terms in English."""

PLACE = {"type": "string", "enum": list(get_args(Place))}
STEP = answers.obj(
    place=PLACE,
    title=answers.TEXT,
    call=answers.TEXT,
    receives=answers.TEXT,
    returns=answers.TEXT,
    text=answers.TEXT,
    sources=answers.SOURCES,
)
SCHEMA = answers.obj(
    found={"type": "boolean"},
    places=answers.array(PLACE),
    flow_title=answers.TEXT,
    summary=answers.TEXT,
    steps=answers.array(STEP),
    caveats=answers.array(answers.TEXT),
    next_questions=answers.array(answers.TEXT),
)


def tell(db: Session, run: AnalysisRun, question: str, client: httpx.Client) -> Walkthrough:
    evidence = for_flow(db, run, question)
    if not evidence:
        return Walkthrough(
            found=False, title="", summary="", steps=[], dropped=0, caveats=[], next_questions=[],
            model=None, cached=False,
        )  # fmt: skip
    repo = db.get(Repository, run.repository_id)
    messages = answers.build(
        repo, run, evidence, TASK.format(question=question, language=language(question))
    )
    result, cached = answers.ask(db, repo.id, messages, SCHEMA, client)
    raw = result.content
    corpus = answers.shown(evidence).lower()
    layers = architecture_of(db, run, repo.name).groups if (run.summary or {}).get("graph") else {}
    steps: list[WalkStep] = []
    places: list[uuid.UUID] = []
    for given in raw["steps"]:
        claim = answers.check({"basis": "code", **given}, evidence, corpus)
        # The step is shown at the first source that is code, or else the first with a line.
        spots = [s for s in claim.sources if s.file_id and s.start] if claim else []
        if not spots:
            continue
        place = next((s for s in spots if s.end > s.start), spots[0])
        node = _around(db, place)
        box = layers.get(str(place.file_id))
        call = _plain(given["call"])
        steps.append(
            WalkStep(
                title=_plain(given["title"]),
                call=call if answers.knows(call, corpus) else None,
                receives=_plain(given["receives"]),
                returns=_plain(given["returns"]),
                text=told(claim.text),
                place=given["place"],
                name=node.name,
                kind=node.kind,
                layer=box.layer if box else None,
                path=place.path,
                file_id=place.file_id,
                start=place.start,
                end=place.end,
                sources=claim.sources,
                link=None,
            )
        )
        places.append(node.id)
    for step, link in zip(steps, _links(db, places), strict=True):
        step.link = link
    found = raw["found"] and len(steps) > 1
    return Walkthrough(
        found=found,
        title=_plain(raw["flow_title"]),
        summary=_plain(raw["summary"]),
        steps=steps if found else [],
        dropped=len(raw["steps"]) - len(steps),
        caveats=[told(c) for c in answers.clean_lines(raw["caveats"])],
        next_questions=answers.clean_lines(raw["next_questions"]),
        model=result.model,
        cached=cached,
    )


def for_doubt(
    db: Session,
    run: AnalysisRun,
    steps: list[FlowSpot],
    at: int,
    question: str,
    workspace_id: uuid.UUID,
) -> list[Evidence]:
    """The code of the steps, most of the one on show, and then what fits the question."""
    paths = {
        file_id: path
        for file_id, path in db.execute(
            select(File.id, File.path)
            .join(Node, Node.id == File.id)
            .where(Node.analysis_run_id == run.id, File.id.in_({s.file_id for s in steps}))
        )
    }
    c = Collector(db)
    for i in [at, *(n for n in range(len(steps)) if n != at)]:
        step = steps[i]
        if step.file_id not in paths:
            continue
        start, end = step.start, max(step.start, step.end)
        spot = AiSource(title="", path=None, file_id=step.file_id, start=start, end=end)
        node = _around(db, spot)
        title = f"Step {i + 1} of the flow, in {node.name}"
        # The function on show is read whole, unless it is very long.
        if i == at and node.kind != "file" and node.end_line - node.start_line < 80:
            start, end = node.start_line, node.end_line
        c.code(title, paths[step.file_id], step.file_id, start, end, 3500 if i == at else 900)
    if c.items:
        c.take(for_question(db, run, question, workspace_id))
    return c.items


def told(text: str) -> str:
    """Without the numbers of evidence and lines, which mean nothing outside the prompt."""
    numbered = r"\s*\([^()]*\b(?:evidence|facts?|lines?)\b[\s\[]*\d[^()]*\)"
    return re.sub(numbered, "", answers.clean(text))


def _plain(text: str) -> str:
    return told(text).replace("`", "")


def _around(db: Session, place: AiSource) -> Node:
    """The smallest definition around the lines, or the file."""
    return db.scalar(
        select(Node)
        .where(
            Node.file_id == place.file_id,
            Node.kind != "route",
            Node.start_line <= place.start,
            Node.end_line >= place.end,
        )
        .order_by((Node.end_line - Node.start_line), Node.start_line.desc())
        .limit(1)
    ) or db.get(Node, place.file_id)


def _links(db: Session, places: list[uuid.UUID]) -> list[StepLink | None]:
    """For each step, how the graph links it to an earlier one; the nearest counts."""
    direct = {
        (a, b): (WORDS[kind], confidence)
        for a, b, kind, confidence in db.execute(
            select(Edge.source_id, Edge.target_id, Edge.type, Edge.confidence)
            .where(Edge.source_id.in_(places), Edge.target_id.in_(places), Edge.type.in_(WORDS))
            .order_by(Edge.confidence, Edge.type.desc())
        )
    }
    # A page and the function behind the route it calls are linked through the route.
    ask, handle = aliased(Edge), aliased(Edge)
    for a, b, confidence in db.execute(
        select(ask.source_id, handle.target_id, ask.confidence)
        .join(handle, handle.source_id == ask.target_id)
        .where(
            ask.type == "REQUESTS",
            handle.type == "ROUTES_TO",
            ask.source_id.in_(places),
            handle.target_id.in_(places),
        )
    ):
        direct.setdefault((a, b), (WORDS["REQUESTS"], confidence))
    result: list[StepLink | None] = [None]
    for i in range(1, len(places)):
        link = None
        for j in range(i - 1, -1, -1):
            if places[i] == places[j]:
                link = StepLink(step=j, verb="goes on in", back=False, certain=True)
            elif found := direct.get((places[j], places[i])):
                link = StepLink(step=j, verb=found[0], back=False, certain=found[1] >= SURE)
            if link:
                break
        if not link and (found := direct.get((places[i], places[i - 1]))):
            link = StepLink(step=i - 1, verb=found[0], back=True, certain=found[1] >= SURE)
        result.append(link)
    return result[: len(places)]
