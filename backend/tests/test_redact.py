import pytest

from app.services.redact import redact

HIDDEN = "[REDACTED]"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('PASSWORD = "hunter2hunter2"', f'PASSWORD = "{HIDDEN}"'),
        ("db_password: str = 'hunter2hunter2'", f"db_password: str = '{HIDDEN}'"),
        ('{"api_key": "abcd1234abcd"}', f'{{"api_key": "{HIDDEN}"}}'),
        ('cfg["client_secret"] = "abcd1234abcd"', f'cfg["client_secret"] = "{HIDDEN}"'),
        ('connect(password="hunter2hunter2")', f'connect(password="{HIDDEN}")'),
        ("x = 'AKIAABCDEFGHIJKLMNOP'", f"x = '{HIDDEN}'"),
        ("# ghp_" + "a" * 36, f"# {HIDDEN}"),
        ('url = "postgres://bob:s3cret@db/x"', f'url = "postgres://bob:{HIDDEN}@db/x"'),
    ],
)
def test_redacts(text, expected):
    assert redact(text) == (expected, 1)


@pytest.mark.parametrize(
    "text",
    [
        'password = os.environ["DB_PASSWORD"]',
        'token_url = "/login/access-token"',
        'password_label = "Your password here"',
        'secret = "${SECRET_FROM_ENV}"',
        'password = ""',
        "def check(password: str, secret_key: bytes) -> bool: ...",
        'url = "https://example.com/a:b@c"',
    ],
)
def test_leaves_ordinary_code_alone(text):
    assert redact(text) == (text, 0)


@pytest.mark.parametrize(
    ("text", "language", "expected"),
    [
        ("  POSTGRES_PASSWORD: codeintel", "YAML", f"  POSTGRES_PASSWORD: {HIDDEN}"),
        ("- API_KEY=abc123  # dev", "YAML", f"- API_KEY={HIDDEN}  # dev"),
        ("export DB_PASS='x1y2z3'", "Shell", f"export DB_PASS='{HIDDEN}'"),
        ("ENV SECRET_KEY=abcdef", "Dockerfile", f"ENV SECRET_KEY={HIDDEN}"),
        ("GITHUB_TOKEN=abcdef\nX=1", None, f"GITHUB_TOKEN={HIDDEN}\nX=1"),
        ("password=abc\r\nx=1", None, f"password={HIDDEN}\r\nx=1"),
        ("7|   password: abcdef", "YAML", f"7|   password: {HIDDEN}"),
        ("docker run -e DB_PASSWORD=abc img", "Shell", f"docker run -e DB_PASSWORD={HIDDEN} img"),
        ("my API_KEY=abc123def456 fails", "", f"my API_KEY={HIDDEN} fails"),
        ("# API_KEY=abc123def456", "Python", f"# API_KEY={HIDDEN}"),
        ('DB_PASS = "hunter2hunter2"', "Python", f'DB_PASS = "{HIDDEN}"'),
        ("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcdefghij12", "Python", HIDDEN),
        (
            "Authorization: Bearer abcdefghij1234567890xyz", "Markdown",
            f"Authorization: Bearer {HIDDEN}",
        ),
    ],
)  # fmt: skip
def test_redacts_by_language(text, language, expected):
    assert redact(text, language) == (expected, 1)


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("password = get_password()", "Python"),
        ("password = hash_sha256_v2", "Python"),
        ("SECRET_KEY=SECRET_KEY_V2_LONG", "Python"),
        ("interface A { password: string }", "TypeScript"),
        ("  password: string", "TypeScript"),
        ('storageKey="vite-ui-theme"', "TypeScript"),
        ("API_KEY=${API_KEY}", "YAML"),
        ("token: ${{ secrets.TOKEN }}", "YAML"),
        ("password:\n  type: string", "YAML"),
        ("PASSWORD=\nNEXT=abcdef", None),
        ("password: The password that you chose", "Markdown"),
        ("password: string", "YAML"),
        ("API_KEY=$(cat key)", "Shell"),
        ("max_tokens: 2500", "YAML"),
        ("SECRET_FILE=/run/secrets/db", "Shell"),
    ],
)
def test_leaves_other_text_alone(text, language):
    assert redact(text, language) == (text, 0)


def test_private_key_keeps_line_numbers():
    text = (
        'K = """-----BEGIN RSA PRIVATE KEY-----\nabc\ndef\n-----END RSA PRIVATE KEY-----"""\nx = 1'
    )
    clean, count = redact(text)
    assert count == 1
    assert "abc" not in clean and "def" not in clean
    assert clean.split("\n")[4] == "x = 1"
