from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import case, func, select

from app.api.deps import Db, OwnedRun
from app.api.schemas import (
    AnalysisOut,
    RouteHit,
    RoutePage,
    SymbolHit,
    SymbolPage,
    TreeNode,
    TreeOut,
)
from app.errors import AppError, not_found
from app.models import File, Route, Symbol
from app.services.runs import expire_stale, request_cancel

router = APIRouter(prefix="/analyses", tags=["analyses"])


Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


def _require_completed(run: OwnedRun) -> None:
    if run.status != "completed":
        raise AppError(409, "analysis_not_completed", "Results are ready once the scan ends.")


@router.get("/{analysis_id}")
def get_analysis(run: OwnedRun, db: Db) -> AnalysisOut:
    expire_stale(db, [run.repository_id])
    db.refresh(run)
    return run


@router.post("/{analysis_id}/cancel", status_code=202)
def cancel_analysis(run: OwnedRun, db: Db) -> AnalysisOut:
    request_cancel(db, run.id)
    db.refresh(run)
    return run


@router.get("/{analysis_id}/tree")
def get_tree(run: OwnedRun, db: Db, path: str = "") -> TreeOut:
    """Direct children of one folder, so large repositories load a level at a time."""
    _require_completed(run)
    path = path.strip("/")
    prefix = f"{path}/" if path else ""
    query = select(File).where(File.analysis_run_id == run.id)
    if prefix:
        query = query.where(File.path.startswith(prefix, autoescape=True))

    nodes: dict[str, TreeNode] = {}
    for file in db.scalars(query):
        name, _, rest = file.path[len(prefix) :].partition("/")
        included = file.file_count if file.status == "included" else 0
        if rest:
            node = nodes.get(name)
            if node is None:
                node = nodes[name] = TreeNode(
                    name=name, path=prefix + name, type="directory", size=0, file_count=0
                )
            node.size += file.size
            node.file_count += file.file_count
            node.included_count += included
        else:
            nodes[name] = TreeNode(
                file_id=file.id,
                parse_status=file.parse_status,
                name=name,
                path=file.path,
                type="directory" if file.is_dir else "file",
                status=file.status,
                skip_reason=file.skip_reason,
                language=file.language,
                size=file.size,
                line_count=file.line_count,
                file_count=file.file_count,
                included_count=included,
            )
    if prefix and not nodes:
        raise not_found("Folder")
    children = sorted(nodes.values(), key=lambda n: (n.type != "directory", n.name.lower(), n.name))
    return TreeOut(path=path, commit_sha=run.commit_sha, children=children)


@router.get("/{analysis_id}/symbols")
def search_symbols(
    run: OwnedRun,
    db: Db,
    q: str = "",
    kind: str | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> SymbolPage:
    """Case-insensitive search on the qualified name; exact names first, then prefixes."""
    _require_completed(run)
    query = (
        select(Symbol, File.path)
        .join(File, File.id == Symbol.file_id)
        .where(Symbol.analysis_run_id == run.id)
    )
    if kind:
        query = query.where(Symbol.kind == kind)
    order = [Symbol.name, File.path, Symbol.start_line, Symbol.id]
    if term := q.strip().lower():
        query = query.where(func.lower(Symbol.qualified_name).contains(term, autoescape=True))
        name = func.lower(Symbol.name)
        order.insert(
            0, case((name == term, 0), (name.startswith(term, autoescape=True), 1), else_=2)
        )
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(*order).limit(limit).offset(offset))
    items = [SymbolHit(**vars(symbol), path=path) for symbol, path in rows]
    return SymbolPage(total=total, items=items)


@router.get("/{analysis_id}/routes")
def list_routes(run: OwnedRun, db: Db, limit: Limit = 200, offset: Offset = 0) -> RoutePage:
    _require_completed(run)
    query = (
        select(Route, File.path)
        .join(File, File.id == Route.file_id)
        .where(Route.analysis_run_id == run.id)
    )
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(
        query.order_by(File.path, Route.line, Route.method, Route.id).limit(limit).offset(offset)
    )
    items = [RouteHit(**vars(route), file_path=path) for route, path in rows]
    return RoutePage(total=total, items=items)
