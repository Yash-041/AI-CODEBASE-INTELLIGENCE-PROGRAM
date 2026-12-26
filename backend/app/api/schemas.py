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
