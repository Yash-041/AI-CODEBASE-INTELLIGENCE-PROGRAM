"""Facts a language parser reports for one file. `scope`, `parent` and `symbol` are indexes into
`symbols`; None means module level."""

from dataclasses import dataclass, field


@dataclass
class Symbol:
    # class | function | method, and for TypeScript: interface | type | enum | namespace
    kind: str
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
    module: str  # "" for Python's "from . import x"
    # None for the whole module; JavaScript also uses "default" and "*"
    name: str | None
    alias: str | None
    level: int  # leading dots of a relative import
    line: int
    scope: int | None


@dataclass
class Call:
    callee: str  # as written, e.g. "self.repo.find"; not resolved to a definition
    line: int
    scope: int | None
    kind: str = "call"  # call | new | jsx (a component being rendered)


@dataclass
class Export:
    """JavaScript only; Python has no export list."""

    name: str  # "*" re-exports everything
    local_name: str | None
    module: str | None  # set for re-exports
    line: int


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
    exports: list[Export] = field(default_factory=list)
    error: str | None = None
    partial: bool = False  # there was an error, but the rest of the file was still understood
