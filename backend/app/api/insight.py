"""What a change can reach, which packages a scan uses, and what a running scan has seen so far."""

import uuid
from collections import defaultdict
from collections.abc import Iterator
from typing import Annotated, NamedTuple

from fastapi import APIRouter, Query
from sqlalchemy import and_, func, or_, select, text

from app.api.deps import Db, OwnedRun, WorkspaceId
from app.api.graph import node_out, visible_node
from app.api.schemas import (
    ActivityFile,
    ActivityLanguage,
    ActivityOut,
    ImpactNode,
    ImpactOut,
    PackageOut,
    UnlinkedCall,
)
from app.architecture.classify import FRAMEWORKS, is_test
from app.models import CallSite, Edge, File, Node, Route, Symbol

router = APIRouter(tags=["insight"])

# Below this, or after following a whole-file import, a link says "possible", not "affected".
CERTAIN = 0.75
MAX_UNLINKED = 20
# These lead from a container to its content; every other link points at what the source needs.
CONTAINERS = ("DEFINES", "CONTAINS")


class Step(NamedTuple):
    source: uuid.UUID
    target: uuid.UUID
    type: str
    confidence: float
    line: int


def _dependents(db: Db, frontier: set[uuid.UUID]) -> Iterator[Step]:
    edges = select(Edge).where(Edge.target_id.in_(frontier), Edge.type.not_in(CONTAINERS))
    for e in db.scalars(edges.order_by(Edge.id)):
        yield Step(e.source_id, e.target_id, e.type, e.confidence, e.evidence[0]["line"])
    # The graph leaves out a file that passes on its own function outside of any other, such as
    # User = Annotated[..., Depends(get_user)]. Other files may import the result.
    passed = (
        select(CallSite.file_id, CallSite.target_id, CallSite.line)
        .join(Symbol, and_(Symbol.id == CallSite.target_id, Symbol.file_id == CallSite.file_id))
        .where(Symbol.id.in_(frontier), CallSite.caller_id.is_(None), CallSite.kind == "ref")
    )
    for file_id, target_id, line in db.execute(passed.order_by(CallSite.line)):
        yield Step(file_id, target_id, "USES", 0.95, line)


def _changed(db: Db, node_id: uuid.UUID, kind: str) -> set[uuid.UUID]:
    """The node with everything inside it: changing a class changes its methods."""
    if kind == "file":
        return {node_id, *db.scalars(select(Symbol.id).where(Symbol.file_id == node_id))}
    inside, frontier = {node_id}, {node_id}
    while frontier:
        frontier = set(db.scalars(select(Symbol.id).where(Symbol.parent_id.in_(frontier))))
        frontier -= inside
        inside |= frontier
    return inside


@router.get("/nodes/{node_id}/impact")
def get_impact(
    node_id: uuid.UUID,
    db: Db,
    workspace_id: WorkspaceId,
    depth: Annotated[int, Query(ge=1, le=8)] = 5,
    limit: Annotated[int, Query(ge=1, le=1000)] = 300,
) -> ImpactOut:
    """Everything that depends on a node, directly or through others, nearest first."""
    start, run_id = visible_node(node_id, db, workspace_id)
    changed = _changed(db, node_id, start.kind)
    # For each node: distance, weakest link on the way, whether it is certain, and that way.
    reached = {n: (0, 1.0, True) for n in changed}
    steps: dict[uuid.UUID, Step] = {}
    frontier, truncated = set(changed), False
    for level in range(1, depth + 1):
        best: dict[uuid.UUID, tuple] = {}
        for step in _dependents(db, frontier):
            if step.source in reached:
                continue
            _, weakest, certain = reached[step.target]
            weakest = min(weakest, step.confidence)
            # Importing a file does not show which part of it is used.
            certain = certain and weakest >= CERTAIN and (level == 1 or step.type != "IMPORTS")
            if (certain, weakest) > best.get(step.source, (False, -1.0))[:2]:
                best[step.source] = (certain, weakest, step)
        room = limit - (len(reached) - len(changed))
        ranked = sorted(best, key=lambda n: (not best[n][0], -best[n][1], n))
        truncated = len(ranked) > room
        frontier = set(ranked[:room])
        for found in frontier:
            certain, weakest, steps[found] = best[found]
            reached[found] = (level, weakest, certain)
        if truncated or not frontier:
            break

    rows = db.execute(
        select(Node, File.path).outerjoin(File, File.id == Node.file_id).where(Node.id.in_(steps))
    ).all()
    nodes = []
    for node, path in rows:
        distance, weakest, certain = reached[node.id]
        step = steps[node.id]
        nodes.append(
            ImpactNode(
                **node_out(node, path).model_dump(),
                distance=distance,
                certain=certain,
                confidence=weakest,
                # Anything inside the changed node is shown as the node itself.
                through=node_id if step.target in changed else step.target,
                type=step.type,
                line=step.line,
                test=is_test(path or ""),
            )
        )
    nodes.sort(key=lambda n: (n.distance, not n.certain, n.path or "", n.start_line or 0, n.name))
    total, unlinked = _unlinked(db, run_id, start.name, start.kind)
    return ImpactOut(
        node=start, nodes=nodes, truncated=truncated, unlinked_total=total, unlinked=unlinked
    )


