from collections.abc import Callable

from app.parsers.model import ParsedFile
from app.parsers.python import parse_python

# Raise this whenever a parser's output changes, so older results can be recognised.
PARSER_VERSION = "1"

PARSERS: dict[str, Callable[[str], ParsedFile]] = {"Python": parse_python}
PLANNED = {"JavaScript", "TypeScript"}
