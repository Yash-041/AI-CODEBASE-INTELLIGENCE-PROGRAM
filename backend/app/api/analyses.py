from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import Db, OwnedRun
from app.api.schemas import AnalysisOut, TreeNode, TreeOut
from app.errors import AppError, not_found
from app.models import File
from app.services.runs import expire_stale, request_cancel

router = APIRouter(prefix="/analyses", tags=["analyses"])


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
    if run.status != "completed":
        raise AppError(409, "analysis_not_completed", "The file tree is ready once the scan ends.")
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
