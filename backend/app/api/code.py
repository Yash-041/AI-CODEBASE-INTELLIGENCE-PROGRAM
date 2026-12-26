import uuid

from fastapi import APIRouter
from sqlalchemy import select
from sqlalchemy.orm import aliased

from app.api.deps import Db, WorkspaceId
from app.api.graph import node_out
from app.api.schemas import (
    CallOut,
    ExportOut,
    FileDetail,
    FileOut,
    ImportOut,
    RouteOut,
    SymbolDetail,
    SymbolOut,
)
from app.errors import not_found
from app.models import (
    AnalysisRun,
    CallSite,
    Export,
    File,
    FileContent,
    Import,
    Node,
    Repository,
    Route,
    Symbol,
)

router = APIRouter(tags=["code"])


def _visible(query, workspace_id: uuid.UUID):
    """Limit a query on files to completed scans in the caller's workspace."""
    return (
        query.join(AnalysisRun, AnalysisRun.id == File.analysis_run_id)
        .join(Repository, Repository.id == AnalysisRun.repository_id)
        .where(Repository.workspace_id == workspace_id, AnalysisRun.status == "completed")
    )


@router.get("/files/{file_id}")
def get_file(file_id: uuid.UUID, db: Db, workspace_id: WorkspaceId) -> FileDetail:
    query = _visible(select(File, AnalysisRun, Repository), workspace_id)
    row = db.execute(query.where(File.id == file_id, File.is_dir.is_(False))).first()
    if row is None:
        raise not_found("File")
    file, run, repo = row

    def facts(model, *order):
        return db.scalars(select(model).where(model.file_id == file_id).order_by(*order))

    return FileDetail(
        **FileOut.model_validate(file).model_dump(),
        repository_id=repo.id,
        repository=f"{repo.owner}/{repo.name}",
        commit_sha=run.commit_sha,
        content=db.scalar(select(FileContent.content).where(FileContent.file_id == file_id)),
        symbols=[
            SymbolOut.model_validate(s)
            for s in facts(Symbol, Symbol.start_line, Symbol.end_line.desc(), Symbol.id)
        ],
        imports=[ImportOut.model_validate(i) for i in facts(Import, Import.line, Import.id)],
        exports=[ExportOut.model_validate(e) for e in facts(Export, Export.line, Export.id)],
        routes=[RouteOut.model_validate(r) for r in facts(Route, Route.line, Route.id)],
    )


@router.get("/symbols/{symbol_id}")
def get_symbol(symbol_id: uuid.UUID, db: Db, workspace_id: WorkspaceId) -> SymbolDetail:
    query = select(Symbol, File.path, AnalysisRun.commit_sha).join(File, File.id == Symbol.file_id)
    row = db.execute(_visible(query, workspace_id).where(Symbol.id == symbol_id)).first()
    if row is None:
        raise not_found("Symbol")
    symbol, path, commit_sha = row
    target_file = aliased(File)
    calls = db.execute(
        select(CallSite, Node, target_file.path)
        .outerjoin(Node, Node.id == CallSite.target_id)
        .outerjoin(target_file, target_file.id == Node.file_id)
        .where(CallSite.caller_id == symbol_id)
        .order_by(CallSite.line, CallSite.callee)
    )
    return SymbolDetail(
        **SymbolOut.model_validate(symbol).model_dump(),
        path=path,
        commit_sha=commit_sha,
        calls=[
            CallOut.model_validate(call).model_copy(
                update={"target": node_out(target, target_path) if target else None}
            )
            for call, target, target_path in calls
        ],
    )
