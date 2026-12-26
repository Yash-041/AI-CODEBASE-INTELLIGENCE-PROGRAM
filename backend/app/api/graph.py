import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.api.deps import Db, WorkspaceId
from app.api.schemas import (
    EdgeOut,
    Neighborhood,
    NodeOut,
    RelationshipGroup,
    RelationshipOut,
    Relationships,
)
from app.errors import not_found
from app.models import AnalysisRun, Edge, File, Node, Repository

router = APIRouter(tags=["graph"])

Direction = Literal["incoming", "outgoing", "both"]
EdgeType = Literal[
    "DEFINES",
    "CONTAINS",
    "IMPORTS",
    "CALLS",
    "RENDERS",
    "USES",
    "INHERITS",
    "ROUTES_TO",
    "REQUESTS",
]
Types = Annotated[list[EdgeType] | None, Query(alias="type")]


def node_out(node: Node, path: str | None) -> NodeOut:
    return NodeOut(**vars(node), path=path)


def visible_node(node_id: uuid.UUID, db: Db, workspace_id: uuid.UUID) -> tuple[NodeOut, uuid.UUID]:
    """The node and the scan it belongs to."""
    row = db.execute(
        select(Node, File.path)
        .outerjoin(File, File.id == Node.file_id)
        .join(AnalysisRun, AnalysisRun.id == Node.analysis_run_id)
        .join(Repository, Repository.id == AnalysisRun.repository_id)
        .where(
            Node.id == node_id,
            Repository.workspace_id == workspace_id,
            AnalysisRun.status == "completed",
        )
    ).first()
    if row is None:
        raise not_found("Node")
    return node_out(*row), row[0].analysis_run_id


def _groups(
    db: Db, node_id: uuid.UUID, incoming: bool, types: list[str] | None, limit: int, offset: int
) -> list[RelationshipGroup]:
    """Links on one side of a node, grouped by type. Limit and offset apply to each type."""
    near, far = (Edge.target_id, Edge.source_id) if incoming else (Edge.source_id, Edge.target_id)
    group = {"partition_by": Edge.type}
    order = (Edge.confidence.desc(), Node.name, File.path, Edge.id)
    ranked = (
        select(
            Edge.id,
            Node.id.label("node_id"),
            func.row_number().over(**group, order_by=order).label("position"),
            func.count().over(**group).label("total"),
        )
        .join(Node, Node.id == far)
        .outerjoin(File, File.id == Node.file_id)
        .where(near == node_id)
    )
    if types:
        ranked = ranked.where(Edge.type.in_(types))
    ranked = ranked.subquery()
    rows = db.execute(
        select(Edge, Node, File.path, ranked.c.total)
        .join(ranked, ranked.c.id == Edge.id)
        .join(Node, Node.id == ranked.c.node_id)
        .outerjoin(File, File.id == Node.file_id)
        .where(ranked.c.position > offset, ranked.c.position <= offset + limit)
        .order_by(Edge.type, ranked.c.position)
    )
    groups: dict[str, RelationshipGroup] = {}
    for edge, node, path, total in rows:
        group = groups.setdefault(
            edge.type, RelationshipGroup(type=edge.type, total=total, items=[])
        )
        group.items.append(RelationshipOut(**vars(edge), node=node_out(node, path)))
    return list(groups.values())


@router.get("/nodes/{node_id}/relationships")
@router.get("/symbols/{node_id}/relationships")  # symbols share their id with their node
def get_relationships(
    node_id: uuid.UUID,
    db: Db,
    workspace_id: WorkspaceId,
    direction: Direction = "both",
    types: Types = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Relationships:
    node, _ = visible_node(node_id, db, workspace_id)
    return Relationships(
        node=node,
        incoming=_groups(db, node_id, True, types, limit, offset)
        if direction != "outgoing"
        else [],
        outgoing=_groups(db, node_id, False, types, limit, offset)
        if direction != "incoming"
        else [],
    )


@router.get("/nodes/{node_id}/neighborhood")
def get_neighborhood(
    node_id: uuid.UUID,
    db: Db,
    workspace_id: WorkspaceId,
    direction: Direction = "both",
    types: Types = None,
    depth: Annotated[int, Query(ge=1, le=5)] = 1,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> Neighborhood:
    """Nodes within `depth` links, nearest first, and every matching link between them."""
    start, _ = visible_node(node_id, db, workspace_id)
    distance = {node_id: 0}
    frontier, truncated = {node_id}, False
    for level in range(1, depth + 1):
        found: dict[uuid.UUID, float] = {}
        for near, far in ((Edge.source_id, Edge.target_id), (Edge.target_id, Edge.source_id)):
            if direction == ("incoming" if near is Edge.source_id else "outgoing"):
                continue
            query = (
                select(far, func.max(Edge.confidence))
                .where(near.in_(frontier), far.not_in(distance))
                .group_by(far)
                .order_by(func.max(Edge.confidence).desc(), far)
                .limit(limit + 1)
            )
            if types:
                query = query.where(Edge.type.in_(types))
            for other, confidence in db.execute(query):
                found[other] = max(confidence, found.get(other, 0))
        room = limit - len(distance)
        truncated = len(found) > room
        nearest = sorted(found, key=lambda n: (-found[n], n))[: max(room, 0)]
        distance.update(dict.fromkeys(nearest, level))
        frontier = set(nearest)
        if truncated or not frontier:
            break
    nodes = db.execute(
        select(Node, File.path)
        .outerjoin(File, File.id == Node.file_id)
        .where(Node.id.in_(distance))
        .order_by(Node.name, Node.id)
    ).all()
    edges = select(Edge).where(Edge.source_id.in_(distance), Edge.target_id.in_(distance))
    if types:
        edges = edges.where(Edge.type.in_(types))
    return Neighborhood(
        node=start,
        nodes=[node_out(n, p) for n, p in sorted(nodes, key=lambda row: distance[row[0].id])],
        distances=distance,
        edges=[EdgeOut.model_validate(e) for e in db.scalars(edges.order_by(Edge.type, Edge.id))],
        truncated=truncated,
    )
