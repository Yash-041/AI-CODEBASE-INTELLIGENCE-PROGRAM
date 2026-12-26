import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ACTIVE_STATUSES = ("queued", "scanning")


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_N_label)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {str: Text, datetime: DateTime(timezone=True)}


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(unique=True)
    auth_provider: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Workspace(Base):
    """Tenant boundary: every repository query is filtered by workspace."""

    __tablename__ = "workspaces"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str]


class Repository(Base):
    __tablename__ = "repositories"
    __table_args__ = (UniqueConstraint("workspace_id", "provider", "provider_repo_id"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(default="github")
    # GitHub's numeric id survives renames, unlike owner/name.
    provider_repo_id: Mapped[int] = mapped_column(BigInteger)
    owner: Mapped[str]
    name: Mapped[str]
    visibility: Mapped[str]
    default_branch: Mapped[str]
    description: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"
    __table_args__ = (
        # Makes "start analysis" idempotent while a scan of the same commit is in progress.
        Index(
            "uq_analysis_runs_active_commit",
            "repository_id",
            "commit_sha",
            unique=True,
            postgresql_where=text("status IN ('queued', 'scanning')"),
        ),
        Index("ix_analysis_runs_repository_created", "repository_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE")
    )
    ref: Mapped[str]
    commit_sha: Mapped[str]
    scanner_version: Mapped[str]
    # queued | scanning | completed | failed | cancelled
    status: Mapped[str] = mapped_column(default="queued")
    # Step inside "scanning": listing | downloading | reading | saving
    stage: Mapped[str | None]
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    attempts: Mapped[int] = mapped_column(default=0)
    files_total: Mapped[int] = mapped_column(default=0)
    files_done: Mapped[int] = mapped_column(default=0)
    summary: Mapped[dict | None] = mapped_column(JSONB)
    warnings: Mapped[list] = mapped_column(JSONB, default=list)
    error_code: Mapped[str | None]
    error_message: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    # Heartbeat used to detect scans whose worker died.
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class File(Base):
    """One manifest entry. An ignored directory is a single entry covering many files."""

    __tablename__ = "files"
    __table_args__ = (UniqueConstraint("analysis_run_id", "path"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="CASCADE")
    )
    path: Mapped[str]
    is_dir: Mapped[bool] = mapped_column(default=False)
    file_count: Mapped[int] = mapped_column(default=1)
    # included | metadata | skipped
    status: Mapped[str]
    skip_reason: Mapped[str | None]
    language: Mapped[str | None]
    size: Mapped[int] = mapped_column(BigInteger)
    line_count: Mapped[int | None]
    blob_sha: Mapped[str | None]
    content_hash: Mapped[str | None]
