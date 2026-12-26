import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RepositoryIn(BaseModel):
    url: str = Field(min_length=1, max_length=2000)


class AnalysisIn(BaseModel):
    ref: str | None = Field(
        default=None, max_length=255, description="Branch, tag or commit. Default branch if empty."
    )


class AnalysisOut(Out):
    id: uuid.UUID
    repository_id: uuid.UUID
    ref: str
    commit_sha: str
    scanner_version: str
    status: str
    stage: str | None
    cancel_requested: bool
    files_total: int
    files_done: int
    summary: dict | None
    warnings: list[str]
    error_code: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class RepositoryOut(Out):
    id: uuid.UUID
    provider: str
    owner: str
    name: str
    visibility: str
    default_branch: str
    description: str | None
    created_at: datetime
    latest_analysis: AnalysisOut | None = None


class RegisteredRepository(RepositoryOut):
    # Set when the submitted URL pointed at a branch, tag or commit.
    requested_ref: str | None = None


class BranchesOut(BaseModel):
    branches: list[str]
    truncated: bool


class TreeNode(BaseModel):
    file_id: uuid.UUID | None = None
    parse_status: str | None = None
    name: str
    path: str
    type: str  # directory | file
    status: str | None = None
    skip_reason: str | None = None
    language: str | None = None
    size: int
    line_count: int | None = None
    # Files below this node, and how many of them were included.
    file_count: int = 1
    included_count: int = 0


class TreeOut(BaseModel):
    path: str
    commit_sha: str
    children: list[TreeNode]


class SymbolOut(Out):
    id: uuid.UUID
    file_id: uuid.UUID
    parent_id: uuid.UUID | None
    kind: str
    name: str
    qualified_name: str
    start_line: int
    end_line: int
    signature: str
    docstring: str | None
    details: dict


class SymbolHit(SymbolOut):
    path: str


class SymbolPage(BaseModel):
    total: int
    items: list[SymbolHit]


class CallOut(Out):
    kind: str
    callee: str
    line: int


class SymbolDetail(SymbolHit):
    commit_sha: str
    # As written in the source; not yet resolved to definitions.
    calls: list[CallOut]


class ImportOut(Out):
    module: str
    name: str | None
    alias: str | None
    level: int
    line: int


class ExportOut(Out):
    name: str
    local_name: str | None
    module: str | None
    line: int


class RouteOut(Out):
    id: uuid.UUID
    file_id: uuid.UUID
    handler_id: uuid.UUID | None
    framework: str | None
    method: str
    prefix: str
    path: str | None
    handler: str
    line: int


class RouteHit(RouteOut):
    file_path: str


class RoutePage(BaseModel):
    total: int
    items: list[RouteHit]


class FileOut(Out):
    id: uuid.UUID
    analysis_run_id: uuid.UUID
    path: str
    status: str
    skip_reason: str | None
    language: str | None
    size: int
    line_count: int | None
    parse_status: str | None
    parse_error: str | None
    redactions: int


class FileDetail(FileOut):
    repository_id: uuid.UUID
    repository: str
    commit_sha: str
    content: str | None
    symbols: list[SymbolOut]
    imports: list[ImportOut]
    exports: list[ExportOut]
    routes: list[RouteOut]
