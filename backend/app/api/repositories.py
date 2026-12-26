import logging
import uuid

from fastapi import APIRouter
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.exc import IntegrityError

from app.api.deps import Db, GitHub, OwnedRepository, WorkspaceId
from app.api.schemas import (
    AnalysisIn,
    AnalysisOut,
    BranchesOut,
    RegisteredRepository,
    RepositoryIn,
    RepositoryOut,
)
from app.config import get_settings
from app.errors import AppError
from app.models import ACTIVE_STATUSES, AnalysisRun, Repository
from app.services.github import GitHubClient
from app.services.github_url import parse_github_url
from app.services.runs import expire_stale
from app.services.scanner import SCANNER_VERSION
from app.worker import enqueue_scan

router = APIRouter(prefix="/repositories", tags=["repositories"])
log = logging.getLogger("codeintel.api")


def _latest_runs(db: Db, repository_ids: list[uuid.UUID]) -> dict[uuid.UUID, AnalysisRun]:
    runs = db.scalars(
        select(AnalysisRun)
        .where(AnalysisRun.repository_id.in_(repository_ids))
        .ext(distinct_on(AnalysisRun.repository_id))
        .order_by(AnalysisRun.repository_id, AnalysisRun.created_at.desc())
    )
    return {run.repository_id: run for run in runs}


def _with_latest(db: Db, repos: list[Repository]) -> list[RepositoryOut]:
    ids = [repo.id for repo in repos]
    expire_stale(db, ids)
    latest = _latest_runs(db, ids)
    result = []
    for repo in repos:
        out = RepositoryOut.model_validate(repo)
        if run := latest.get(repo.id):
            out.latest_analysis = AnalysisOut.model_validate(run)
        result.append(out)
    return result


def _ref_from_tree_path(github: GitHubClient, owner: str, name: str, tree_path: str) -> str:
    """Split "feature/login/src" into branch and folder by checking real branch names."""
    parts = tree_path.split("/")
    if len(parts) == 1:
        return tree_path
    branches = set(github.list_branches(owner, name)[0])
    for end in range(len(parts), 0, -1):
        if (candidate := "/".join(parts[:end])) in branches:
            return candidate
    return parts[0]


@router.post("", status_code=201)
def register_repository(
    body: RepositoryIn, db: Db, workspace_id: WorkspaceId, github: GitHub
) -> RegisteredRepository:
    parsed = parse_github_url(body.url)
    info = github.get_repo(parsed.owner, parsed.name)
    requested_ref = (
        _ref_from_tree_path(github, info.owner, info.name, parsed.tree_path)
        if parsed.tree_path
        else None
    )
    details = {
        "owner": info.owner,
        "name": info.name,
        "visibility": "public",
        "default_branch": info.default_branch,
        "description": info.description,
    }
    # Connecting the same repository again refreshes its details.
    repository_id = db.scalar(
        insert(Repository)
        .values(
            id=uuid.uuid4(),
            workspace_id=workspace_id,
            provider="github",
            provider_repo_id=info.id,
            **details,
        )
        .on_conflict_do_update(
            index_elements=["workspace_id", "provider", "provider_repo_id"], set_=details
        )
        .returning(Repository.id)
    )
    db.commit()
    out = _with_latest(db, [db.get_one(Repository, repository_id)])[0]
    return RegisteredRepository(**out.model_dump(), requested_ref=requested_ref)


@router.get("")
def list_repositories(db: Db, workspace_id: WorkspaceId) -> list[RepositoryOut]:
    repos = db.scalars(
        select(Repository)
        .where(Repository.workspace_id == workspace_id)
        .order_by(Repository.created_at.desc())
    )
    return _with_latest(db, list(repos))


@router.get("/{repository_id}")
def get_repository(repo: OwnedRepository, db: Db) -> RepositoryOut:
    return _with_latest(db, [repo])[0]


@router.delete("/{repository_id}", status_code=204)
def delete_repository(repo: OwnedRepository, db: Db) -> None:
    """Runs and files go with it. A scan in progress notices and stops."""
    db.delete(repo)
    db.commit()


@router.get("/{repository_id}/branches")
def list_branches(repo: OwnedRepository, github: GitHub) -> BranchesOut:
    branches, truncated = github.list_branches(repo.owner, repo.name)
    if repo.default_branch in branches:
        branches.remove(repo.default_branch)
    return BranchesOut(branches=[repo.default_branch, *branches], truncated=truncated)


@router.get("/{repository_id}/analyses")
def list_analyses(repo: OwnedRepository, db: Db, limit: int = 20) -> list[AnalysisOut]:
    expire_stale(db, [repo.id])
    return db.scalars(
        select(AnalysisRun)
        .where(AnalysisRun.repository_id == repo.id)
        .order_by(AnalysisRun.created_at.desc())
        .limit(max(1, min(limit, 100)))
    ).all()


@router.post("/{repository_id}/analyses", status_code=202)
def start_analysis(
    body: AnalysisIn, repo: OwnedRepository, db: Db, workspace_id: WorkspaceId, github: GitHub
) -> AnalysisOut:
    ref = (body.ref or "").strip() or repo.default_branch
    # Re-check access: the repository may have become private since it was connected.
    info = github.get_repo(repo.owner, repo.name)
    if info.id != repo.provider_repo_id:
        raise AppError(
            409, "repository_replaced", "A different repository now uses this name. Reconnect it."
        )
    sha = github.resolve_ref(info.owner, info.name, ref)
    repo.owner, repo.name = info.owner, info.name
    expire_stale(db, [repo.id])

    def active_run() -> AnalysisRun | None:
        return db.scalar(
            select(AnalysisRun).where(
                AnalysisRun.repository_id == repo.id,
                AnalysisRun.commit_sha == sha,
                AnalysisRun.status.in_(ACTIVE_STATUSES),
            )
        )

    if existing := active_run():
        return existing

    active = db.scalar(
        select(func.count())
        .select_from(AnalysisRun)
        .join(Repository, Repository.id == AnalysisRun.repository_id)
        .where(Repository.workspace_id == workspace_id, AnalysisRun.status.in_(ACTIVE_STATUSES))
    )
    if active >= get_settings().max_active_runs:
        raise AppError(
            429, "too_many_scans", f"{active} scans are already running. Wait for one to finish."
        )

    run = AnalysisRun(
        repository_id=repo.id, ref=ref, commit_sha=sha, scanner_version=SCANNER_VERSION
    )
    db.add(run)
    try:
        db.commit()
    except IntegrityError:  # another request started the same scan first
        db.rollback()
        if existing := active_run():
            return existing
        raise

    try:
        enqueue_scan(run.id)
    except Exception:
        log.exception("could not enqueue run %s", run.id)
        run.status, run.error_code = "failed", "queue_unavailable"
        run.error_message = "The job queue is unavailable. Check that Redis is running."
        db.commit()
        raise AppError(503, "queue_unavailable", run.error_message) from None
    return run
