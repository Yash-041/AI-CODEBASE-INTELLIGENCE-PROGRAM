"""The whole system in a few parts, each shown once: the pages, the server and what runs outside.

The map shows how code is ordered; this shows what works together while the system runs.
"""

import sys
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from app.architecture.classify import FileInfo
from app.architecture.map import ArchitectureMap, Group

MAX_PARTS = 8
# These come with the language, so they say nothing about how something is built.
BUILT_IN = sys.stdlib_module_names | set(
    "assert buffer child_process cluster crypto dns events fs http http2 https module net os path "
    "process querystring readline stream timers tls tty url util vm worker_threads zlib".split()
)
MODELS = {"database": "database", "queue": "queue", "service": "cloud"}
OUTSIDE = {
    **dict.fromkeys(("OpenAI", "Anthropic", "Google Gemini", "Groq"), "ai"),
    **dict.fromkeys(("SendGrid", "Resend", "Email server"), "mail"),
    **dict.fromkeys(("Cloudinary", "MinIO"), "file"),
}
VERBS = {
    "page": "shows", "server": "calls", "database": "stores and reads data in",
    "ai": "gets AI answers from", "queue": "hands work to", "mail": "sends mail through",
    "file": "keeps files in", "cloud": "connects to",
}  # fmt: skip


@dataclass
class Module:
    name: str
    files: list[FileInfo]


@dataclass
class Part:
    key: str
    model: str  # which figure stands for it: a place of a flow
    name: str
    path: str = ""
    files: list[FileInfo] = field(default_factory=list)
    modules: list[Module] = field(default_factory=list)
    packages: list[str] = field(default_factory=list)
    used_in: list[FileInfo] = field(default_factory=list)  # for a service


@dataclass
class PartLink:
    source: str
    target: str
    verb: str
    count: int
    certain: bool


@dataclass
class System:
    parts: list[Part]
    links: list[PartLink]
    first: list[tuple[FileInfo, int, int]]  # files to read first: uses, used by


def _apps(group: Group) -> list[Group]:
    """The applications, also those that are grouped by folder."""
    return [
        app
        for child in group.children
        for app in (
            _apps(child) if child.kind == "group" else [child] if child.kind == "app" else []
        )
    ]


def _modules(files: list[FileInfo], most: int = 6, mostly: float = 0.8) -> list[Module]:
    """The folders below the one that all files share, or at least most of them."""
    folders = [f.path.split("/")[:-1] for f in files]
    shared = 0
    while folders and all(len(x) > shared and x[shared] == folders[0][shared] for x in folders):
        shared += 1
    # A few files next to one folder, such as an entry point, do not hide what is in that folder.
    inside = Counter(x[shared] for x in folders if len(x) > shared)
    if inside and (top := inside.most_common(1)[0])[1] >= mostly * len(files):
        pairs = zip(files, folders, strict=True)
        deeper = [f for f, x in pairs if x[shared : shared + 1] == [top[0]]]
        if len({tuple(f.path.split("/")[:-1]) for f in deeper}) > 1:
            files, folders = deeper, [f.path.split("/")[:-1] for f in deeper]
            shared += 1
    found: dict[str, list[FileInfo]] = defaultdict(list)
    for file, folder in zip(files, folders, strict=True):
        if len(folder) > shared:
            found[folder[shared]].append(file)
    named = sorted(found.items(), key=lambda m: (-sum(f.lines for f in m[1]), m[0]))
    return [Module(name, sorted(own, key=lambda f: -f.lines)) for name, own in named[:most]]


def _packages(files: list[FileInfo], most: int = 6) -> list[str]:
    used = Counter(
        package
        for file in files
        for package in file.packages
        if package.removeprefix("node:") not in BUILT_IN
    )
    return [name for name, _ in sorted(used.items(), key=lambda p: (-p[1], p[0]))[:most]]


