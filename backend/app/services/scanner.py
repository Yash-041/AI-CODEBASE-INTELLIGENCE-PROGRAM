"""Builds the file manifest for one pinned commit.

GitHub's tree listing says which files exist, so limits apply before anything is downloaded.
The archive supplies their contents. It is read as a stream and never unpacked to disk, and
repository code is never executed.
"""

import gzip
import hashlib
import tarfile
import tempfile
import zlib
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from app.config import Settings
from app.errors import AppError, TransientError
from app.services import rules
from app.services.github import GitHubClient, TreeEntry

SCANNER_VERSION = "1"
LFS_HEADER = b"version https://git-lfs.github.com/spec/"

# progress(stage, done, total); raises to stop the scan
Progress = Callable[[str, int, int], None]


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


def _read_content(entry: ManifestEntry, data: bytes) -> None:
    if data.startswith(LFS_HEADER):
        entry.skip("lfs_pointer")
    elif b"\0" in data[:8192]:
        entry.skip("binary")
    else:
        entry.content_hash = hashlib.sha256(data).hexdigest()
        entry.line_count = len(data.splitlines())


def _too_large_unpacked() -> AppError:
    return AppError(422, "repository_too_large", "The repository is too large once unpacked.")


def _read_archive(
    archive, wanted: dict[str, ManifestEntry], settings: Settings, progress: Progress
) -> None:
    pending = dict(wanted)
    total, unpacked = len(wanted), 0
    try:
        # tarfile alone can accept a truncated stream; gzip checks length and checksum.
        with gzip.GzipFile(fileobj=archive) as raw, tarfile.open(fileobj=raw, mode="r|") as tar:
            for count, member in enumerate(tar):
                if count % 200 == 0:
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
                    continue
                source = tar.extractfile(member)
                _read_content(entry, source.read() if source else b"")
            while chunk := raw.read(1 << 20):
                unpacked += len(chunk)
                if unpacked > settings.max_unpacked_bytes:
                    raise _too_large_unpacked()
    except (tarfile.TarError, EOFError, OSError, zlib.error):
        raise TransientError(
            502, "archive_corrupt", "The archive received from GitHub was incomplete."
        ) from None
    # .gitattributes "export-ignore" removes files from archives, so be open about the gap.
    for entry in pending.values():
        entry.skip("not_in_archive")


def summarize(entries: list[ManifestEntry]) -> dict:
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
            {"name": name, **stats, "parser_planned": name in rules.PARSER_LANGUAGES}
            for name, stats in sorted(languages.items(), key=lambda kv: (-kv[1]["bytes"], kv[0]))
        ],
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
    return [f"{counts[reason]} {text}" for reason, text in messages.items() if counts[reason]]


def scan(
    github: GitHubClient, owner: str, name: str, sha: str, settings: Settings, progress: Progress
) -> Manifest:
    progress("listing", 0, 0)
    entries = plan(github.get_tree(owner, name, sha), settings)
    wanted = {e.path: e for e in entries if e.status == "included"}

    if wanted:
        progress("downloading", 0, len(wanted))
        with tempfile.TemporaryFile() as archive:
            github.download_archive(
                owner, name, sha, archive, lambda: progress("downloading", 0, len(wanted))
            )
            archive.seek(0)
            _read_archive(archive, wanted, settings, progress)

    progress("saving", len(wanted), len(wanted))
    return Manifest(entries, summarize(entries), build_warnings(entries, settings))
