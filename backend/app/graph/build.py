"""Turns stored facts into nodes, typed edges and resolution results."""

import json
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.architecture.classify import is_test
from app.graph.index import Index, SourceFile, Sym, load_index
from app.graph.modules import External, Package
from app.graph.requests import RouteMatcher, find_requests
from app.graph.resolve import Link, Resolver, Unresolved, Variable
from app.graph.routes import RoutePaths
from app.models import CallSite, Edge, File, FileContent, Import, Node, Route

GRAPH_VERSION = "3"
MAX_EVIDENCE = 20
REQUEST_LANGUAGES = ("JavaScript", "TypeScript")
EDGE_FOR_CALL = {"call": "CALLS", "new": "CALLS", "jsx": "RENDERS", "ref": "USES"}


@dataclass
class _Edge:
    confidence: float
    evidence: list[dict] = field(default_factory=list)
    count: int = 0


class GraphBuilder:
    def __init__(self, db: Session, run_id: uuid.UUID, tick: Callable[[], None]):
        self.db = db
        self.run_id = run_id
        self.tick = tick  # reports progress; raises if the scan should stop
        self.nodes: list[tuple] = []
        self.edges: dict[tuple[uuid.UUID, uuid.UUID, str], _Edge] = {}
        self.external: dict[External, uuid.UUID] = {}
        self.calls: list[tuple] = []
        self.imports: list[tuple] = []
        self.routes: list[tuple] = []
        self.outcomes: Counter[str] = Counter()
        self.reasons: Counter[str] = Counter()

    def build(self) -> dict:
        index = load_index(self.db, self.run_id)
        self.tick()
        resolver = Resolver(index)
        self._add_definitions(index)
        self._link_imports(index, resolver)
        self.tick()
        self._link_bases(index, resolver)
        self._link_calls(index, resolver)
        self._link_routes(index, resolver)
        self._link_requests(index)
        self.tick()
        self._write()
        return self._summary()

    # ---- collecting

    def _node(
        self, node_id: uuid.UUID, kind: str, name: str, file: SourceFile | None,
        start: int | None = None, end: int | None = None, details: dict | None = None,
    ) -> None:  # fmt: skip
        file_id = file.id if file else None
        self.nodes.append(
            (node_id, self.run_id, kind, name, file_id, start, end, json.dumps(details or {}))
        )

    def _edge(
        self, source: uuid.UUID, target: uuid.UUID, kind: str, confidence: float, rule: str,
        line: int,
    ) -> None:  # fmt: skip
        edge = self.edges.setdefault((source, target, kind), _Edge(0.0))
        # The same link seen twice is as good as its best evidence.
        edge.confidence = max(edge.confidence, confidence)
        edge.count += 1
        if len(edge.evidence) < MAX_EVIDENCE:
            edge.evidence.append({"line": line, "rule": rule})

    def _external(self, target: External) -> uuid.UUID:
        if target not in self.external:
            self.external[target] = node_id = uuid.uuid4()
            self._node(node_id, "external", target.name, None, details={"group": target.group})
        return self.external[target]

    def _add_definitions(self, index: Index) -> None:
        for file in index.files.values():
            self._node(file.id, "file", file.path, file)
            for s in file.symbols:
                self._node(s.id, s.kind, s.qualified_name, file, s.line, s.end_line)
                parent, kind = (s.parent.id, "CONTAINS") if s.parent else (file.id, "DEFINES")
                self._edge(parent, s.id, kind, 1.0, "definition", s.line)

    def _link_imports(self, index: Index, resolver: Resolver) -> None:
        for file in index.files.values():
            for fact in file.imports:
                if file.language == "Python":
                    found = resolver.finder.python(file, fact.module, fact.level)
                else:
                    found = resolver.finder.script(file, fact.module)
                if found is None:
                    self.imports.append((fact.id, "unresolved", "module_not_found", None))
                    continue
                target, rule = found.target, found.rule
                # `from package import module` depends on the module, not only the package.
                if file.language == "Python" and fact.name and not isinstance(target, External):
                    inner = resolver.member_of_module(target, fact.name)
                    if inner and isinstance(inner.entity, SourceFile):
                        target = inner.entity
                if isinstance(target, External):
                    node = self._external(target)
                    self.imports.append((fact.id, "external", target.name, node))
                    self._edge(file.id, node, "IMPORTS", found.confidence, rule, fact.line)
                elif isinstance(target, Package):
                    self.imports.append((fact.id, "unresolved", "folder_only", None))
                else:
                    self.imports.append((fact.id, "resolved", rule, target.id))
                    if target is not file:
                        self._edge(file.id, target.id, "IMPORTS", found.confidence, rule, fact.line)

    def _link_bases(self, index: Index, resolver: Resolver) -> None:
        for cls in index.symbols.values():
            for base in resolver.bases(cls) if cls.details.get("bases") else ():
                if isinstance(base, Link) and isinstance(base.entity, Sym) and base.entity != cls:
                    self._edge(
                        cls.id, base.entity.id, "INHERITS", base.confidence, base.rule, cls.line
                    )

    def _link_calls(self, index: Index, resolver: Resolver) -> None:
        files = {file.id: file for file in index.files.values()}
        in_run = select(File.id).where(File.analysis_run_id == self.run_id)
        rows = self.db.execute(
            select(
                CallSite.id, CallSite.file_id, CallSite.caller_id, CallSite.kind, CallSite.callee,
                CallSite.line, CallSite.binding,
            )
            .where(CallSite.file_id.in_(in_run))
            .order_by(CallSite.file_id, CallSite.line, CallSite.id)
        ).all()  # fmt: skip
        for count, row in enumerate(rows):
            if count % 2000 == 0:
                self.tick()
            file = files[row.file_id]
            scope = index.symbols[row.caller_id] if row.caller_id else None
            found = resolver.resolve(file, scope, row.callee, row.binding, row.line)
            if isinstance(found, Link) and isinstance(found.entity, Variable):
                found = resolver.maker(found.entity) or found
            status, detail, target = self._outcome(found)
            if row.kind != "ref":
                self.outcomes[status] += 1
                if status == "unresolved":
                    self.reasons[detail] += 1
            self.calls.append((row.id, status, detail, target))
            if status != "resolved":
                continue
            # Listing its own functions in an object is not a use worth showing.
            if row.kind == "ref" and scope is None and found.entity.file is file:
                continue
            source = scope.id if scope else file.id
            kind = EDGE_FOR_CALL[row.kind]
            self._edge(source, target, kind, found.confidence, found.rule, row.line)

    @staticmethod
    def _outcome(found: Link | Unresolved) -> tuple[str, str, uuid.UUID | None]:
        if isinstance(found, Unresolved):
            return "unresolved", found.reason, None
        if isinstance(found.entity, External):
            return "external", found.entity.name, None
        if isinstance(found.entity, Sym):
            return "resolved", found.rule, found.entity.id
        return "unresolved", "not_a_function", None

    def _link_routes(self, index: Index, resolver: Resolver) -> None:
        files = {file.id: file for file in index.files.values()}
        paths = RoutePaths(index, resolver)
        self.route_files: dict[uuid.UUID, SourceFile] = {}
        self.requestable: list[tuple[uuid.UUID, str, list[str]]] = []
        self.route_lines: set[tuple[uuid.UUID, int]] = set()
        routes = self.db.scalars(
            select(Route)
            .where(Route.analysis_run_id == self.run_id)
            .order_by(Route.file_id, Route.line, Route.id)
        )
        for route in routes:
            file = files[route.file_id]
            full = paths.full_paths(file, route)
            shown = full[0]["path"] if full else "(path is not a literal)"
            self._node(route.id, "route", f"{route.method} {shown}", file, route.line, route.line)
            self._edge(file.id, route.id, "DEFINES", 1.0, "definition", route.line)
            handler, confidence, rule = route.handler_id, 1.0, "decorated_function"
            if handler is None:
                name = route.handler.removesuffix("()").removesuffix(".as_view")
                found = resolver.resolve(file, None, name, None, route.line)
                if isinstance(found, Link) and isinstance(found.entity, Sym):
                    handler, confidence, rule = found.entity.id, found.confidence, found.rule
            if handler:
                self._edge(route.id, handler, "ROUTES_TO", confidence, rule, route.line)
            self.routes.append((route.id, handler, json.dumps(full)))
            self.requestable.append((route.id, route.method, [p["path"] for p in full]))
            self.route_files[route.id] = file
            self.route_lines.add((file.id, route.line))

    def _link_requests(self, index: Index) -> None:
        if not self.requestable:
            return
        matcher = RouteMatcher(self.requestable)
        files = {f.id: f for f in index.files.values() if f.language in REQUEST_LANGUAGES}
        texts = self.db.execute(
            select(FileContent.file_id, FileContent.content)
            .where(FileContent.file_id.in_(files))
            .execution_options(yield_per=200)
        )
        for file_id, text in texts:
            file = files[file_id]
            for request in find_requests(text):
                # Express declares routes with the same words: router.get("/users", list).
                if (file_id, request.line) in self.route_lines:
                    continue
                found = matcher.match(request)
                if found and self._may_request(file, self.route_files[found.route], found.rule):
                    source = file.symbol_at(request.line)
                    self._edge(
                        source.id if source else file.id, found.route, "REQUESTS",
                        found.confidence, found.rule, request.line,
                    )  # fmt: skip

    @staticmethod
    def _may_request(file: SourceFile, target: SourceFile, rule: str) -> bool:
        """Tests start small servers of their own, whose URLs mean nothing in other files."""
        if is_test(target.path):
            return target is file
        return rule == "same_url" or not is_test(file.path)

    # ---- writing

    def _write(self) -> None:
        # No progress reports in here: they use another connection, and would wait forever behind
        # a DELETE of the repository that is itself waiting for this transaction.
        self.db.execute(delete(Node).where(Node.analysis_run_id == self.run_id))
        connection = self.db.connection().connection.driver_connection
        with connection.cursor() as cursor:
            columns = "id, analysis_run_id, kind, name, file_id, start_line, end_line, details"
            self._copy(cursor, f"{Node.__tablename__} ({columns})", self.nodes)
            columns = (
                "id, analysis_run_id, source_id, target_id, type, confidence, occurrences, evidence"
            )
            self._copy(
                cursor,
                f"{Edge.__tablename__} ({columns})",
                (
                    (uuid.uuid4(), self.run_id, source, target, kind, edge.confidence, edge.count,
                     json.dumps(edge.evidence))
                    for (source, target, kind), edge in self.edges.items()
                ),
            )  # fmt: skip
            for model, rows in ((CallSite, self.calls), (Import, self.imports)):
                cursor.execute(
                    "CREATE TEMP TABLE links (id uuid, resolution text, detail text, target uuid)"
                    " ON COMMIT DROP"
                )
                self._copy(cursor, "links", rows)
                cursor.execute(
                    f"UPDATE {model.__tablename__} t SET resolution = l.resolution,"
                    " detail = l.detail, target_id = l.target FROM links l WHERE t.id = l.id"
                )
                cursor.execute("DROP TABLE links")
            cursor.executemany(
                "UPDATE routes SET handler_id = %s, full_paths = %s::jsonb WHERE id = %s",
                [(handler, full, route) for route, handler, full in self.routes],
            )

    def _copy(self, cursor, table: str, rows) -> None:
        with cursor.copy(f"COPY {table} FROM STDIN") as copy:
            for row in rows:
                copy.write_row(row)

    def _summary(self) -> dict:
        kinds = Counter(kind for _, _, kind in self.edges)
        total = sum(self.outcomes.values())
        return {
            "version": GRAPH_VERSION,
            "nodes": len(self.nodes),
            "edges": dict(sorted(kinds.items())),
            "calls": {
                "total": total,
                **{k: self.outcomes[k] for k in ("resolved", "external", "unresolved")},
            },
            "unresolved_reasons": dict(self.reasons.most_common()),
        }
