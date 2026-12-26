import pytest

from app.errors import AppError
from app.services.github_url import RepoUrl, parse_github_url


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://github.com/octo/demo", RepoUrl("octo", "demo")),
        ("  http://www.GitHub.com/octo/demo.git/ ", RepoUrl("octo", "demo")),
        ("github.com/octo/demo?tab=readme#x", RepoUrl("octo", "demo")),
        ("git@github.com:octo/demo.git", RepoUrl("octo", "demo")),
        ("https://github.com/octo/demo/tree/a/b", RepoUrl("octo", "demo", "a/b")),
        ("https://github.com/octo/demo/commit/abc", RepoUrl("octo", "demo", "abc")),
        ("https://github.com/octo/demo/issues/1", RepoUrl("octo", "demo")),
        ("https://github.com/octo/.github", RepoUrl("octo", ".github")),
    ],
)
def test_accepts(raw, expected):
    assert parse_github_url(raw) == expected


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        ("", "invalid_repository_url"),
        ("octo/demo", "invalid_repository_url"),
        ("https://github.com/octo", "invalid_repository_url"),
        ("https://github.com/octo/..", "invalid_repository_url"),
        ("https://github.com/octo/%2e%2e%2fuser", "invalid_repository_url"),
        ("https://github.com/-bad/demo", "invalid_repository_url"),
        ("https://user:pw@github.com/octo/demo", "invalid_repository_url"),
        ("https://github.com:99999/octo/demo", "invalid_repository_url"),
        ("ftp://github.com/octo/demo", "invalid_repository_url"),
        ("https://gitlab.com/octo/demo", "unsupported_host"),
        ("https://github.com.evil.test/octo/demo", "unsupported_host"),
        ("https://github.com@evil.test/octo/demo", "unsupported_host"),
    ],
)
def test_rejects(raw, code):
    with pytest.raises(AppError) as error:
        parse_github_url(raw)
    assert error.value.code == code
