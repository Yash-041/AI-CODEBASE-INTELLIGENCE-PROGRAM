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
    r"|\b[sr]k_live_[A-Za-z0-9]{16,255}\b"
    r"|\bAIza[A-Za-z0-9_-]{35}\b"
)
URL_PASSWORD = re.compile(
    r"(\b[a-z][a-z0-9+]{1,20}://[^\s:/@'\"]{1,100}:)([^\s/@'\"{}$<>]{3,200})(@)"
)
# password = "...", "api_key": "...", cfg["secret"] = "...", password: str = "..."
ASSIGNMENT = re.compile(
    r"((?:password|passwd|secret|secret_?key|api[_-]?key|access[_-]?key|private[_-]?key"
    r"|(?:access|auth|refresh|bearer)[_-]?token)"
    r"['\"]?\]?\s{0,8}(?::\s{0,4}[\w.\[\]| ]{1,40}=|:|=)\s{0,8})"
    r"(['\"])((?:(?!\2)[^\s\\{}$<>]){8,500})\2",
    re.IGNORECASE,
)


def redact(text: str) -> tuple[str, int]:
    """The cleaned text, and how many values were hidden."""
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

    text = PRIVATE_KEY.sub(hide_key, text)
    text = KNOWN_TOKENS.sub(hide_token, text)
    text = URL_PASSWORD.sub(hide_url, text)
    text = ASSIGNMENT.sub(hide_value, text)
    return text, count
