import uuid
from datetime import datetime
from typing import Annotated, Literal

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


class NodeOut(BaseModel):
    """Anything that can be linked. Files, symbols and routes keep their own id."""

    id: uuid.UUID
    kind: str  # file | route | external | any symbol kind
    name: str
    file_id: uuid.UUID | None
    path: str | None
    start_line: int | None
    end_line: int | None


class EdgeOut(Out):
    source_id: uuid.UUID
    target_id: uuid.UUID
    type: str
    confidence: float
    occurrences: int
    evidence: list[dict]  # [{"line", "rule"}], lines are in the source's file


class RelationshipOut(EdgeOut):
    node: NodeOut  # the other end


class RelationshipGroup(BaseModel):
    type: str
    total: int
    items: list[RelationshipOut]


class Relationships(BaseModel):
    node: NodeOut
    incoming: list[RelationshipGroup]
    outgoing: list[RelationshipGroup]


class Neighborhood(BaseModel):
    node: NodeOut
    nodes: list[NodeOut]
    distances: dict[uuid.UUID, int]
    edges: list[EdgeOut]
    truncated: bool


class CallOut(Out):
    kind: str  # call | new | jsx | ref (a function passed as a value)
    callee: str  # as written in the source
    line: int
    resolution: str | None  # resolved | external | unresolved
    detail: str | None  # the rule, the outside package, or the reason
    target: NodeOut | None = None


class SymbolDetail(SymbolHit):
    commit_sha: str
    calls: list[CallOut]


class ImportOut(Out):
    module: str
    name: str | None
    alias: str | None
    level: int
    line: int
    resolution: str | None
    detail: str | None
    target_id: uuid.UUID | None  # a file, or an outside package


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
    # Every full URL, including prefixes from other files: [{"path", "complete", "via"}]
    full_paths: list[dict]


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


class ArchitectureNode(BaseModel):
    id: str
    parent: str | None  # the open group around it
    kind: str  # group | app | layer | folder | file | rest | database | queue | service
    label: str
    path: str
    layer: str | None  # empty when mixed
    files: int
    lines: int
    symbols: int
    routes: int
    confidence: float | None  # how sure the layer is; files only
    can_open: bool
    open: bool


class ArchitectureEdge(BaseModel):
    source: str  # depends on target
    target: str
    types: dict[str, int]
    confidence: dict[str, float]  # the best of each type


class ArchitectureOut(BaseModel):
    nodes: list[ArchitectureNode]  # parents before children
    edges: list[ArchitectureEdge]
    layers: dict[str, int]  # files in each
    files_on_map: int
    files_scanned: int
    focus: str | None


class SignalOut(BaseModel):
    layer: str | None
    rule: str
    files: int
    # One example
    file_id: uuid.UUID
    path: str
    line: int | None
    detail: str


class FileSummary(BaseModel):
    file_id: uuid.UUID
    path: str
    symbols: int
    links: int


class ArchitectureDetails(BaseModel):
    id: str
    languages: dict[str, int]
    unclassified: int
    signals: list[SignalOut]
    key_files: list[FileSummary]
    manifests: list[FileSummary]


class EvidenceItem(BaseModel):
    type: str
    rule: str
    confidence: float
    file_id: uuid.UUID
    path: str
    line: int
    source: str
    target: str
    target_file_id: uuid.UUID | None
    target_line: int | None


class EvidencePage(BaseModel):
    total: int
    items: list[EvidenceItem]


class SearchHit(BaseModel):
    id: uuid.UUID  # the file, symbol or route itself
    layer: str
    name: str
    kind: str
    file_id: uuid.UUID
    line: int | None
    path: str


class ImpactNode(NodeOut):
    distance: int  # links between it and the change
    certain: bool
    confidence: float  # of the weakest link on the way
    through: uuid.UUID  # the next node toward the change
    type: str  # how it depends on that node
    line: int
    test: bool


class UnlinkedCall(BaseModel):
    file_id: uuid.UUID
    path: str
    line: int
    callee: str


class ImpactOut(BaseModel):
    node: NodeOut
    nodes: list[ImpactNode]
    truncated: bool
    unlinked_total: int
    unlinked: list[UnlinkedCall]


class PackageOut(BaseModel):
    name: str
    files: int
    framework: str | None  # its usual name, when it is one


class ActivityLanguage(BaseModel):
    name: str
    files: int


class ActivityFile(BaseModel):
    path: str
    language: str | None
    lines: int | None
    symbols: int


class ActivityOut(BaseModel):
    languages: list[ActivityLanguage]
    symbols: int
    routes: int
    links: int
    recent: list[ActivityFile]


