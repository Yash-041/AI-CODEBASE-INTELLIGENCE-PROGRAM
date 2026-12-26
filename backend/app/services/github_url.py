import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

from app.errors import AppError

OWNER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})\Z")
NAME = re.compile(r"[A-Za-z0-9._-]{1,100}\Z")


@dataclass(frozen=True)
class RepoUrl:
    owner: str
    name: str
    # Text after /tree/. May be "branch" or "branch/some/folder"; only GitHub can tell.
    tree_path: str | None = None


def _invalid(message: str) -> AppError:
    return AppError(422, "invalid_repository_url", message)


def parse_github_url(raw: str) -> RepoUrl:
    value = raw.strip()
    if value.startswith("git@github.com:"):
        value = "https://github.com/" + value.removeprefix("git@github.com:")
    elif re.match(r"(www\.)?github\.com/", value, re.I):
        value = "https://" + value

    try:
        url = urlsplit(value)
        host, port = (url.hostname or "").lower(), url.port
    except ValueError:
        raise _invalid("That is not a valid URL.") from None

    if url.scheme not in ("http", "https") or not host:
        raise _invalid("Enter a repository URL such as https://github.com/owner/repo.")
    if host not in ("github.com", "www.github.com"):
        raise AppError(
            422, "unsupported_host", "Only github.com repositories are supported in this release."
        )
    if url.username or url.password or port:
        raise _invalid("Remove the credentials or port from the URL.")

    parts = [unquote(p) for p in url.path.split("/") if p]
    if len(parts) < 2:
        raise _invalid("The URL must include both an owner and a repository name.")
    owner, name = parts[0], parts[1].removesuffix(".git")
    if not OWNER.match(owner) or not NAME.match(name) or name in (".", ".."):
        raise _invalid("The owner or repository name is not valid.")

    tree_path = "/".join(parts[3:]) if len(parts) > 3 and parts[2] in ("tree", "commit") else None
    return RepoUrl(owner, name, tree_path)
