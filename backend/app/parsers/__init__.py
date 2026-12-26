from collections.abc import Callable

from app.parsers.javascript import parse_javascript
from app.parsers.model import ParsedFile
from app.parsers.python import parse_python

# Raise this whenever a parser's output changes, so older results can be recognised.
PARSER_VERSION = "2"

# Each parser takes the source text and the file's path.
PARSERS: dict[str, Callable[[str, str], ParsedFile]] = {
    "Python": lambda source, _path: parse_python(source),
    "JavaScript": parse_javascript,
    "TypeScript": parse_javascript,
}
