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
    # Step inside "scanning": listing | downloading | reading | linking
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
    # parsed | partial | failed; empty when no parser supports the language
    parse_status: Mapped[str | None]
    parse_error: Mapped[str | None]
    redactions: Mapped[int] = mapped_column(default=0, server_default="0")
    # Module-level variables, routers and mounts; input for building the graph.
    module_facts: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")


class FileContent(Base):
    """Source text after secret redaction, with line endings normalised to \\n."""

    __tablename__ = "file_contents"
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="CASCADE"), primary_key=True
    )
    content: Mapped[str]


class Symbol(Base):
    __tablename__ = "symbols"
    __table_args__ = (Index("ix_symbols_run_name", "analysis_run_id", "name"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="CASCADE")
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="CASCADE"), index=True
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("symbols.id", ondelete="CASCADE"), index=True
    )
    # class | function | method | interface | type | enum | namespace
    kind: Mapped[str]
    name: Mapped[str]
    qualified_name: Mapped[str]  # within the file
    start_line: Mapped[int]
    end_line: Mapped[int]
    signature: Mapped[str]
    docstring: Mapped[str | None]
    details: Mapped[dict] = mapped_column(JSONB)


class Import(Base):
    __tablename__ = "imports"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="CASCADE"), index=True
    )
    symbol_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("symbols.id", ondelete="CASCADE"), index=True
    )
    module: Mapped[str]
    name: Mapped[str | None]
    alias: Mapped[str | None]
    level: Mapped[int]
    line: Mapped[int]
    resolution: Mapped[str | None]  # resolved | external | unresolved
    detail: Mapped[str | None]  # the rule, the outside package, or the reason
    target_id: Mapped[uuid.UUID | None]  # a node of the same run


class Export(Base):
    __tablename__ = "exports"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str]
    local_name: Mapped[str | None]
    module: Mapped[str | None]
    line: Mapped[int]


class CallSite(Base):
    """A call exactly as written, and what the graph builder made of it."""

    __tablename__ = "call_sites"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="CASCADE"), index=True
    )
    caller_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("symbols.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(default="call", server_default="call")
    callee: Mapped[str]
    line: Mapped[int]
    binding: Mapped[str | None]
    resolution: Mapped[str | None]  # resolved | external | unresolved
    detail: Mapped[str | None]  # the rule, the outside package, or the reason
    target_id: Mapped[uuid.UUID | None]  # a node of the same run


class Route(Base):
    __tablename__ = "routes"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="CASCADE"), index=True
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("files.id", ondelete="CASCADE"), index=True
    )
    handler_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("symbols.id", ondelete="CASCADE"), index=True
    )
    framework: Mapped[str | None]  # empty when the router is defined in another file
    method: Mapped[str]
    prefix: Mapped[str]
    path: Mapped[str | None]  # empty when it is not a literal
    handler: Mapped[str]
    line: Mapped[int]
    router: Mapped[str | None]
    # [{"path", "complete", "via": [{"file", "line"}]}], including prefixes from other files
    full_paths: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")


class Node(Base):
    """Anything that can be linked. Files, symbols and routes keep their own id."""

    __tablename__ = "nodes"
    __table_args__ = (Index("ix_nodes_run_kind", "analysis_run_id", "kind"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="CASCADE")
    )
    kind: Mapped[str]  # file | route | external | any symbol kind
    name: Mapped[str]
    file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("files.id", ondelete="CASCADE"), index=True
    )
    start_line: Mapped[int | None]
    end_line: Mapped[int | None]
    details: Mapped[dict] = mapped_column(JSONB)


class AiResult(Base):
    """What a model answered, before checking. The key covers the model, the instructions, the
    commit, the evidence and the question, so any change to them asks again."""

    __tablename__ = "ai_results"
    __table_args__ = (UniqueConstraint("repository_id", "key"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE")
    )
    key: Mapped[str]
    model: Mapped[str]
    content: Mapped[dict] = mapped_column(JSONB)
    tokens: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Edge(Base):
    """A link the code gives evidence for. The source always depends on the target, except for
    DEFINES and CONTAINS, which go from the container to its content."""

    __tablename__ = "edges"
    __table_args__ = (
        UniqueConstraint("source_id", "target_id", "type"),
        Index("ix_edges_run_type", "analysis_run_id", "type"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="CASCADE")
    )
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("nodes.id", ondelete="CASCADE"))
    target_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("nodes.id", ondelete="CASCADE"), index=True
    )
    # DEFINES | CONTAINS | IMPORTS | CALLS | RENDERS | USES | INHERITS | ROUTES_TO | REQUESTS
    type: Mapped[str]
    confidence: Mapped[float]
    occurrences: Mapped[int]
    evidence: Mapped[list] = mapped_column(JSONB)  # [{"line", "rule"}] in the source's file
