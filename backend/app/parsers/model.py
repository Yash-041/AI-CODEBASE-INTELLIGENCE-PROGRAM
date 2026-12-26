"""Facts a language parser reports for one file. `scope`, `parent` and `symbol` are indexes into
`symbols`; None means module level."""

from dataclasses import dataclass, field


@dataclass
class Symbol:
    kind: str  # class | function | method
    name: str
    qualified_name: str  # within the file, e.g. "Repo.find"
    parent: int | None
    start_line: int  # includes decorators
    end_line: int
    signature: str
    docstring: str | None = None  # first line only
    details: dict = field(default_factory=dict)


@dataclass
class Import:
    module: str  # "" for "from . import x"
    name: str | None  # None for "import x"
    alias: str | None
    level: int  # leading dots of a relative import
    line: int
    scope: int | None


@dataclass
class Call:
    callee: str  # as written, e.g. "self.repo.find"; not resolved to a definition
    line: int
    scope: int | None


@dataclass
class Route:
    framework: str | None  # None when the router object is defined in another file
    method: str
    prefix: str  # prefix declared on the router in this file
    path: str | None  # None when it is not a literal
    handler: str
    symbol: int | None
    line: int


@dataclass
class ParsedFile:
    symbols: list[Symbol] = field(default_factory=list)
    imports: list[Import] = field(default_factory=list)
    calls: list[Call] = field(default_factory=list)
    routes: list[Route] = field(default_factory=list)
    error: str | None = None
