import httpx
import pytest

from app.config import Settings
from app.errors import AppError, TransientError
from app.services.scanner import scan
from tests.conftest import SHA


def run(github, **limits):
    settings = Settings(**limits)
    with github.client() as client:
        seen = []
        manifest = scan(
            client, "octo", "demo", SHA, settings, lambda *_: None, lambda *args: seen.append(args)
        )
    # Every entry reaches the database exactly once, in its final state.
    assert sorted(e.path for e, _, _ in seen) == [e.path for e in manifest.entries]
    assert all((text is not None) == (e.status == "included") for e, text, _ in seen)
    return manifest


def by_path(manifest):
    return {e.path: e for e in manifest.entries}


def test_manifest(github):
    manifest = run(github)
    files = by_path(manifest)
    assert list(files) == sorted(files)
    assert {p: (e.status, e.skip_reason) for p, e in files.items()} == {
        ".env": ("skipped", "sensitive"),
        "README.md": ("included", None),
        "package-lock.json": ("metadata", "lockfile"),
        "src/app.py": ("included", None),
        "src/data.txt": ("skipped", "binary"),
        "src/logo.png": ("skipped", "binary"),
        "web/index.ts": ("included", None),
        "web/node_modules": ("skipped", "ignored_directory"),
    }
    assert files["src/app.py"].line_count == 2
    assert len(files["src/app.py"].content_hash) == 64
    assert files[".env"].content_hash is None
    assert files["web/node_modules"].file_count == 2

    summary = manifest.summary
    assert summary["files_discovered"] == 9
    assert (summary["files_included"], summary["files_metadata"]) == (3, 1)
    assert summary["files_skipped"] == 5
    assert {lang["name"] for lang in summary["languages"]} == {"Markdown", "Python", "TypeScript"}
    assert run(github) == manifest


def test_special_entries_and_archive_gaps(github):
    github.extra_tree = [
        {"path": "lib/sub", "mode": "160000", "type": "commit", "sha": "b" * 40},
        {"path": "link.py", "mode": "120000", "type": "blob", "sha": "c" * 40, "size": 5},
        {"path": "src", "mode": "040000", "type": "tree", "sha": "d" * 40},
    ]
    github.files["big.py"] = b"version https://git-lfs.github.com/spec/v1\noid"
    github.not_archived = {"web/index.ts"}
    manifest = run(github)
    files = by_path(manifest)
    assert files["lib/sub"].skip_reason == "submodule"
    assert files["link.py"].skip_reason == "symlink"
    assert files["big.py"].skip_reason == "lfs_pointer"
    assert files["web/index.ts"].skip_reason == "not_in_archive"
    assert "src" not in files
    assert any("missing from GitHub's archive" in w for w in manifest.warnings)


@pytest.mark.parametrize("limits", [{"max_files": 3}, {"max_repo_bytes": 10}])
def test_limits_stop_before_download(github, limits):
    github.on_archive = lambda: pytest.fail("downloaded")
    with pytest.raises(AppError, match="limit") as error:
        run(github, **limits)
    assert error.value.code == "repository_too_large"


def test_unpacked_limit_and_truncated_tree(github):
    with pytest.raises(AppError) as error:
        run(github, max_unpacked_bytes=5)
    assert error.value.code == "repository_too_large"
    github.truncated = True
    with pytest.raises(AppError) as error:
        run(github)
    assert error.value.code == "repository_too_large"


def test_download_limit(github, monkeypatch):
    monkeypatch.setattr("app.services.github.get_settings", lambda: Settings(max_archive_bytes=10))
    with pytest.raises(AppError) as error:
        run(github)
    assert error.value.code == "repository_too_large"


@pytest.mark.parametrize("cut", [0, 20, -12])
def test_corrupt_archive_is_retryable(github, cut):
    github.archive_override = github.archive()[:cut]
    with pytest.raises(TransientError) as error:
        run(github)
    assert error.value.code == "archive_corrupt"


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (httpx.Response(403, headers={"x-ratelimit-remaining": "0"}), "github_rate_limited"),
        (httpx.Response(429, headers={"retry-after": "5"}), "github_rate_limited"),
        (httpx.Response(401), "github_token_invalid"),
        (httpx.Response(503), "github_unavailable"),
        (httpx.Response(404), "repository_not_accessible"),
    ],
)
def test_provider_errors(github, response, code):
    github.api_response = response
    with github.client() as client, pytest.raises(AppError) as error:
        client.get_repo("octo", "demo")
    assert error.value.code == code


def test_parsing_redaction_and_encodings(github):
    github.files = {
        "bad.py": b"def broken(:\n",
        "keys.py": b"API_KEY = 'abcd1234abcd'\r\ndef f(password='hunter2hunter2'): pass\r\n",
        "latin.py": b"# -*- coding: latin-1 -*-\ndef caf\xe9(): pass\n",
        "bom.py": b"\xef\xbb\xbfdef g(): pass\n",
    }
    stored = {}
    with github.client() as client:
        manifest = scan(
            client, "octo", "demo", SHA, Settings(), lambda *_: None,
            lambda entry, text, parsed: stored.update({entry.path: (entry, text, parsed)}),
        )  # fmt: skip
    entry, _, parsed = stored["bad.py"]
    assert entry.parse_status == "failed" and entry.parse_error.startswith("line 1:")
    entry, text, parsed = stored["keys.py"]
    assert entry.redactions == 2
    assert "hunter2" not in text + parsed.symbols[0].signature and "\r" not in text
    assert parsed.symbols[0].start_line == 2
    assert stored["latin.py"][2].symbols[0].name == "café"
    assert stored["bom.py"][2].symbols[0].name == "g"
    assert (manifest.summary["files_parsed"], manifest.summary["files_failed"]) == (3, 1)
    assert manifest.summary["symbols"] == 3
    assert len(manifest.warnings) == 2
