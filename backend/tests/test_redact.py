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


def test_private_key_keeps_line_numbers():
    text = (
        'K = """-----BEGIN RSA PRIVATE KEY-----\nabc\ndef\n-----END RSA PRIVATE KEY-----"""\nx = 1'
    )
    clean, count = redact(text)
    assert count == 1
    assert "abc" not in clean and "def" not in clean
    assert clean.split("\n")[4] == "x = 1"
