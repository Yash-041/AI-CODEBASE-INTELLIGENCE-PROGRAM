"""Facts a language parser reports for one file. `scope`, `parent` and `symbol` are indexes into
`symbols`; None means module level."""

import re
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
    # Classes only: attribute name -> type as written, and attribute name -> literal string.
    attributes: dict[str, str] = field(default_factory=dict)
    constants: dict[str, str] = field(default_factory=dict)
    # Lines where the name can be used, when that is less than the whole parent or module, as for
    # a helper declared inside a callback.
    block: tuple[int, int] | None = None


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
    kind: str = "call"  # call | new | jsx (a component being rendered) | ref (passed as a value)
    # Set when the first name is a variable, so it cannot mean a function of the same name.
    # Holds the variable's type if the code states it, else where its value came from, such as
    # "=useState()" or "=''" for a literal, else "".
    binding: str | None = None


class Origins:
    """Where the variables of one scope got their values. A mixin: `names` maps each variable to
    its type, or None for things that are resolved by name, and `parent` is the scope around."""

    names: dict[str, str | None]
    parent: Origins | None
    origins: dict[str, str | None]  # None after two different values

    def came_from(self, name: str, expression: str) -> None:
        """`expression` is the value as written, such as "db.query().all()"."""
        origin = self._expand(expression)
        if name in self.origins and self.origins[name] != origin:
            origin = None
        self.origins[name] = origin

    def _expand(self, expression: str) -> str | None:
        """The same, starting from something that is not a local variable."""
        head = re.split(r"[.(\[]", expression, maxsplit=1)[0]
        if not head or "?" in expression or len(expression) > 300:
            return None
        known = self.binding(head)
        if known is None:
            return expression
        rest = expression[len(head) :]
        start = known[1:] if known.startswith("=") else known and known + "()"
        return start + rest if start else None

    def binding(self, name: str) -> str | None:
        """What a use of the name means here, as in Call.binding."""
        scope: Origins | None = self
        while scope is not None:
            if name in scope.names:
                type_name = scope.names[name]
                if type_name == "" and (origin := scope.origins.get(name)):
                    return "=" + origin
                return type_name
            scope = scope.parent
        return None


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
    router: str | None = None  # the variable the route was added to


@dataclass
class Variable:
    """A module-level variable."""

    type: str = ""  # as written, or "=" and where it came from (see Call.binding), or "" if unknown
    value: str | None = None  # only for literal strings


@dataclass
class Router:
    framework: str
    prefix: str
    root: bool  # an application, which is never mounted inside something else


@dataclass
class Mount:
    """One router placed under another, such as include_router(users.router, prefix="/users")."""

    router: str  # the parent, as written
    target: str  # the child, as written
    prefix: str | None  # None when it is not a literal
    prefix_name: str | None  # the expression, when it is not a literal
    line: int


@dataclass
class ParsedFile:
    symbols: list[Symbol] = field(default_factory=list)
    imports: list[Import] = field(default_factory=list)
    calls: list[Call] = field(default_factory=list)
    routes: list[Route] = field(default_factory=list)
    references: list[Call] = field(default_factory=list)  # kind "ref"
    variables: dict[str, Variable] = field(default_factory=dict)
    routers: dict[str, Router] = field(default_factory=dict)
    mounts: list[Mount] = field(default_factory=list)
    exports: list[Export] = field(default_factory=list)
    error: str | None = None
    partial: bool = False  # there was an error, but the rest of the file was still understood
