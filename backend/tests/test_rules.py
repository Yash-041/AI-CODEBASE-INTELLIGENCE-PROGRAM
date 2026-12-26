import pytest

from app.services.rules import classify, detect_language, ignored_directory, is_manifest


@pytest.mark.parametrize(
    ("path", "status", "reason"),
    [
        ("src/app.py", "included", None),
        (".env", "skipped", "sensitive"),
        ("api/.env.local", "skipped", "sensitive"),
        ("api/.env.example", "included", None),
        ("certs/server.PEM", "skipped", "sensitive"),
        ("src/environment.ts", "included", None),
        ("package-lock.json", "metadata", "lockfile"),
        ("web/pnpm-lock.yaml", "metadata", "lockfile"),
        ("poetry.lock", "metadata", "lockfile"),
        ("js/jquery.min.js", "skipped", "generated"),
        ("js/app.js.map", "skipped", "generated"),
        ("img/Logo.PNG", "skipped", "binary"),
        ("LICENSE", "included", None),
        ("lib", "included", None),
    ],
)
def test_classify(path, status, reason):
    decision = classify(path, 10, 100)
    assert (decision.status, decision.reason) == (status, reason)


def test_size_limit_is_inclusive():
    assert classify("a.py", 100, 100).status == "included"
    assert classify("a.py", 101, 100).reason == "too_large"


def test_ignored_directory_is_the_outermost_and_never_a_file():
    assert ignored_directory("web/node_modules/a/dist/x.js") == "web/node_modules"
    assert ignored_directory("scripts/build") is None
    assert ignored_directory("rebuild/x.py") is None
    assert ignored_directory("fixtures/x.py", frozenset({"fixtures"})) == "fixtures"


def test_language_and_manifests():
    assert detect_language("a/b.tsx") == "TypeScript"
    assert detect_language("Dockerfile") == "Dockerfile"
    assert detect_language("LICENSE") is None
    assert is_manifest("web/package.json")
    assert is_manifest("requirements-dev.txt")
    assert not is_manifest("src/app.py")
