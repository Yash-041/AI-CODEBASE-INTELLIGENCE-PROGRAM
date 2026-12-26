"""Finds HTTP requests in JavaScript that go to a route of the same repository.

The only evidence is the URL text, so a match is likely rather than certain.
"""

import re
import uuid
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass

VERBS = "get|post|put|patch|delete"
_URL = r"""(?P<quote>['"`])(?P<url>(?:(?!(?P=quote))[^\n]){1,500})(?P=quote)"""
_TYPE_ARGUMENTS = r"\s*(?:<[^()\n]{0,200}>)?\s*"
# api.get("/users"), axios.post(`/users/${id}`)
METHOD_CALL = re.compile(rf"\.(?P<verb>{VERBS}){_TYPE_ARGUMENTS}\(\s*{_URL}")
# fetch("/users", { method: "POST" })
FETCH_CALL = re.compile(
    rf"(?<![\w.$])(?:fetch|axios|\$fetch|ofetch|ky){_TYPE_ARGUMENTS}\(\s*{_URL}"
)
# { method: "GET", url: "/users" }, in either order, as in axios(...) and generated clients
URL_FIELD = re.compile(rf"\burl\s*:\s*{_URL}")
METHOD_FIELD = re.compile(rf"\bmethod\s*:\s*['\"`](?P<verb>{VERBS})['\"`]", re.IGNORECASE)
# client.post<Response>({ url: "/users" })
CALL_WITH_OPTIONS = re.compile(rf"\.(?P<verb>{VERBS}){_TYPE_ARGUMENTS}\(\s*\{{$")
LOCAL_HOST = re.compile(r"https?://(?:localhost|127\.0\.0\.1)(?::\d+)?")
PARAMETER = re.compile(r"\$\{[^}]*\}|\{[^}]*\}|<[^>]*>|(?<=/):\w+\??")
NEARBY = 200  # characters


@dataclass(frozen=True)
class Request:
    method: str
    url: str
    line: int


@dataclass(frozen=True)
class Match:
    route: uuid.UUID
    confidence: float
    rule: str  # same_url | url_ending


def find_requests(text: str) -> list[Request]:
    found = {}
    line_ends = [m.start() for m in re.finditer("\n", text)]
    for pattern in (METHOD_CALL, FETCH_CALL, URL_FIELD):
        for match in pattern.finditer(text):
            verb = match.groupdict().get("verb")
            if verb is None:
                verb = _stated_method(text, match, both_ways=pattern is URL_FIELD)
            if verb is None:
                if pattern is URL_FIELD:
                    continue  # any object or type may have a field called url
                verb = "get"
            line = bisect_left(line_ends, match.start("url")) + 1
            found.setdefault(match.start("url"), Request(verb.upper(), match["url"], line))
    return [found[position] for position in sorted(found)]


def _stated_method(text: str, match: re.Match, both_ways: bool) -> str | None:
    """The method given in the same options object, or by the call around it."""
    last, depth = match.end(), 0
    while last < min(len(text), match.end() + NEARBY) and depth >= 0:
        depth += {"{": 1, "(": 1, "}": -1, ")": -1}.get(text[last], 0)
        last += 1
    first, depth = match.start(), 0
    while both_ways and first > max(0, match.start() - NEARBY) and depth >= 0:
        first -= 1
        depth += {"}": 1, ")": 1, "{": -1, "(": -1}.get(text[first], 0)
    if found := METHOD_FIELD.search(text, first, last):
        return found["verb"]
    if depth < 0:
        found = CALL_WITH_OPTIONS.search(text[max(0, first - NEARBY) : first + 1])
        return found and found["verb"]
    return None


def _shape(path: str) -> str:
    """A path with every parameter written the same way."""
    path = PARAMETER.sub("{}", path.partition("?")[0])
    return "/" + path.strip("/")


class RouteMatcher:
    def __init__(self, routes: list[tuple[uuid.UUID, str, list[str]]]):
        """`routes` holds id, method and full paths."""
        self.by_shape: dict[str, list[tuple[str, uuid.UUID]]] = defaultdict(list)
        self.by_ending: dict[str, list[tuple[str, uuid.UUID]]] = defaultdict(list)
        for route_id, method, paths in routes:
            for shape in {_shape(path) for path in paths}:
                self.by_shape[shape].append((method, route_id))
                parts = shape.split("/")[1:]
                for start in range(1, len(parts)):
                    ending = "/" + "/".join(parts[start:])
                    self.by_ending[ending].append((method, route_id))

    def match(self, request: Request) -> Match | None:
        url = LOCAL_HOST.sub("", request.url)
        # `${API_URL}/users`: the start is unknown, so only the end can be compared.
        base = re.match(r"\$\{[^}]*\}(?=/)", url)
        if base:
            url = url[base.end() :]
        if not url.startswith("/"):
            return None
        shape = _shape(url)
        if not re.search(r"\w", shape):
            return None  # nothing but parameters
        exact = self._pick(self.by_shape, shape, request.method)
        if exact:
            return Match(exact, 0.75 if base else 0.85, "same_url")
        # The client may add a prefix such as /api/v1 elsewhere.
        ending = self._pick(self.by_ending, shape, request.method)
        return Match(ending, 0.6, "url_ending") if ending else None

    @staticmethod
    def _pick(table: dict, shape: str, method: str) -> uuid.UUID | None:
        """The only route that fits; several candidates mean the URL does not say which."""
        fits = {route for verb, route in table.get(shape, ()) if verb in (method, "ANY")}
        return fits.pop() if len(fits) == 1 else None
