"""Combines the prefixes of nested routers into full URL paths."""

import re
from collections import defaultdict
from dataclasses import dataclass

from app.graph.index import Index, SourceFile
from app.graph.modules import Package
from app.graph.resolve import Link, Resolver, Variable

MAX_PATHS = 10
MAX_NESTING = 10
ALWAYS_COMPLETE = {"nestjs", "nextjs"}

RouterKey = tuple[str, str]  # file path, variable


@dataclass(frozen=True)
class Prefix:
    text: str
    # Where each router was mounted, outermost first.
    via: tuple[tuple[str, int], ...] = ()
    complete: bool = True


def _slashes(path: str) -> str:
    return re.sub(r"/{2,}", "/", path)


class RoutePaths:
    def __init__(self, index: Index, resolver: Resolver):
        self.files = index.files
        self.resolver = resolver
        self.parents: dict[RouterKey, list[tuple[RouterKey, str, bool, int]]] = defaultdict(list)
        for file in index.files.values():
            for mount in file.facts.get("mounts", ()):
                self._add_mount(file, mount)

    def _add_mount(self, file: SourceFile, mount: dict) -> None:
        child = self._child(file, mount["target"])
        if child is None:
            return
        prefix, complete = mount["prefix"], True
        if prefix is None:
            name = mount["prefix_name"] or ""
            prefix = self.resolver.text_value(file, name)
            if prefix is None:
                prefix, complete = "{" + name + "}", False
        self.parents[child].append(((file.path, mount["router"]), prefix, complete, mount["line"]))

    def _child(self, file: SourceFile, target: str) -> RouterKey | None:
        if target in file.facts.get("routers", {}):
            return file.path, target
        if "urlpatterns" in (r for r in file.facts.get("routers", {})) or file.path.endswith(
            "urls.py"
        ):
            found = self.resolver.finder.python(file, target, 0)
            if found and isinstance(found.target, SourceFile):
                return found.target.path, "urlpatterns"
        link = self.resolver.resolve(file, None, target)
        if not isinstance(link, Link) or isinstance(link.entity, Package):
            return None
        entity = link.entity
        if isinstance(entity, SourceFile):  # module.exports = router
            whole = self.resolver.exported(entity, "module.exports") or self.resolver.exported(
                entity, "default"
            )
            entity = whole.entity if whole else None
        if isinstance(entity, Variable) and entity.name in entity.file.facts.get("routers", {}):
            return entity.file.path, entity.name
        return None

    def _before(self, key: RouterKey, seen: tuple[RouterKey, ...]) -> list[Prefix]:
        """Everything that comes before a router's own prefix."""
        mounts = self.parents.get(key)
        if not mounts or len(seen) > MAX_NESTING:
            router = self.files[key[0]].facts.get("routers", {}).get(key[1], {})
            # An urls file with nothing but includes has no routes, so its framework is not stored.
            django = key[1] == "urlpatterns" or router.get("framework") == "django"
            # Django has no root object; an urls file nobody includes is taken as the root.
            root = router.get("root", False) or django
            return [Prefix("", (), root)]
        result = []
        for parent, prefix, complete, line in mounts:
            if parent in seen:
                continue
            own = (
                self.files[parent[0]].facts.get("routers", {}).get(parent[1], {}).get("prefix", "")
            )
            for outer in self._before(parent, (*seen, key)):
                result.append(
                    Prefix(
                        f"{outer.text}{own}{prefix}",
                        (*outer.via, (parent[0], line)),
                        outer.complete and complete,
                    )
                )
        return result[:MAX_PATHS]

    def full_paths(self, file: SourceFile, route) -> list[dict]:
        """Every URL a route is reachable at. `complete` is False when part of it is unknown."""
        if route.path is None:
            return []
        own = f"{route.prefix}{route.path}"
        if route.framework in ALWAYS_COMPLETE:
            prefixes = [Prefix("")]
        elif route.framework is None or route.router is None:
            prefixes = [Prefix("", (), False)]
        else:
            # Routers mounted only on each other have no known outer path.
            before = self._before((file.path, route.router), ())
            prefixes = before or [Prefix("", (), False)]
        return [
            {
                "path": _slashes("/" + p.text + own)
                if p.complete or p.text
                else _slashes(own) or "/",
                "complete": p.complete,
                "via": [{"file": path, "line": line} for path, line in p.via],
            }
            for p in prefixes
        ]