def _unlinked(db: Db, run_id: uuid.UUID, name: str, kind: str) -> tuple[int, list[UnlinkedCall]]:
    """Calls with the same name that the scan could not link, so they may or may not be meant."""
    if kind not in ("function", "method", "class"):
        return 0, []
    last = name.rsplit(".", 1)[-1]
    query = (
        select(CallSite.file_id, File.path, CallSite.line, CallSite.callee)
        .join(File, File.id == CallSite.file_id)
        .where(
            File.analysis_run_id == run_id,
            CallSite.resolution == "unresolved",
            or_(CallSite.callee == last, CallSite.callee.endswith(f".{last}", autoescape=True)),
        )
    )
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(File.path, CallSite.line).limit(MAX_UNLINKED))
    return total, [UnlinkedCall(**row._mapping) for row in rows]


@router.get("/analyses/{analysis_id}/packages")
def list_packages(
    run: OwnedRun, db: Db, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[PackageOut]:
    """Outside packages by how many files import them. Standard library modules are left out."""
    rows = db.execute(
        select(Node.name, func.count(Edge.source_id))
        .join(Edge, Edge.target_id == Node.id)
        .where(
            Node.analysis_run_id == run.id,
            Node.kind == "external",
            Node.details["group"].astext == "package",
            Edge.type == "IMPORTS",
        )
        .group_by(Node.name)
        .order_by(func.count(Edge.source_id).desc(), Node.name)
    )
    found = [PackageOut(name=n, files=c, framework=FRAMEWORKS.get(n)) for n, c in rows]
    # A framework is worth knowing even when few files import it.
    return sorted(found, key=lambda p: (p.framework is None, -p.files))[:limit]


@router.get("/analyses/{analysis_id}/activity")
def get_activity(run: OwnedRun, db: Db) -> ActivityOut:
    """What a running scan has saved so far. It is only for showing progress."""
    here = File.analysis_run_id == run.id
    languages: dict[str, int] = defaultdict(int)
    for name, files in db.execute(
        select(File.language, func.count())
        .where(here, File.status == "included", File.language.is_not(None))
        .group_by(File.language)
    ):
        languages[name] = files
    symbols = (
        select(func.count()).where(Symbol.file_id == File.id).correlate(File).scalar_subquery()
    )
    recent = db.execute(
        select(File.path, File.language, File.line_count.label("lines"), symbols.label("symbols"))
        .where(here, File.status == "included")
        .order_by(text("files.ctid DESC"))  # the order in which they were written
        .limit(12)
    )
    count = lambda model: db.scalar(  # noqa: E731
        select(func.count()).select_from(model).where(model.analysis_run_id == run.id)
    )
    return ActivityOut(
        languages=[
            ActivityLanguage(name=n, files=c)
            for n, c in sorted(languages.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        symbols=count(Symbol),
        routes=count(Route),
        links=count(Edge),
        recent=[ActivityFile(**row._mapping) for row in recent],
    )
