"""Finds the file an import refers to."""

import json
import posixpath
import re
import sys
from dataclasses import dataclass

from app.graph.index import Index, SourceFile

SCRIPT_EXTENSIONS = (".ts", ".tsx", ".d.ts", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".json")
# TypeScript sources are imported by the name of the file they compile to.
COMPILED = {".js": (".ts", ".tsx"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}
NODE_MODULES = set(
    "assert async_hooks buffer child_process cluster console crypto dgram dns domain events fs "
    "http http2 https inspector module net os path perf_hooks process punycode querystring "
    "readline repl stream string_decoder sys timers tls tty url util v8 vm wasi worker_threads "
    "zlib".split()
)
JSON_NOISE = re.compile(r'("(?:\\.|[^"\\\n])*")|//[^\n]*|/\*.*?\*/', re.DOTALL)
TRAILING_COMMA = re.compile(r",(?=\s*[}\]])")


@dataclass(frozen=True)
class Package:
    """A folder of Python files without its own __init__.py."""

    path: str


@dataclass(frozen=True)
class External:
    """Something outside the repository."""

    name: str
    group: str  # stdlib | package | builtin


@dataclass(frozen=True)
class Found:
    target: SourceFile | Package | External
    confidence: float
    rule: str


def join(*parts: str) -> str:
    path = posixpath.normpath(posixpath.join(*parts))
    return "" if path == "." else path


def _read_json(text: str) -> dict:
    """JSON with comments and trailing commas, as tsconfig files allow."""
    clean = TRAILING_COMMA.sub("", JSON_NOISE.sub(lambda m: m[1] or "", text))
    try:
        data = json.loads(clean)
    except ValueError, RecursionError:
        return {}
    return data if isinstance(data, dict) else {}


class ModuleFinder:
    def __init__(self, index: Index):
        self.files = index.files
        self.python_dirs: set[str] = set()
        self.by_module_tail: dict[str, list[str]] = {}
        for path, file in self.files.items():
            if file.language != "Python":
                continue
            folder = file.directory
            while folder not in self.python_dirs:
                self.python_dirs.add(folder)
                if not folder:
                    break
                folder = folder.rpartition("/")[0]
            name = path.removesuffix(".py").removesuffix(".pyi").removesuffix("/__init__")
            self.by_module_tail.setdefault(name.rpartition("/")[2], []).append(path)
        self._read_configs(index.configs)
        self.cache: dict[tuple, Found | None] = {}

    # ---- Python

    def python(self, importer: SourceFile, module: str, level: int) -> Found | None:
        key = (importer.directory, module, level)
        if key not in self.cache:
            self.cache[key] = self._python(importer, module, level)
        return self.cache[key]

    def submodule(self, package: SourceFile | Package, name: str) -> SourceFile | Package | None:
        if isinstance(package, Package):
            folder = package.path
        elif package.path.endswith(("/__init__.py", "/__init__.pyi")):
            folder = package.directory
        else:
            return None
        return self._python_path(join(folder, name))

    def _python_path(self, base: str) -> SourceFile | Package | None:
        for candidate in (f"{base}/__init__.py", f"{base}.py", f"{base}.pyi"):
            if file := self.files.get(candidate):
                return file
        return Package(base) if base in self.python_dirs else None

    def _python(self, importer: SourceFile, module: str, level: int) -> Found | None:
        relative = module.replace(".", "/")
        if level:
            folder = importer.directory
            for _ in range(level - 1):
                if not folder:
                    return None
                folder = folder.rpartition("/")[0]
            found = self._python_path(join(folder, relative)) if relative else None
            if not relative:
                found = self.files.get(join(folder, "__init__.py")) or Package(folder)
            return Found(found, 1.0, "relative_import") if found else None

        top = module.partition(".")[0]
        standard = Found(External(top, "stdlib"), 1.0, "standard_library")
        # A project may have its own `test` or `site` package, but a lone `json` is the real one.
        if top in sys.stdlib_module_names and "/" not in relative:
            return standard

        # The import root is normally the folder above the importer's top-level package.
        root = importer.directory
        while root and f"{root}/__init__.py" in self.files:
            root = root.rpartition("/")[0]
        package: Package | None = None
        while True:
            for base in (root, join(root, "src")):
                found = self._python_path(join(base, relative))
                if isinstance(found, SourceFile):
                    return Found(found, 0.95, "import_path")
                package = package or found
            if not root:
                break
            root = root.rpartition("/")[0]
        if top in sys.stdlib_module_names:
            return standard
        if package:
            return Found(package, 0.95, "import_path")

        # Fall back to the only file whose path ends the same way. One name is too little to go on.
        if "/" in relative:
            tails = (f"/{relative}.py", f"/{relative}/__init__.py")
            candidates = self.by_module_tail.get(relative.rpartition("/")[2], [])
            matches = [p for p in candidates if f"/{p}".endswith(tails)]
            if len(matches) == 1:
                return Found(self.files[matches[0]], 0.7, "unique_path_match")
        return Found(External(top, "package"), 0.9, "not_in_repository")

    # ---- JavaScript and TypeScript

    def _read_configs(self, configs: dict[str, str]) -> None:
        self.aliases: dict[str, list[tuple[str, list[str]]]] = {}  # folder -> (pattern, targets)
        self.base_urls: dict[str, list[str]] = {}
        self.workspaces: dict[str, tuple[str, dict]] = {}  # package name -> folder, manifest
        for path, text in sorted(configs.items()):
            folder, _, name = path.rpartition("/")
            data = _read_json(text)
            if name == "package.json":
                if isinstance(package := data.get("name"), str) and package:
                    self.workspaces.setdefault(package, (folder, data))
                continue
            options = data.get("compilerOptions")
            if not isinstance(options, dict):
                continue
            base = options.get("baseUrl")
            base_folder = join(folder, base) if isinstance(base, str) else folder
            if isinstance(base, str):
                self.base_urls.setdefault(folder, []).append(base_folder)
            paths = options.get("paths")
            for pattern, targets in paths.items() if isinstance(paths, dict) else ():
                if isinstance(targets, list):
                    found = [join(base_folder, t) for t in targets if isinstance(t, str)]
                    self.aliases.setdefault(folder, []).append((pattern, found))

    def script(self, importer: SourceFile, module: str) -> Found | None:
        key = (importer.directory, module)
        if key not in self.cache:
            self.cache[key] = self._script(importer, module.partition("?")[0])
        return self.cache[key]

    def _script_path(self, base: str) -> SourceFile | None:
        if file := self.files.get(base):
            return file
        for extension in SCRIPT_EXTENSIONS:
            if file := self.files.get(base + extension):
                return file
        stem, extension = posixpath.splitext(base)
        for source in COMPILED.get(extension, ()):
            if file := self.files.get(stem + source):
                return file
        for extension in SCRIPT_EXTENSIONS:
            if file := self.files.get(join(base, f"index{extension}")):
                return file
        return None

    def _script(self, importer: SourceFile, module: str) -> Found | None:
        if module.startswith("."):
            base = join(importer.directory, module)
            if base.startswith(".."):
                return None
            file = self._script_path(base) or self._package_entry(base)
            return Found(file, 1.0, "relative_import") if file else None

        folder = importer.directory
        while True:
            for pattern, targets in self.aliases.get(folder, ()):
                start, star, end = pattern.partition("*")
                if star:
                    if len(module) < len(start) + len(end) or not (
                        module.startswith(start) and module.endswith(end)
                    ):
                        continue
                    middle = module[len(start) : len(module) - len(end)]
                elif module != pattern:
                    continue
                else:
                    middle = ""
                for target in targets:
                    if file := self._script_path(join(target.replace("*", middle))):
                        return Found(file, 0.95, "path_alias")
            for base_url in self.base_urls.get(folder, ()):
                if file := self._script_path(join(base_url, module)):
                    return Found(file, 0.95, "base_url")
            if not folder:
                break
            folder = folder.rpartition("/")[0]

        if module.startswith("node:") or module.partition("/")[0] in NODE_MODULES:
            return Found(External(module.removeprefix("node:"), "stdlib"), 1.0, "standard_library")
        parts = module.split("/")
        size = 2 if module.startswith("@") else 1
        package, rest = "/".join(parts[:size]), "/".join(parts[size:])
        if package in self.workspaces:
            folder, _ = self.workspaces[package]
            file = (
                self._script_path(join(folder, rest))
                or self._script_path(join(folder, "src", rest))
                if rest
                else self._package_entry(folder)
            )
            if file:
                return Found(file, 0.9, "workspace_package")
        return Found(External(package, "package"), 0.9, "not_in_repository")

    def _package_entry(self, folder: str) -> SourceFile | None:
        manifest = next((m for f, m in self.workspaces.values() if f == folder), {})
        # Prefer source over build output, which is usually not in the repository.
        named = [manifest.get(key) for key in ("source", "module", "main", "types")]
        for name in ["src/index", "index", *(n for n in named if isinstance(n, str))]:
            if file := self._script_path(join(folder, name)):
                return file
        return None
