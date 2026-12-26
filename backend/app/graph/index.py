"""In-memory view of one scan's facts, used while linking them together."""

import uuid
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Export, File, FileContent, Import, Symbol

CONFIG_NAMES = ("tsconfig", "jsconfig", "package.json")


@dataclass(eq=False, slots=True)
class Sym:
    id: uuid.UUID
    file: SourceFile
    name: str
    qualified_name: str
    kind: str
    line: int
    end_line: int
    details: dict
    parent: Sym | None = None

    @property
    def local_name(self) -> str:
        """The name inside its parent, such as "api.list" for a function in an object."""
        if self.parent is None:
            return self.qualified_name
        return self.qualified_name.removeprefix(self.parent.qualified_name + ".")

    @property
    def block(self) -> list[int] | None:
        """First and last line where the name is visible, if not everywhere in its parent."""
        return self.details.get("block")

    @property
    def owner_class(self) -> Sym | None:
        """The class this code belongs to, looking outwards."""
        current: Sym | None = self
        while current is not None and current.kind != "class":
            current = current.parent
        return current


@dataclass(eq=False, slots=True)
class ImportFact:
    id: uuid.UUID
    file: SourceFile
    module: str
    name: str | None
    alias: str | None
    level: int
    line: int
    scope: uuid.UUID | None

    @property
    def local(self) -> str | None:
        if self.alias or self.name:
            return self.alias or self.name
        # `import a.b` makes "a" available
        return self.module.partition(".")[0] if self.file.language == "Python" else None


@dataclass(eq=False, slots=True)
class ExportFact:
    name: str
    local_name: str | None
    module: str | None


@dataclass(eq=False, slots=True)
class SourceFile:
    id: uuid.UUID
    path: str
    language: str | None
    facts: dict
    symbols: list[Sym] = field(default_factory=list)
    imports: list[ImportFact] = field(default_factory=list)
    exports: dict[str, list[ExportFact]] = field(default_factory=lambda: defaultdict(list))
    by_name: dict[str, Sym] = field(default_factory=dict)  # qualified name -> last definition
    members: dict[tuple[uuid.UUID, str], Sym] = field(default_factory=dict)
    # JavaScript only: a class may have a static and an instance method of the same name.
    static_members: dict[tuple[uuid.UUID, str], Sym] = field(default_factory=dict)
    # (parent or None, first part of the name) -> definitions visible only in part of the parent
    in_blocks: dict[tuple[uuid.UUID | None, str], list[Sym]] = field(
        default_factory=lambda: defaultdict(list)
    )
    # (scope or None, local name) -> import
    bindings: dict[tuple[uuid.UUID | None, str], ImportFact] = field(default_factory=dict)

    def symbol_at(self, line: int) -> Sym | None:
        """The innermost definition around a line."""
        around = [s for s in self.symbols if s.line <= line <= s.end_line]
        return min(around, key=lambda s: s.end_line - s.line, default=None)

    @property
    def directory(self) -> str:
        return self.path.rpartition("/")[0]


@dataclass
class Index:
    files: dict[str, SourceFile]
    symbols: dict[uuid.UUID, Sym]
    configs: dict[str, str]  # path -> text of tsconfig and package.json files


def load_index(db: Session, run_id: uuid.UUID) -> Index:
    rows = db.execute(
        select(File.id, File.path, File.language, File.module_facts)
        .where(File.analysis_run_id == run_id, File.status == "included")
        .order_by(File.path)
    )
    files = {r.id: SourceFile(r.id, r.path, r.language, r.module_facts) for r in rows}

    symbols: dict[uuid.UUID, Sym] = {}
    parents: list[tuple[Sym, uuid.UUID]] = []
    for r in db.execute(
        select(
            Symbol.id, Symbol.file_id, Symbol.name, Symbol.qualified_name, Symbol.kind,
            Symbol.start_line, Symbol.end_line, Symbol.details, Symbol.parent_id,
        )
        .where(Symbol.analysis_run_id == run_id)
        .order_by(Symbol.file_id, Symbol.start_line, Symbol.end_line.desc(), Symbol.id)
    ):  # fmt: skip
        file = files[r.file_id]
        symbol = Sym(
            r.id, file, r.name, r.qualified_name, r.kind, r.start_line, r.end_line, r.details
        )
        symbols[r.id] = symbol
        file.symbols.append(symbol)
        if r.parent_id:
            parents.append((symbol, r.parent_id))
        if symbol.block:
            continue
        # A type and a value may share a name in TypeScript; prefer the one that can be called.
        known = file.by_name.get(r.qualified_name)
        if known is None or r.kind not in ("interface", "type"):
            file.by_name[r.qualified_name] = symbol
    for symbol, parent_id in parents:
        symbol.parent = symbols[parent_id]
        if not symbol.block:
            is_static = symbol.details.get("static")
            members = symbol.file.static_members if is_static else symbol.file.members
            members[parent_id, symbol.name] = symbol
    for symbol in symbols.values():
        if symbol.block:
            key = symbol.parent and symbol.parent.id, symbol.local_name.partition(".")[0]
            symbol.file.in_blocks[key].append(symbol)

    in_run = select(File.id).where(File.analysis_run_id == run_id)
    for r in db.execute(
        select(
            Import.id, Import.file_id, Import.module, Import.name, Import.alias, Import.level,
            Import.line, Import.symbol_id,
        )
        .where(Import.file_id.in_(in_run))
        .order_by(Import.file_id, Import.line, Import.id)
    ):  # fmt: skip
        file = files[r.file_id]
        fact = ImportFact(r.id, file, r.module, r.name, r.alias, r.level, r.line, r.symbol_id)
        file.imports.append(fact)
        if fact.local:
            file.bindings.setdefault((r.symbol_id, fact.local), fact)

    for r in db.execute(
        select(Export.file_id, Export.name, Export.local_name, Export.module)
        .where(Export.file_id.in_(in_run))
        .order_by(Export.file_id, Export.line, Export.id)
    ):
        files[r.file_id].exports[r.name].append(ExportFact(r.name, r.local_name, r.module))

    by_path = {file.path: file for file in files.values()}
    wanted = {
        file.id: path
        for path, file in by_path.items()
        if path.endswith(".json") and path.rpartition("/")[2].startswith(CONFIG_NAMES)
    }
    texts = db.execute(
        select(FileContent.file_id, FileContent.content).where(FileContent.file_id.in_(wanted))
    )
    return Index(by_path, symbols, {wanted[r.file_id]: r.content for r in texts})
