"""Decides, from path and size alone, how each file is treated."""

from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import PurePosixPath

IGNORED_DIRS = {
    ".git", "node_modules", "bower_components", ".venv", "venv", "__pycache__", "site-packages",
    ".tox", ".nox", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".cache", "dist", "build",
    "coverage", ".next", ".nuxt", ".svelte-kit", ".turbo", ".parcel-cache", "vendor",
}  # fmt: skip

SENSITIVE = (
    ".env", ".env.*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".npmrc", ".pypirc", ".netrc", ".htpasswd",
    "credentials.json", "secrets.json", "secrets.yml", "secrets.yaml",
)  # fmt: skip
SENSITIVE_EXCEPTIONS = {".env.example", ".env.sample", ".env.template", ".env.dist"}

GENERATED = (
    "*.min.js",
    "*.min.css",
    "*.min.mjs",
    "*.map",
    "*.bundle.js",
    "*_pb2.py",
    "*_pb2_grpc.py",
)

BINARY_EXTENSIONS = set(
    "png jpg jpeg gif bmp ico webp avif tiff psd pdf zip gz tgz bz2 xz 7z rar tar jar war "
    "exe dll so dylib a o obj lib bin class pyc pyo whl egg woff woff2 ttf otf eot mp3 mp4 "
    "wav ogg flac avi mov mkv webm sqlite sqlite3 db parquet npy npz pkl onnx pt h5 wasm "
    "doc docx xls xlsx ppt pptx".split()
)

# Kept as dependency metadata, never analysed as source.
LOCKFILES = {
    "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock",
    "bun.lockb", "poetry.lock", "uv.lock", "pipfile.lock", "pdm.lock", "cargo.lock", "go.sum",
    "composer.lock", "gemfile.lock",
}  # fmt: skip

MANIFESTS = {
    "package.json", "pyproject.toml", "requirements.txt", "setup.py", "setup.cfg", "pipfile",
    "manage.py", "tsconfig.json", "pnpm-workspace.yaml", "lerna.json", "nx.json", "turbo.json",
    "dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml",
    "go.mod", "cargo.toml", "pom.xml", "build.gradle", "composer.json", "gemfile", "alembic.ini",
}  # fmt: skip
MANIFEST_PATTERNS = ("vite.config.*", "next.config.*", "requirements*.txt")

LANGUAGE_BY_NAME = {"dockerfile": "Dockerfile", "makefile": "Makefile", "gemfile": "Ruby"}
LANGUAGE_BY_EXTENSION = {
    "py": "Python", "pyi": "Python", "ipynb": "Jupyter Notebook",
    "js": "JavaScript", "jsx": "JavaScript", "mjs": "JavaScript", "cjs": "JavaScript",
    "ts": "TypeScript", "tsx": "TypeScript", "mts": "TypeScript", "cts": "TypeScript",
    "java": "Java", "kt": "Kotlin", "kts": "Kotlin", "scala": "Scala", "go": "Go", "rs": "Rust",
    "c": "C", "h": "C", "cc": "C++", "cpp": "C++", "cxx": "C++", "hpp": "C++", "cs": "C#",
    "php": "PHP", "rb": "Ruby", "swift": "Swift", "dart": "Dart", "lua": "Lua", "r": "R",
    "ex": "Elixir", "exs": "Elixir", "vue": "Vue", "svelte": "Svelte", "html": "HTML",
    "htm": "HTML", "css": "CSS", "scss": "SCSS", "sass": "Sass", "less": "Less", "sql": "SQL",
    "sh": "Shell", "bash": "Shell", "ps1": "PowerShell", "bat": "Batch", "json": "JSON",
    "yml": "YAML", "yaml": "YAML", "toml": "TOML", "xml": "XML", "md": "Markdown",
    "mdx": "Markdown", "rst": "reStructuredText", "graphql": "GraphQL", "gql": "GraphQL",
    "proto": "Protocol Buffers", "tf": "Terraform",
}  # fmt: skip

# Languages the parser stage will understand.
PARSER_LANGUAGES = {"Python", "JavaScript", "TypeScript"}


@dataclass(frozen=True)
class Decision:
    status: str  # included | metadata | skipped
    reason: str | None = None


def _matches(name: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatchcase(name, pattern) for pattern in patterns)


def ignored_directory(path: str, extra: frozenset[str] = frozenset()) -> str | None:
    """The outermost ignored directory containing this path, if any."""
    parts = path.split("/")
    for i, part in enumerate(parts[:-1]):
        if part.lower() in IGNORED_DIRS or part in extra:
            return "/".join(parts[: i + 1])
    return None


def classify(path: str, size: int, max_file_bytes: int) -> Decision:
    name = PurePosixPath(path).name.lower()
    if _matches(name, SENSITIVE) and name not in SENSITIVE_EXCEPTIONS:
        return Decision("skipped", "sensitive")
    if name in LOCKFILES:
        return Decision("metadata", "lockfile")
    if _matches(name, GENERATED):
        return Decision("skipped", "generated")
    if name.rpartition(".")[2] in BINARY_EXTENSIONS and "." in name:
        return Decision("skipped", "binary")
    if size > max_file_bytes:
        return Decision("skipped", "too_large")
    return Decision("included")


def detect_language(path: str) -> str | None:
    name = PurePosixPath(path).name.lower()
    if name in LANGUAGE_BY_NAME:
        return LANGUAGE_BY_NAME[name]
    return LANGUAGE_BY_EXTENSION.get(name.rpartition(".")[2]) if "." in name else None


def is_manifest(path: str) -> bool:
    name = PurePosixPath(path).name.lower()
    return name in MANIFESTS or _matches(name, MANIFEST_PATTERNS)
