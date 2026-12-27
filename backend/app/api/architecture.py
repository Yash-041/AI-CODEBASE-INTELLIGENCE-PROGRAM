import uuid
from collections import Counter
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import Integer, case, cast, func, literal, null, select, union_all
from sqlalchemy.orm import aliased

from app.api.deps import Db, OwnedRun
from app.api.schemas import (
    ArchitectureDetails,
    ArchitectureEdge,
    ArchitectureNode,
    ArchitectureOut,
    EvidenceItem,
    EvidencePage,
    FileSummary,
    SearchHit,
    SignalOut,
)
from app.architecture.map import ArchitectureMap, Group, architecture_of
from app.errors import AppError, not_found
from app.models import AnalysisRun, Edge, File, Node, Repository, Route, Symbol

router = APIRouter(prefix="/analyses/{analysis_id}/architecture", tags=["architecture"])

MAX_OPEN = 200
KEY_FILES = 10
NO_LINE = cast(null(), Integer)
GroupId = Annotated[str, Query(max_length=2000)]
Focus = Annotated[uuid.UUID | None, Query(description="A file that must be on screen.")]


def _map(run: AnalysisRun, db: Db) -> ArchitectureMap:
    if run.status != "completed":
        raise AppError(409, "analysis_not_completed", "Results are ready once the scan ends.")
    if not (run.summary or {}).get("graph"):
        raise AppError(
            409, "rescan_needed", "This scan was made before the map existed. Scan again to see it."
        )
    return architecture_of(db, run, db.get(Repository, run.repository_id).name)


def _focus(found: ArchitectureMap, focus: uuid.UUID | None) -> Group | None:
    return found.groups.get(str(focus)) if focus else None


def _group(found: ArchitectureMap, group_id: str, focus: uuid.UUID | None) -> Group:
    group = found.find(group_id, _focus(found, focus))
    if group is None:
        raise not_found("Part of the map")
    return group


@router.get("")
def get_architecture(
    run: OwnedRun,
    db: Db,
    open_groups: Annotated[
        list[str] | None,
        Query(
            alias="open", max_length=MAX_OPEN, description="Groups to open; a default if left out."
        ),
    ] = None,
    focus: Focus = None,
) -> ArchitectureOut:
    """The boxes on screen and the links between them, summed up per box."""
    found = _map(run, db)
    target = _focus(found, focus)
    shown = found.visible(found.first_view() if open_groups is None else open_groups, target)
    nodes = []
    for v in shown:
        g = v.group
        file = g.files[0] if g.kind == "file" else None
        nodes.append(
            ArchitectureNode(
                id=g.id,
                parent=g.parent.id if g.parent and g.parent.kind != "root" else None,
                kind=g.kind,
                label=g.label,
                path=g.path,
                layer=g.layer,
                files=len(g.files),
                lines=sum(f.lines for f in g.files),
                symbols=sum(f.symbols for f in g.files),
                routes=sum(f.route[2] for f in g.files if f.route),
                confidence=file.confidence if file else None,
                can_open=bool(g.children),
                open=v.open,
            )
        )
    links = found.visible_links(shown)
    return ArchitectureOut(
        nodes=nodes,
        edges=[
            ArchitectureEdge(source=s, target=t, types=link["types"], confidence=link["confidence"])
            for (s, t), link in sorted(links.items())
        ],
        layers=Counter(f.layer for f in found.files.values()),
        files_on_map=len(found.files),
        files_scanned=run.summary["files_included"],
        focus=target.id if target else None,
    )


@router.get("/details")
def get_details(run: OwnedRun, db: Db, id: GroupId, focus: Focus = None) -> ArchitectureDetails:
    """Why a box is where it is, and what matters in it."""
    found = _map(run, db)
    group = _group(found, id, focus)
    reasons: dict[tuple[str, str], list] = {}
    for file in group.files:
        if file.signal:
            reasons.setdefault((file.layer, file.signal.rule), []).append(file)
    signals = [
        SignalOut(
            layer=layer, rule=rule, files=len(files), file_id=files[0].id, path=files[0].path,
            line=files[0].signal.line, detail=files[0].signal.detail,
        )
        for (layer, rule), files in sorted(reasons.items(), key=lambda r: (-len(r[1]), r[0]))
    ]  # fmt: skip
    signals += [
        SignalOut(
            layer=None, rule=u.rule, files=1, file_id=u.file, path=u.path, line=u.line,
            detail=u.detail,
        )
        for u in found.uses
        if u.service == group.id
    ][:20]  # fmt: skip
    weights = {f.id: found.groups[str(f.id)].weight for f in group.files}
    key = sorted(group.files, key=lambda f: (-weights[f.id], f.path))[:KEY_FILES]
    # A file that only others use, such as a set of icons, is not where to start reading.
    active = {link.source for link in found.links}
    key.sort(key=lambda f: f.id not in active)
    return ArchitectureDetails(
        id=group.id,
        languages=Counter(f.language or "Other" for f in group.files),
        unclassified=sum(f.signal is None for f in group.files),
        signals=signals,
        key_files=[
            FileSummary(file_id=f.id, path=f.path, symbols=f.symbols, links=weights[f.id])
            for f in key
        ],
        manifests=[
            FileSummary(file_id=i, path=p, symbols=0, links=0)
            for i, p in (group.app.manifests.items() if group.app else ())
        ],
    )


