"""Read-only client for public GitHub repositories."""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import IO
from urllib.parse import quote

import httpx

from app.config import get_settings
from app.errors import AppError, TransientError

API = "https://api.github.com"
ARCHIVE = "https://codeload.github.com"
SHA = re.compile(r"[0-9a-f]{40}\Z")
MAX_BRANCH_PAGES = 5


@dataclass(frozen=True)
class RepoInfo:
    id: int
    owner: str
    name: str
    default_branch: str
    description: str | None


@dataclass(frozen=True)
class TreeEntry:
    path: str
    mode: str
    type: str  # blob | commit (submodule); directories are dropped
    sha: str
    size: int


def _no_access() -> AppError:
    return AppError(
        404,
        "repository_not_accessible",
        "This repository was not found, or it is private. Private repositories need GitHub "
        "authorization, which is not available yet.",
    )


class GitHubClient:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        self._http = httpx.Client(
            transport=transport,
            timeout=httpx.Timeout(30, connect=10),
            headers={"User-Agent": "codebase-intelligence"},
            follow_redirects=True,  # renamed repositories answer with a redirect
        )
        token = get_settings().github_token.get_secret_value()
        self._auth = {"Authorization": f"Bearer {token}"} if token else {}

    def __enter__(self) -> "GitHubClient":
        return self

    def __exit__(self, *_: object) -> None:
        self._http.close()

    def _get(
        self, path: str, accept: str = "application/vnd.github+json", **params
    ) -> httpx.Response:
        try:
            response = self._http.get(
                API + path,
                params=params,
                headers={"Accept": accept, "X-GitHub-Api-Version": "2022-11-28", **self._auth},
            )
        except httpx.HTTPError:
            raise TransientError(
                502, "github_unreachable", "Could not reach GitHub. Try again shortly."
            ) from None
        self._check(response)
        return response

    @staticmethod
    def _check(response: httpx.Response) -> None:
        status, headers = response.status_code, response.headers
        limited = headers.get("x-ratelimit-remaining") == "0" or "retry-after" in headers
        if status == 429 or (status == 403 and limited):
            if headers.get("retry-after", "").isdigit():
                wait = int(headers["retry-after"])
            else:
                reset = headers.get("x-ratelimit-reset", "")
                wait = int(reset) - int(time.time()) if reset.isdigit() else 60
            wait = max(wait, 1)
            raise AppError(
                429,
                "github_rate_limited",
                f"GitHub's request limit is used up. Try again in about {wait // 60 + 1} min, "
                "or set GITHUB_TOKEN on the server for a higher limit.",
                retry_after=wait,
            )
        if status == 401:
            raise AppError(
                502, "github_token_invalid", "The server's GITHUB_TOKEN was rejected by GitHub."
            )
        if status >= 500:
            raise TransientError(502, "github_unavailable", "GitHub is having problems. Try again.")

    def get_repo(self, owner: str, name: str) -> RepoInfo:
        response = self._get(f"/repos/{owner}/{name}")
        if response.status_code in (403, 404, 451):
            raise _no_access()
        self._expect_ok(response)
        data = response.json()
        # The server's token may see private repositories its users have no right to read.
        if data.get("private"):
            raise _no_access()
        return RepoInfo(
            id=data["id"],
            owner=data["owner"]["login"],
            name=data["name"],
            default_branch=data["default_branch"],
            description=data.get("description"),
        )

    def list_branches(self, owner: str, name: str) -> tuple[list[str], bool]:
        """Branch names, and whether the list was cut short."""
        names: list[str] = []
        for page in range(1, MAX_BRANCH_PAGES + 1):
            response = self._get(f"/repos/{owner}/{name}/branches", per_page=100, page=page)
            if response.status_code == 404:
                raise _no_access()
            self._expect_ok(response)
            batch = response.json()
            names += [branch["name"] for branch in batch]
            if len(batch) < 100:
                return names, False
        return names, True

    def resolve_ref(self, owner: str, name: str, ref: str) -> str:
        response = self._get(
            f"/repos/{owner}/{name}/commits/{quote(ref, safe='')}",
            accept="application/vnd.github.sha",
        )
        if response.status_code == 409:
            raise AppError(422, "empty_repository", "This repository has no commits yet.")
        if response.status_code in (404, 422):
            raise AppError(
                422, "ref_not_found", f"No branch, tag or commit named “{ref}” was found."
            )
        self._expect_ok(response)
        sha = response.text.strip()
        if not SHA.match(sha):
            raise TransientError(502, "github_unexpected", "GitHub sent an unexpected response.")
        return sha

    def get_tree(self, owner: str, name: str, sha: str) -> list[TreeEntry]:
        response = self._get(f"/repos/{owner}/{name}/git/trees/{sha}", recursive="1")
        if response.status_code == 404:
            raise _no_access()
        self._expect_ok(response)
        data = response.json()
        if data.get("truncated"):
            raise AppError(
                422,
                "repository_too_large",
                "This repository has more files than GitHub can list in one request, "
                "so a complete scan is not possible.",
            )
        return [
            TreeEntry(e["path"], e["mode"], e["type"], e["sha"], e.get("size", 0))
            for e in data["tree"]
            if e["type"] != "tree"
        ]

    def download_archive(
        self, owner: str, name: str, sha: str, out: IO[bytes], on_chunk: Callable[[], None]
    ) -> None:
        """Stream the tarball for one commit, enforcing the size limit as bytes arrive."""
        limit = get_settings().max_archive_bytes
        received = 0
        try:
            with self._http.stream("GET", f"{ARCHIVE}/{owner}/{name}/tar.gz/{sha}") as response:
                self._check(response)
                if response.status_code == 404:
                    raise _no_access()
                self._expect_ok(response)
                for chunk in response.iter_raw(1 << 20):
                    received += len(chunk)
                    if received > limit:
                        raise AppError(
                            422,
                            "repository_too_large",
                            f"The repository download is over the {limit // 1_000_000} MB limit.",
                        )
                    out.write(chunk)
                    on_chunk()
        except httpx.HTTPError:
            raise TransientError(
                502, "github_download_failed", "The download from GitHub was interrupted."
            ) from None

    @staticmethod
    def _expect_ok(response: httpx.Response) -> None:
        if response.status_code != 200:
            raise AppError(
                502, "github_unexpected", f"GitHub answered with status {response.status_code}."
            )