class AiStatus(BaseModel):
    enabled: bool
    model: str
    host: str  # where questions and code are sent


class AiSource(BaseModel):
    title: str
    path: str | None
    file_id: uuid.UUID | None
    start: int | None
    end: int | None


class AiClaim(BaseModel):
    text: str
    general: bool  # common knowledge instead of something this code shows
    sources: list[AiSource]


class AiSection(BaseModel):
    title: str | None
    claims: list[AiClaim]


class AiAnswer(BaseModel):
    found: bool
    sections: list[AiSection]
    dropped: int  # statements left out because the evidence did not support them
    caveats: list[str]
    next_questions: list[str]
    evidence: int  # how many pieces of evidence the model was given
    model: str | None
    tokens: int
    cached: bool
    created_at: datetime | None


class Turn(BaseModel):
    question: str = Field(max_length=1000)
    answer: str = Field(max_length=1500)


class QuestionIn(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    file_id: uuid.UUID | None = None  # the file on screen, for "this file"
    history: list[Turn] = Field(default=[], max_length=2)


class NamedFile(BaseModel):
    file_id: uuid.UUID
    path: str


class SystemModule(BaseModel):
    name: str
    files: int
    top: list[FileSummary]


class SystemPart(BaseModel):
    key: str
    model: Place  # the figure that stands for it
    name: str
    path: str
    files: int
    modules: list[SystemModule]
    packages: list[str]
    used_in: list[NamedFile]  # for a service


class SystemLink(BaseModel):
    source: str
    target: str
    verb: str
    certain: bool


class FirstFile(BaseModel):
    file_id: uuid.UUID
    path: str
    uses: int  # files
    used_by: int


class ToldPart(BaseModel):
    part: str
    role: str
    text: str
    files: list[NamedFile]  # those that the text names


class ToldLink(BaseModel):
    source: str
    target: str
    text: str


class Feature(BaseModel):
    title: str
    text: str
    question: str  # asks for its execution flow


class SystemStory(BaseModel):
    """What the model wrote about the parts, which the scan found."""

    purpose: str
    parts: list[ToldPart]
    links: list[ToldLink]
    features: list[Feature]
    caveats: list[str]
    dropped: int
    model: str


class SystemView(BaseModel):
    parts: list[SystemPart]
    links: list[SystemLink]
    first: list[FirstFile]
    story: SystemStory | None  # null until someone asks for it


class FlowSpot(BaseModel):
    """The lines at which a step of a flow happens."""

    file_id: uuid.UUID
    start: int = Field(ge=1)
    end: int = Field(ge=1)


class FlowQuestionIn(BaseModel):
    """A question about a flow that is on show."""

    question: str = Field(min_length=2, max_length=1000)
    steps: list[FlowSpot] = Field(min_length=1, max_length=12)
    at: int = Field(ge=0)  # the step on show, for "this step"
    history: list[Turn] = Field(default=[], max_length=2)


class MapQuestionIn(BaseModel):
    """A question about the map, which is described as in the request that drew it."""

    question: str = Field(min_length=2, max_length=1000)
    open: list[Annotated[str, Field(max_length=2000)]] | None = Field(default=None, max_length=200)
    focus: uuid.UUID | None = None
    # The chosen box, or both ends of the chosen arrow.
    picked: list[Annotated[str, Field(max_length=2000)]] = Field(default=[], max_length=2)
    history: list[Turn] = Field(default=[], max_length=2)


class NamedBox(BaseModel):
    id: str
    label: str


class MapAnswer(AiAnswer):
    boxes: list[NamedBox]  # what the answer is about, in the order of the work


class StepLink(BaseModel):
    """A link in the graph that leads to a step, which shows that the order is not a guess."""

    step: int  # the earlier step, counted from 0
    verb: str
    back: bool  # the earlier step is used by this one
    certain: bool


Place = Literal["page", "server", "database", "ai", "queue", "mail", "file", "cloud"]


class WalkStep(BaseModel):
    title: str
    call: str | None  # the function or request at its centre, if the evidence has it
    receives: str
    returns: str
    text: str
    place: Place  # who does the work
    name: str  # the definition or file where it happens
    kind: str
    layer: str | None
    path: str
    file_id: uuid.UUID
    start: int
    end: int
    sources: list[AiSource]
    link: StepLink | None


class Walkthrough(BaseModel):
    found: bool
    title: str
    summary: str
    steps: list[WalkStep]
    dropped: int
    caveats: list[str]
    next_questions: list[str]
    model: str | None
    cached: bool


class WalkthroughIn(BaseModel):
    question: str = Field(min_length=2, max_length=500)