@router.get("/evidence")
def get_evidence(
    run: OwnedRun,
    db: Db,
    source: GroupId,
    target: GroupId,
    focus: Focus = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> EvidencePage:
    """The lines of code behind one link on the map."""
    found = _map(run, db)
    start, end = _group(found, source, focus), _group(found, target, focus)
    if end.id.startswith("service:"):
        inside = {f.id for f in start.files}
        items = [
            EvidenceItem(
                type="CONNECTS", rule=u.rule, confidence=0.9, file_id=u.file, path=u.path,
                line=u.line, source=u.path, target=u.detail, target_file_id=None, target_line=None,
            )
            for u in found.uses
            if u.service == end.id
            and (u.file in inside or start.id in _owners(found, u.owner))
        ]  # fmt: skip
        return EvidencePage(total=len(items), items=items[:limit])

    near, far, near_file = aliased(Node), aliased(Node), aliased(File)
    query = (
        select(Edge, near, near_file.path, far)
        .join(near, near.id == Edge.source_id)
        .join(far, far.id == Edge.target_id)
        .join(near_file, near_file.id == near.file_id)
        .where(
            Edge.analysis_run_id == run.id,
            Edge.type.not_in(("DEFINES", "CONTAINS")),
            near.file_id.in_([f.id for f in start.files]),
            far.file_id.in_([f.id for f in end.files]),
            near.file_id != far.file_id,
        )
    )
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(
        query.order_by(
            case((Edge.type == "REQUESTS", 0), (Edge.type == "IMPORTS", 2), else_=1),
            Edge.confidence.desc(),
            Edge.occurrences.desc(),
            near_file.path,
            Edge.id,
        ).limit(limit)
    )
    return EvidencePage(
        total=total,
        items=[
            EvidenceItem(
                type=e.type, rule=e.evidence[0]["rule"], confidence=e.confidence, file_id=s.file_id,
                path=path, line=e.evidence[0]["line"], source=s.name, target=t.name,
                target_file_id=t.file_id, target_line=t.start_line,
            )
            for e, s, path, t in rows
        ],
    )  # fmt: skip


def _owners(found: ArchitectureMap, group_id: str) -> set[str]:
    group = found.groups.get(group_id)
    return {group.id, *(g.id for g in group.ancestors())} if group else set()


@router.get("/search")
def search(
    run: OwnedRun, db: Db, q: Annotated[str, Query(min_length=1, max_length=200)]
) -> list[SearchHit]:
    """Files, definitions and routes by name; exact names first."""
    found = _map(run, db)
    term = q.strip().lower()
    if not term:
        return []

    def named(node_id, name, kind, file_id, line, model):
        text = func.lower(name)
        rank = case((text == term, 0), (text.startswith(term, autoescape=True), 1), else_=2)
        return select(
            node_id.label("id"), name.label("name"), kind.label("kind"), file_id.label("file_id"),
            line.label("line"), rank.label("rank"),
        ).where(text.contains(term, autoescape=True), model.analysis_run_id == run.id)  # fmt: skip

    file_name = func.regexp_replace(File.path, "^.*/", "")
    files = named(File.id, file_name, literal("file"), File.id, NO_LINE, File)
    paths = select(File.id, File.path, literal("file"), File.id, NO_LINE, literal(3)).where(
        File.analysis_run_id == run.id,
        func.lower(File.path).contains(term, autoescape=True),
        ~func.lower(file_name).contains(term, autoescape=True),
    )
    symbols = named(Symbol.id, Symbol.name, Symbol.kind, Symbol.file_id, Symbol.start_line, Symbol)
    routes = (
        select(Node.id, Node.name, literal("route"), Node.file_id, Node.start_line, literal(2))
        .join(Route, Route.id == Node.id)
        .where(
            Node.analysis_run_id == run.id, func.lower(Node.name).contains(term, autoescape=True)
        )
    )
    hits = union_all(files, paths, symbols, routes).subquery()
    rows = db.execute(
        select(hits, File.path)
        .join(File, File.id == hits.c.file_id)
        .order_by(hits.c.rank, func.length(hits.c.name), hits.c.name, File.path, hits.c.line)
        .limit(60)
    )
    on_map = [r for r in rows if r.file_id in found.files][:20]
    return [
        SearchHit(
            id=r.id, name=r.name, kind=r.kind, file_id=r.file_id, line=r.line, path=r.path,
            layer=found.files[r.file_id].layer,
        )
        for r in on_map
    ]  # fmt: skip
