"""Hides likely credentials before source text is parsed, stored or shown.

Replacements stay inside string quotes and keep every line break, so the text still parses and
line numbers still match the original file. This is best effort, not a guarantee.
"""

import re

HIDDEN = "[REDACTED]"

PRIVATE_KEY = re.compile(
    r"-----BEGIN ([A-Z ]{0,30}PRIVATE KEY)-----.{0,20000}?-----END \1-----", re.DOTALL
)
KNOWN_TOKENS = re.compile(
    r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"
    r"|\bgh[pousr]_[A-Za-z0-9]{36,255}\b"
    r"|\bgithub_pat_[A-Za-z0-9_]{40,255}\b"
    r"|\bglpat-[A-Za-z0-9_-]{20,64}\b"
    r"|\bxox[abprs]-[A-Za-z0-9-]{10,255}\b"
    r"|\bsk-[A-Za-z0-9_-]{20,255}\b"
    r"|\bgsk_[A-Za-z0-9]{20,255}\b"
    r"|\b(?:[sr]k_(?:live|test)|whsec)_[A-Za-z0-9]{16,255}\b"
    r"|\b(?:npm|hf)_[A-Za-z0-9]{30,64}\b"
    r"|\bSG\.[A-Za-z0-9_-]{16,64}\.[A-Za-z0-9_-]{16,64}"
    r"|\beyJ[A-Za-z0-9_-]{8,4000}\.eyJ[A-Za-z0-9_-]{4,4000}\.[A-Za-z0-9_-]{10,1000}"  # JWT
    r"|\bAIza[A-Za-z0-9_-]{35}\b"
)
URL_PASSWORD = re.compile(
    r"(\b[a-z][a-z0-9+]{1,20}://[^\s:/@'\"]{1,100}:)([^\s/@'\"{}$<>]{3,200})(@)"
)
BEARER = re.compile(r"(\bBearer[ \t]{1,4})([A-Za-z0-9._~+/-]{20,4000}=*)", re.IGNORECASE)

NAME = (
    r"(?:password|passwd|passphrase|secret|(?<![a-z])pwd|(?:db|smtp|mail|admin|root|redis|pg)_?pass"
    r"|(?:secret|api|access|private|encryption|signing|jwt)[_-]?key"
    r"|(?:access|auth|refresh|bearer|api|bot)[_-]?token)"
)
# password = "...", "api_key": "...", cfg["secret"] = "...", password: str = "..."
ASSIGNMENT = re.compile(
    rf"({NAME}['\"]?\]?\s{{0,8}}(?::\s{{0,4}}[\w.\[\]| ]{{1,40}}=|:|=)\s{{0,8}})"
    r"(['\"])((?:(?!\2)[^\s\\{}$<>]){8,500})\2",
    re.IGNORECASE,
)
# A line of a settings file: POSTGRES_PASSWORD: abc, export API_KEY=abc, - "SECRET=abc". Lines that
# go to a model start with their number.
SETTING = re.compile(
    r"^((?:\d{1,6}\|)?[ \t]{0,200}(?:-[ \t]{1,8})?(?:(?:export|ENV|ARG|set)[ \t]{1,4})?['\"]?"
    rf"(?:[\w.-]{{0,60}}?)(?:{NAME}|_pass|_token|(?<![\w.-])token)[ \t]{{0,8}}[:=][ \t]{{0,8}})"
    r"(['\"]?)([^\s'\"$<{[|>*&!#%][^\s'\"]{2,499})(?=['\"]?[ \t]{0,40}(?:#|$|\r))",
    re.IGNORECASE | re.MULTILINE,
)
# The same in the middle of a line, as in a command: docker run -e DB_PASSWORD=abc
VARIABLE = re.compile(
    r"((?<![A-Z0-9_$.])(?:[A-Z][A-Z0-9_]{0,60}_)?"
    r"(?:PASSWORD|PASSWD|PASS|PWD|SECRET|TOKEN|PASSPHRASE|(?:SECRET|API|ACCESS|PRIVATE|ENCRYPTION|SIGNING|JWT)_?KEY)"
    r"=)([^\s'\"`$<{(\[%][^\s'\"`,;)]{2,499})"
)
PLAIN = {"true", "false", "null", "none", "yes", "no", "string", "str", "text", "changeme"}
# Settings are written without quotes here. In code a bare word is a name, not a value.
SETTINGS = {
    "YAML", "TOML", "Shell", "PowerShell", "Batch", "Dockerfile", "Makefile", "Terraform", None,
}  # fmt: skip


def _random(value: str) -> bool:
    """Looks made up by a machine, not like a name or a word."""
    return len(value) >= 12 and any(c.isdigit() for c in value) and any(c.islower() for c in value)


def redact(text: str, language: str | None = "") -> tuple[str, int]:
    """The cleaned text, and how many values were hidden. `language` is what the file is written in:
    None for a file of an unknown kind, such as .env.example, and empty for any other text."""
    count = 0

    def hide_key(match: re.Match) -> str:
        nonlocal count
        count += 1
        return HIDDEN + "\n" * match[0].count("\n")

    def hide_token(_: re.Match) -> str:
        nonlocal count
        count += 1
        return HIDDEN

    def hide_url(match: re.Match) -> str:
        nonlocal count
        if match[2] == HIDDEN:
            return match[0]
        count += 1
        return match[1] + HIDDEN + match[3]

    def hide_value(match: re.Match) -> str:
        nonlocal count
        value = match[3]
        if HIDDEN in value or value.startswith(("/", "http://", "https://")):
            return match[0]
        count += 1
        return f"{match[1]}{match[2]}{HIDDEN}{match[2]}"

    def hide_bare(match: re.Match) -> str:
        nonlocal count
        value = match[match.lastindex]
        known = HIDDEN in value or value.startswith(("/", "http://", "https://"))
        if known or value.lower() in PLAIN or not (language in SETTINGS or _random(value)):
            return match[0]
        count += 1
        return match[0][: match.start(match.lastindex) - match.start()] + HIDDEN

    text = PRIVATE_KEY.sub(hide_key, text)
    text = KNOWN_TOKENS.sub(hide_token, text)
    text = URL_PASSWORD.sub(hide_url, text)
    text = BEARER.sub(hide_bare, text)
    text = ASSIGNMENT.sub(hide_value, text)
    if language in SETTINGS or language in ("", "Markdown", "reStructuredText"):
        text = SETTING.sub(hide_bare, text)
    text = VARIABLE.sub(hide_bare, text)
    return text, count
