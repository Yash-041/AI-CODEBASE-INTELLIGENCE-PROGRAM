"""The architecture of one scan as a tree of groups, and the part of it that is open on screen.

Only completed scans are loaded. They never change, so the result is kept in memory.
"""

import uuid
from collections import Counter, OrderedDict, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from threading import Lock

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.architecture.classify import (
    COMPOSE_NAME,
    LAYERS,
    MANIFEST_NAMES,
    SERVICES,
    App,
    FileInfo,
    app_of,
    classify,
    compose_images,
    find_apps,
    on_the_map,
)
from app.models import AnalysisRun, Edge, File, FileContent, Import, Node, Route, Symbol

MAX_CHILDREN = 40  # shown inside one group; the rest is summed up in one box
MAX_APPS = 10  # more than this are grouped by folder
FIRST_VIEW = 14  # boxes to aim for when the map opens
MINOR = 0.05  # groups with a smaller share of all links stay closed at first
KEPT_MAPS = 8
LAYER_LABELS = {
    "frontend": "Frontend", "backend": "Backend", "data": "Data",
    "infrastructure": "Infrastructure", "tests": "Tests", "other": "Unclassified",
}  # fmt: skip


@dataclass(eq=False)
class Group:
    id: str
    # root | group | app | outside | layer | folder | file | rest | database | queue | service
    kind: str
    label: str
    path: str = ""
    layer: str | None = None
    parent: Group | None = None
    children: list[Group] = field(default_factory=list)
    files: list[FileInfo] = field(default_factory=list)  # everything below
    app: App | None = None
    weight: int = 0  # links to other files

    def add(self, child: Group) -> Group:
        child.parent = self
        self.children.append(child)
        return child

    def ancestors(self) -> Iterator[Group]:
        current = self.parent
        while current is not None:
            yield current
            current = current.parent


@dataclass(frozen=True)
class FileLink:
    source: uuid.UUID
    target: uuid.UUID
    type: str
    confidence: float
    count: int


@dataclass(frozen=True)
class ServiceUse:
    """Why an outside system is on the map."""

    service: str  # group id
    file: uuid.UUID
    path: str
    line: int
    rule: str  # imports_package | lists_package | compose_image
    detail: str
    owner: str  # id of the group the link starts from, when the file itself is not on the map


@dataclass
class Visible:
    group: Group
    open: bool


