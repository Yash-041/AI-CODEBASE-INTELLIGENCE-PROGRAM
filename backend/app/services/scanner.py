"""Builds the file manifest for one pinned commit.

GitHub's tree listing says which files exist, so limits apply before anything is downloaded.
The archive supplies their contents. It is read as a stream and never unpacked to disk, and
repository code is never executed.
"""

import gzip
import hashlib
import io
import tarfile
import tempfile
import tokenize
import zlib
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from app.config import Settings
from app.errors import AppError, TransientError
from app.parsers import PARSER_VERSION, PARSERS
from app.parsers.model import ParsedFile
from app.services import rules
from app.services.github import GitHubClient, TreeEntry
from app.services.redact import redact

SCANNER_VERSION = "2"
FACTS = ("symbols", "imports", "exports", "calls", "routes")
LFS_HEADER = b"version https://git-lfs.github.com/spec/"

# progress(stage, done, total); raises to stop the scan
Progress = Callable[[str, int, int], None]
# sink(entry, redacted text, parsed facts); called once per entry, in no particular order
Sink = Callable[["ManifestEntry", str | None, ParsedFile | None], None]


@dataclass
class ManifestEntry:
    path: str
    status: str
    size: int
    skip_reason: str | None = None
    language: str | None = None
    is_dir: bool = False
    file_count: int = 1
    line_count: int | None = None
    blob_sha: str | None = None
    content_hash: str | None = None
    parse_status: str | None = None
    parse_error: str | None = None
    redactions: int = 0

    def skip(self, reason: str) -> None:
        self.status, self.skip_reason = "skipped", reason


@dataclass
class Manifest:
    entries: list[ManifestEntry]
    summary: dict
    warnings: list[str] = field(default_factory=list)


def plan(tree: list[TreeEntry], settings: Settings) -> list[ManifestEntry]:
    """Classify every path, and reject repositories that are over the limits."""
    extra = frozenset(settings.extra_ignored_dirs)
    entries: list[ManifestEntry] = []
    ignored: dict[str, ManifestEntry] = {}

    for item in tree:
        if directory := rules.ignored_directory(item.path, extra):
            group = ignored.get(directory)
            if group is None:
                group = ignored[directory] = ManifestEntry(
                    directory, "skipped", 0, "ignored_directory", is_dir=True, file_count=0
                )
            group.file_count += 1
            group.size += item.size
            continue

        entry = ManifestEntry(item.path, "included", item.size, blob_sha=item.sha)
        if item.type == "commit":
            entry.is_dir = True
            entry.skip("submodule")
        elif item.mode == "120000":
            entry.skip("symlink")
        else:
            decision = rules.classify(item.path, item.size, settings.max_file_bytes)
            entry.status, entry.skip_reason = decision.status, decision.reason
            entry.language = rules.detect_language(item.path)
        entries.append(entry)

    if len(entries) > settings.max_files:
        raise AppError(
            422,
            "repository_too_large",
            f"This repository has {len(entries):,} files; the limit is {settings.max_files:,}.",
        )
    included_bytes = sum(e.size for e in entries if e.status == "included")
    if included_bytes > settings.max_repo_bytes:
        raise AppError(
            422,
            "repository_too_large",
            f"This repository has {included_bytes // 1_000_000} MB of source; "
            f"the limit is {settings.max_repo_bytes // 1_000_000} MB.",
        )
    return sorted([*entries, *ignored.values()], key=lambda e: e.path)


def _decode(data: bytes, language: str | None) -> str:
    encoding = "utf-8-sig"
    if language == "Python":
        try:
            encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
        except SyntaxError:
            pass
    text = data.decode(encoding, errors="replace").replace("\0", "\ufffd")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _read_content(
    entry: ManifestEntry, data: bytes, counts: Counter
) -> tuple[str | None, ParsedFile | None]:
    if data.startswith(LFS_HEADER):
        entry.skip("lfs_pointer")
    elif b"\0" in data[:8192]:
        entry.skip("binary")
    else:
        entry.content_hash = hashlib.sha256(data).hexdigest()
        entry.line_count = len(data.splitlines())
        # Everything after this line sees only the redacted text.
        text, entry.redactions = redact(_decode(data, entry.language))
        parser = PARSERS.get(entry.language or "")
        if parser is None:
            return text, None
        parsed = parser(text, entry.path)
        if parsed.error is None:
            entry.parse_status = "parsed"
        else:
            entry.parse_status = "partial" if parsed.partial else "failed"
        entry.parse_error = parsed.error
        for kind in FACTS:
            counts[kind] += len(getattr(parsed, kind))
        return text, parsed
    return None, None


def _too_large_unpacked() -> AppError:
    return AppError(422, "repository_too_large", "The repository is too large once unpacked.")