def system_of(found: ArchitectureMap) -> System:
    parts: list[Part] = []

    def add(model: str, name: str, path: str, files: list[FileInfo]) -> None:
        key = f"part{len(parts) + 1}"
        parts.append(Part(key, model, name, path, files, _modules(files), _packages(files)))

    apps = []
    for app in _apps(found.root):
        code = [f for f in app.files if f.layer not in ("tests", "infrastructure")]
        pages = [f for f in code if f.layer == "frontend"]
        logic = [f for f in code if f.layer != "frontend"]
        known = [f for f in logic if f.layer in ("backend", "data")]
        # Templates in a server, or helpers in a frontend, are not a part of their own.
        if len(pages) < 0.25 * len(code):
            pages, logic = [], code
        elif not known or len(logic) < 0.25 * len(code):
            pages, logic = code, []
        apps += [(model, app, own) for model, own in (("page", pages), ("server", logic)) if own]
    apps.sort(key=lambda a: (a[0] != "page", -sum(f.lines for f in a[2])))
    if len(apps) == 1:
        # One application, such as a library: its folders are the parts.
        [(model, app, files)] = apps
        folders = _modules(files, 5, 1)
        if len(folders) > 1:
            for folder in folders:
                look = Counter(f.layer == "frontend" for f in folder.files).most_common(1)[0][0]
                add("page" if look else "server", folder.name, app.path, folder.files)
        else:
            add(model, app.label, app.path, files)
    else:
        kinds = Counter(model for model, _, _ in apps)
        for model, app, files in apps[: MAX_PARTS - 2]:
            plain = "Frontend" if model == "page" else "Backend"
            add(model, plain if kinds[model] == 1 else app.label, app.path, files)

    code_parts = list(parts)
    services = [g for g in found.root.children if g.kind in MODELS]
    outside: dict[str, Part] = {}
    for group in services[: max(2, MAX_PARTS - len(parts))]:
        add(OUTSIDE.get(group.label, MODELS[group.kind]), group.label, "", [])
        outside[group.id] = parts[-1]

    place = {file.id: part for part in code_parts for file in part.files}
    counts: Counter[tuple[str, str, bool]] = Counter()
    sure: dict[tuple[str, str, bool], float] = {}
    for link in found.links:
        a, b = place.get(link.source), place.get(link.target)
        if a and b and a is not b:
            key = (a.key, b.key, link.type == "REQUESTS")
            counts[key] += link.count
            sure[key] = max(sure.get(key, 0), link.confidence)
    by_key = {part.key: part for part in parts}
    links = [
        PartLink(
            a, b,
            "sends requests to" if asks else VERBS[by_key[b].model] if by_key[b].model != "page"
            else "uses",
            n, sure[(a, b, asks)] >= 0.75,
        )
        for (a, b, asks), n in counts.items()
        # Shared code between a page and its server says less than the requests do.
        if asks or not counts.get((a, b, True))
    ]  # fmt: skip
    for group_id, part in outside.items():
        users: Counter[str] = Counter()
        part.used_in = sorted(
            (
                found.files[i]
                for i in {u.file for u in found.uses if u.service == group_id}
                if i in place
            ),
            key=lambda f: f.path,
        )
        for use in found.uses:
            if use.service != group_id:
                continue
            owner = place.get(use.file)
            if owner is None and use.owner:
                path = use.owner.removeprefix("app:")
                owner = next((p for p in reversed(code_parts) if p.path == path), None)
            if owner:
                users[owner.key] += 1
        links += [PartLink(a, part.key, VERBS[part.model], n, True) for a, n in users.items()]
        servers = [p for p in code_parts if p.model == "server"]
        if not users and servers:  # only listed for deployment, so its user is a guess
            links.append(PartLink(servers[0].key, part.key, VERBS[part.model], 0, False))
    # Requests whose address is put together in a helper are not found, so this is a guess.
    pages = [p for p in code_parts if p.model == "page"]
    servers = [p for p in code_parts if p.model == "server" and any(f.route for f in p.files)]
    asked = {link.target for link in links}
    if len(apps) > 1 and pages and servers and not asked & {p.key for p in servers}:
        links.append(PartLink(pages[0].key, servers[0].key, "sends requests to", 0, False))
    # Loose scripts at the top of a repository are not a part of what runs.
    linked = {key for link in links for key in (link.source, link.target)}
    parts = [p for p in parts if p.path or p.key in linked or not p.files or len(code_parts) < 3]
    links.sort(key=lambda link: (link.source, -link.count, link.target))
    return System(parts, links, _first(found, code_parts))


def _first(found: ArchitectureMap, parts: list[Part], most: int = 6) -> list:
    """Files that tie others together. One that is only used, such as a set of icons, does not."""
    uses: dict[uuid.UUID, set] = defaultdict(set)
    used: dict[uuid.UUID, set] = defaultdict(set)
    code = {file.id for part in parts for file in part.files}
    for link in found.links:
        if link.source in code and link.target in code:
            uses[link.source].add(link.target)
            used[link.target].add(link.source)
    chosen = []
    for part in parts:
        ranked = sorted(
            (f for f in part.files if uses[f.id]),
            key=lambda f: (-(2 * len(uses[f.id]) + min(len(used[f.id]), 10)), f.path),
        )
        share = max(1, round(most * len(part.files) / max(1, len(code))))
        chosen += [(f, len(uses[f.id]), len(used[f.id])) for f in ranked[: min(3, share)]]
    return chosen[:most]