class ArchitectureMap:
    def __init__(self, files: list[FileInfo], apps: dict[str, App], repository: str):
        self.files = {file.id: file for file in files}
        self.apps = apps
        self.repository = repository
        self.links: list[FileLink] = []
        self.uses: list[ServiceUse] = []
        self.root = Group("root", "root", repository)
        self.groups: dict[str, Group] = {}
        self._build(files)

    # ---- the tree

    def _build(self, files: list[FileInfo]) -> None:
        by_app: dict[str, list[FileInfo]] = defaultdict(list)
        for file in files:
            file.app = app_of(file.path, self.apps)
            app = self.apps.get(file.app)
            file.layer, file.confidence, file.signal = classify(file, app)
            by_app[file.app].append(file)
        named = [path for path in by_app if path]
        folders = Counter(path.partition("/")[0] for path in named)
        for path in sorted(by_app):
            parent = self.root
            if path and len(named) > MAX_APPS and folders[path.partition("/")[0]] > 1:
                top = path.partition("/")[0]
                parent = self.groups.get(f"group:{top}") or self._group(
                    self.root, Group(f"group:{top}", "group", top, top)
                )
            self._add_app(parent, path, by_app[path], alone=not named)
        for group in list(self.groups.values()):
            if group.kind == "file":
                for above in group.ancestors():
                    above.files.append(group.files[0])

    def _group(self, parent: Group, child: Group) -> Group:
        self.groups[child.id] = child
        return parent.add(child)

    def _add_app(self, parent: Group, path: str, files: list[FileInfo], alone: bool) -> None:
        by_layer = {
            layer: found for layer in LAYERS if (found := [f for f in files if f.layer == layer])
        }
        if path or alone or path in self.apps:
            label = path.removeprefix(parent.path + "/") if path else self.repository
            box = Group(f"app:{path}", "app", label, path, app=self.apps.get(path))
        else:
            box = Group("outside", "outside", "Other files")
        self._group(parent, box)
        if len(by_layer) == 1:
            [box.layer] = by_layer
            self._add_folder(box, path, files, box.layer, path)
            return
        for layer, found in by_layer.items():
            name = Group(f"layer:{path}:{layer}", "layer", LAYER_LABELS[layer], path, layer)
            self._add_folder(self._group(box, name), path, found, layer, path)

    def _add_folder(
        self, box: Group, folder: str, files: list[FileInfo], layer: str, app: str
    ) -> None:
        """Fill a box with the folders and files directly inside, skipping chains of one."""
        skip = len(folder) + 1 if folder else 0
        below: dict[str, list[FileInfo]] = defaultdict(list)
        direct = []
        for file in files:
            name, _, rest = file.path[skip:].partition("/")
            if rest:
                below[name].append(file)
            else:
                direct.append(file)
        if len(below) == 1 and not direct:
            [(name, inside)] = below.items()
            self._add_folder(box, f"{folder}/{name}".lstrip("/"), inside, layer, app)
            return
        for name, inside in sorted(below.items()):
            path = f"{folder}/{name}".lstrip("/")
            if len(inside) == 1:
                direct += inside
                continue
            child = Group(f"folder:{app}:{layer}:{path}", "folder", name, path, layer)
            self._add_folder(self._group(box, child), path, inside, layer, app)
        for file in direct:
            leaf = Group(str(file.id), "file", file.path[skip:], file.path, layer, files=[file])
            self._group(box, leaf)

    def add_service(self, package: str, use: ServiceUse) -> None:
        label, kind = SERVICES[package]
        if use.service not in self.groups:
            self._group(self.root, Group(use.service, kind, label))
        self.uses.append(use)

    def finish(self) -> None:
        """Order everything by how connected it is, once all links are known."""
        weights: Counter[uuid.UUID] = Counter()
        for link in self.links:
            weights[link.source] += link.count
            weights[link.target] += link.count
        for group in (self.root, *self.groups.values()):
            group.weight = sum(weights[file.id] for file in group.files)
        order = {layer: i for i, layer in enumerate(LAYERS)}
        for group in (self.root, *self.groups.values()):
            group.children.sort(
                key=lambda g: (order[g.layer] if g.kind == "layer" else 0, -g.weight, g.path)
            )

    # ---- the open part

    def shown_children(self, group: Group, focus: Group | None = None) -> list[Group]:
        """The children with the most links, then one box for all others."""
        services = [c for c in group.children if c.kind in ("database", "queue", "service")]
        others = [c for c in group.children if c not in services]
        if len(others) <= MAX_CHILDREN:
            return others + services
        keep = {focus, *focus.ancestors()} if focus else set()
        shown = [c for i, c in enumerate(others) if i < MAX_CHILDREN - 1 or c in keep]
        rest = [c for c in others if c not in set(shown)]
        layers = {c.layer for c in rest}
        more = Group(
            f"rest:{group.id}", "rest", f"{len(rest)} more", group.path,
            layers.pop() if len(layers) == 1 else None, group,
            files=[file for c in rest for file in c.files], weight=sum(c.weight for c in rest),
        )  # fmt: skip
        return [*shown, more, *services]

    def first_view(self) -> set[str]:
        """What is open at first: enough to be useful, few enough to read."""
        opened: set[str] = set()
        least = MINOR * self.root.weight
        count = len(self.shown_children(self.root))
        while True:
            closed = [
                v.group
                for v in self.visible(opened)
                if not v.open
                and v.group.children
                and v.group.layer not in ("tests", "infrastructure")
                and v.group.weight >= least
            ]
            closed.sort(key=lambda g: (g.kind not in ("group", "app"), -g.weight, g.id))
            for group in closed:
                larger = count + len(self.shown_children(group)) - 1
                if larger <= (FIRST_VIEW if group.kind in ("group", "app") else FIRST_VIEW // 2):
                    opened.add(group.id)
                    count = larger
                    break
            else:
                return opened

    def visible(self, opened: Iterable[str], focus: Group | None = None) -> list[Visible]:
        opened = set(opened)
        if focus:
            opened |= {g.id for g in focus.ancestors()}
        result = []
        stack = list(reversed(self.shown_children(self.root, focus)))
        while stack:
            group = stack.pop()
            is_open = group.id in opened and bool(group.children)
            result.append(Visible(group, is_open))
            if is_open:
                stack.extend(reversed(self.shown_children(group, focus)))
        return result

    def find(self, group_id: str, focus: Group | None = None) -> Group | None:
        if group_id.startswith("rest:"):
            parent = self.find(group_id.removeprefix("rest:")) or (
                self.root if group_id == "rest:root" else None
            )
            shown = self.shown_children(parent, focus) if parent else []
            return next((g for g in shown if g.id == group_id), None)
        return self.groups.get(group_id)

    def visible_links(self, shown: list[Visible]) -> dict[tuple[str, str], dict]:
        """Links between boxes: the number of each type, the best confidence and one place."""
        place: dict[uuid.UUID, str] = {}
        on_screen = {v.group.id for v in shown}
        for v in shown:
            if not v.open:
                place.update((file.id, v.group.id) for file in v.group.files)
        found: dict[tuple[str, str], dict] = {}

        def add(source: str, target: str, kind: str, confidence: float, count: int, at) -> None:
            link = found.setdefault(
                (source, target), {"types": Counter(), "confidence": {}, "example": at, "most": 0}
            )
            if count > link["most"]:
                link["example"], link["most"] = at, count
            link["types"][kind] += count
            link["confidence"][kind] = max(confidence, link["confidence"].get(kind, 0))

        for link in self.links:
            source, target = place.get(link.source), place.get(link.target)
            if source and target and source != target:
                file = self.files[link.source]
                at = (file.path, file.id, None)
                add(source, target, link.type, link.confidence, link.count, at)
        for use in self.uses:
            source = place.get(use.file)
            if source is None:
                owner = self.groups.get(use.owner)
                chain = (owner, *owner.ancestors()) if owner else ()
                source = next((g.id for g in chain if g.id in on_screen), None)
            if source:
                add(source, use.service, "CONNECTS", 0.9, 1, (use.path, use.file, use.line))
        return found


# ---- loading


def _load(db: Session, run: AnalysisRun, repository: str) -> ArchitectureMap:
    in_run = File.analysis_run_id == run.id
    files: dict[uuid.UUID, FileInfo] = {}
    wanted: dict[uuid.UUID, str] = {}
    rows = db.execute(
        select(File.id, File.path, File.language, File.line_count)
        .where(in_run, File.status == "included", File.is_dir.is_(False))
        .order_by(File.path)
    )
    for r in rows:
        name = r.path.rpartition("/")[2].lower()
        if name in MANIFEST_NAMES or COMPOSE_NAME.match(name):
            wanted[r.id] = r.path
        if on_the_map(r.path, r.language):
            files[r.id] = FileInfo(r.id, r.path, r.language, r.line_count or 0)

    for r in db.execute(
        select(Symbol.file_id, Symbol.name, Symbol.kind, Symbol.start_line, Symbol.details)
        .where(Symbol.analysis_run_id == run.id)
        .order_by(Symbol.file_id, Symbol.start_line)
    ):
        if file := files.get(r.file_id):
            file.symbols += 1
            if r.details.get("component") and file.component is None:
                file.component = (r.name, r.start_line)
            if r.kind == "class":
                file.classes.append((r.name, r.start_line, r.details))
    for r in db.execute(
        select(Route.file_id, func.max(Route.framework), func.min(Route.line), func.count())
        .where(Route.analysis_run_id == run.id, Route.framework.is_not(None))
        .group_by(Route.file_id)
    ):
        if file := files.get(r[0]):
            file.route = (r[1], r[2], r[3])
    for r in db.execute(
        select(Import.file_id, Import.detail, func.min(Import.line))
        .join(File, File.id == Import.file_id)
        .where(in_run, Import.resolution == "external")
        .group_by(Import.file_id, Import.detail)
    ):
        if file := files.get(r[0]):
            file.packages[r[1]] = r[2]

    texts = {
        r.file_id: r.content
        for r in db.execute(
            select(FileContent.file_id, FileContent.content).where(FileContent.file_id.in_(wanted))
        )
    }
    apps = find_apps([(i, path, texts[i]) for i, path in wanted.items() if i in texts])
    result = ArchitectureMap(list(files.values()), apps, repository)

    source, target = aliased(Node), aliased(Node)
    for r in db.execute(
        select(
            source.file_id, target.file_id, Edge.type, func.max(Edge.confidence),
            func.sum(Edge.occurrences),
        )
        .join(source, source.id == Edge.source_id)
        .join(target, target.id == Edge.target_id)
        .where(
            Edge.analysis_run_id == run.id,
            Edge.type.not_in(("DEFINES", "CONTAINS")),
            source.file_id != target.file_id,
        )
        .group_by(source.file_id, target.file_id, Edge.type)
    ):  # fmt: skip
        if r[0] in files and r[1] in files:
            result.links.append(FileLink(r[0], r[1], r[2], r[3], int(r[4])))
    _add_services(result, {wanted[i]: (i, text) for i, text in texts.items()})
    result.finish()
    return result


def _add_services(result: ArchitectureMap, texts: dict[str, tuple[uuid.UUID, str]]) -> None:
    def add(package: str, *where) -> None:
        service = f"service:{SERVICES[package][0]}"
        result.add_service(package, ServiceUse(service, *where))

    imported = set()
    for file in result.files.values():
        for package, line in file.packages.items():
            if package in SERVICES:
                where = (file.id, file.path, line, "imports_package", package, "")
                add(package, *where)
                if file.layer != "tests":
                    imported.add((file.app, SERVICES[package][0]))
    for app in result.apps.values():
        for package, (file_id, line) in app.packages.items():
            if package in SERVICES and (app.path, SERVICES[package][0]) not in imported:
                owner = f"app:{app.path}"
                if owner in result.groups:
                    path = app.manifests[file_id]
                    add(package, file_id, path, line, "lists_package", package, owner)
    for path, (file_id, text) in texts.items():
        if COMPOSE_NAME.match(path.rpartition("/")[2]):
            for image, line in compose_images(text):
                if image in SERVICES:
                    add(image, file_id, path, line, "compose_image", image, "")


_maps: OrderedDict[uuid.UUID, ArchitectureMap] = OrderedDict()
_lock = Lock()
_loading = Lock()  # one at a time, so requests for the same map do not each work it out


def _kept(run_id: uuid.UUID) -> ArchitectureMap | None:
    with _lock:
        if run_id in _maps:
            _maps.move_to_end(run_id)
        return _maps.get(run_id)


def architecture_of(db: Session, run: AnalysisRun, repository: str) -> ArchitectureMap:
    """The caller must have checked that the run is completed and may be seen."""
    if found := _kept(run.id):
        return found
    with _loading:
        if found := _kept(run.id):
            return found
        loaded = _load(db, run, repository)
        with _lock:
            _maps[run.id] = loaded
            while len(_maps) > KEPT_MAPS:
                _maps.popitem(last=False)
        return loaded