def _read_archive(
    archive,
    wanted: dict[str, ManifestEntry],
    settings: Settings,
    progress: Progress,
    sink: Sink,
    counts: Counter,
) -> None:
    pending = dict(wanted)
    total, unpacked = len(wanted), 0
    try:
        # tarfile alone can accept a truncated stream; gzip checks length and checksum.
        with gzip.GzipFile(fileobj=archive) as raw, tarfile.open(fileobj=raw, mode="r|") as tar:
            for count, member in enumerate(tar):
                if count % 20 == 0:
                    progress("reading", total - len(pending), total)
                unpacked += member.size
                if unpacked > settings.max_unpacked_bytes:
                    raise _too_large_unpacked()
                # Paths look like "repo-<sha>/src/app.py".
                path = member.name.partition("/")[2]
                if not member.isfile() or path not in pending:
                    continue
                entry = pending.pop(path)
                if member.size > settings.max_file_bytes:
                    entry.skip("too_large")
                    sink(entry, None, None)
                    continue
                source = tar.extractfile(member)
                data = source.read() if source else b""
                sink(entry, *_read_content(entry, data, counts))
            while chunk := raw.read(1 << 20):
                unpacked += len(chunk)
                if unpacked > settings.max_unpacked_bytes:
                    raise _too_large_unpacked()
    except tarfile.TarError, EOFError, OSError, zlib.error:
        raise TransientError(
            502, "archive_corrupt", "The archive received from GitHub was incomplete."
        ) from None
    # .gitattributes "export-ignore" removes files from archives, so be open about the gap.
    for entry in pending.values():
        entry.skip("not_in_archive")
        sink(entry, None, None)


def summarize(entries: list[ManifestEntry], counts: Counter) -> dict:
    by_status: Counter[str] = Counter()
    reasons: Counter[str] = Counter()
    languages: dict[str, dict[str, int]] = {}
    for entry in entries:
        by_status[entry.status] += entry.file_count
        if entry.status == "skipped":
            reasons[entry.skip_reason or "unknown"] += entry.file_count
        elif entry.status == "included" and entry.language:
            stats = languages.setdefault(entry.language, {"files": 0, "bytes": 0, "lines": 0})
            stats["files"] += 1
            stats["bytes"] += entry.size
            stats["lines"] += entry.line_count or 0
    return {
        "files_discovered": sum(by_status.values()),
        "files_included": by_status["included"],
        "files_metadata": by_status["metadata"],
        "files_skipped": by_status["skipped"],
        "bytes_included": sum(e.size for e in entries if e.status == "included"),
        "skip_reasons": dict(reasons.most_common()),
        "languages": [
            {"name": name, **stats, "parsed": name in PARSERS}
            for name, stats in sorted(languages.items(), key=lambda kv: (-kv[1]["bytes"], kv[0]))
        ],
        "parser_version": PARSER_VERSION,
        "files_parsed": sum(e.parse_status == "parsed" for e in entries),
        "files_partial": sum(e.parse_status == "partial" for e in entries),
        "files_failed": sum(e.parse_status == "failed" for e in entries),
        "redactions": sum(e.redactions for e in entries),
        **{kind: counts[kind] for kind in FACTS},
        "manifests": [
            e.path for e in entries if e.status == "included" and rules.is_manifest(e.path)
        ],
    }


def build_warnings(entries: list[ManifestEntry], settings: Settings) -> list[str]:
    counts = Counter(e.skip_reason for e in entries if e.status == "skipped")
    limit_kb = settings.max_file_bytes // 1000
    messages = {
        "too_large": f"file(s) over the {limit_kb:,} KB limit were not read.",
        "sensitive": "file(s) that may contain secrets were not read.",
        "submodule": "Git submodule(s) were not followed.",
        "lfs_pointer": "file(s) stored in Git LFS were not read.",
        "not_in_archive": "file(s) are missing from GitHub's archive and could not be read.",
    }
    result = [f"{counts[reason]} {text}" for reason, text in messages.items() if counts[reason]]
    if failed := sum(e.parse_status == "failed" for e in entries):
        result.append(f"{failed} source file(s) could not be parsed. Their text is still shown.")
    if partial := sum(e.parse_status == "partial" for e in entries):
        result.append(f"{partial} source file(s) were only partly understood.")
    if hidden := sum(e.redactions for e in entries):
        result.append(f"{hidden} value(s) that look like credentials were hidden in source text.")
    return result


def scan(
    github: GitHubClient,
    owner: str,
    name: str,
    sha: str,
    settings: Settings,
    progress: Progress,
    sink: Sink,
) -> Manifest:
    progress("listing", 0, 0)
    entries = plan(github.get_tree(owner, name, sha), settings)
    wanted = {e.path: e for e in entries if e.status == "included"}

    counts: Counter = Counter()
    for entry in entries:
        if entry.status != "included":
            sink(entry, None, None)

    if wanted:
        progress("downloading", 0, len(wanted))
        with tempfile.TemporaryFile() as archive:
            github.download_archive(
                owner, name, sha, archive, lambda: progress("downloading", 0, len(wanted))
            )
            archive.seek(0)
            _read_archive(archive, wanted, settings, progress, sink, counts)

    progress("saving", len(wanted), len(wanted))
    return Manifest(entries, summarize(entries, counts), build_warnings(entries, settings))
