import uuid
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import AppError, not_found
from app.models import AnalysisRun, Repository, User, Workspace
from app.services.github import GitHubClient

DEV_USER = uuid.UUID("00000000-0000-0000-0000-000000000001")
DEV_WORKSPACE = uuid.UUID("00000000-0000-0000-0000-000000000002")

Db = Annotated[Session, Depends(get_db)]


def current_workspace(db: Db) -> uuid.UUID:
    """Until sign-in exists, everyone is one local user. Refuses to run anywhere else."""
    if get_settings().environment != "development":
        raise AppError(501, "auth_not_configured", "Sign-in is not implemented yet.")
    if db.get(Workspace, DEV_WORKSPACE) is None:
        db.execute(
            insert(User)
            .values(id=DEV_USER, email="dev@localhost", auth_provider="development")
            .on_conflict_do_nothing()
        )
        db.execute(
            insert(Workspace)
            .values(id=DEV_WORKSPACE, owner_user_id=DEV_USER, name="Local workspace")
            .on_conflict_do_nothing()
        )
        db.commit()
    return DEV_WORKSPACE


def github_client() -> Iterator[GitHubClient]:
    with GitHubClient() as client:
        yield client


WorkspaceId = Annotated[uuid.UUID, Depends(current_workspace)]
GitHub = Annotated[GitHubClient, Depends(github_client)]


def owned_repository(repository_id: uuid.UUID, db: Db, workspace_id: WorkspaceId) -> Repository:
    repo = db.scalar(
        select(Repository).where(
            Repository.id == repository_id, Repository.workspace_id == workspace_id
        )
    )
    if repo is None:
        raise not_found("Repository")
    return repo


def owned_run(analysis_id: uuid.UUID, db: Db, workspace_id: WorkspaceId) -> AnalysisRun:
    run = db.scalar(
        select(AnalysisRun)
        .join(Repository, Repository.id == AnalysisRun.repository_id)
        .where(AnalysisRun.id == analysis_id, Repository.workspace_id == workspace_id)
    )
    if run is None:
        raise not_found("Analysis")
    return run


OwnedRepository = Annotated[Repository, Depends(owned_repository)]
OwnedRun = Annotated[AnalysisRun, Depends(owned_run)]
