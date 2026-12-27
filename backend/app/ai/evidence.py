"""Chooses the code and graph facts that a model may see, and nothing more.

The order never depends on ids, so scanning the same commit again gives the same evidence.
"""

import math
import re
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from sqlalchemy import Integer, cast, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.api.insight import get_impact, list_packages
from app.api.schemas import NodeOut
from app.architecture.classify import is_test
from app.architecture.map import architecture_of
from app.models import AnalysisRun, CallSite, Edge, File, FileContent, Node, Repository, Symbol
from app.services.redact import redact
from app.services.rules import detect_language

# The free plan allows 8,000 tokens a minute, for the prompt and the answer together.
MAX_CHARS = 12_500
MAX_MAIN = 7_000  # for the code that the question is about
MAX_LINE = 240
SURE = 0.75
WORDS = {
    "CALLS": "calls",
    "RENDERS": "renders",
    "USES": "uses",
    "INHERITS": "inherits from",
    "IMPORTS": "imports",
    "REQUESTS": "sends a request to",
    "ROUTES_TO": "is handled by",
}


@dataclass(frozen=True)
class Evidence:
    title: str
    path: str | None = None
    file_id: uuid.UUID | None = None
    start: int | None = None
    end: int | None = None
    text: str | None = None  # numbered source lines; empty for a fact from the graph


@dataclass
class Collector:
    db: Session
    items: list[Evidence] = field(default_factory=list)
    left: int = MAX_CHARS
    _lines: dict[uuid.UUID, list[str]] = field(default_factory=dict)

    def lines(self, file_id: uuid.UUID) -> list[str]:
        if file_id not in self._lines:
            query = select(FileContent.content).where(FileContent.file_id == file_id)
            self._lines[file_id] = (self.db.scalar(query) or "").removesuffix("\n").split("\n")
        return self._lines[file_id]

    def code(
        self, title: str, path: str, file_id: uuid.UUID, start: int, end: int, most: int
    ) -> bool:
        """Adds lines until `most` characters or the whole budget is used."""
        source = self.lines(file_id)
        if any(
            e.text and e.file_id == file_id and e.start <= start and end <= e.end
            for e in self.items
        ):
            return True
        room, kept = min(most, self.left - len(title) - len(path) - 40), []
        for number in range(start, min(end, len(source)) + 1):
            line = f"{number}| {source[number - 1][:MAX_LINE]}"
            if len(line) + 1 > room:
                break
            room -= len(line) + 1
            kept.append(line)
        if not any(line.split("|", 1)[1].strip() for line in kept):
            return False
        last = start + len(kept) - 1
        if last < min(end, len(source)):
            title += f" (cut; it goes on to line {end})"
        # Scans from before a redaction rule existed are cleaned here as well.
        text, _ = redact("\n".join(kept), detect_language(path))
        self.items.append(Evidence(title, path, file_id, start, last, text))
        self.left -= len(text) + len(title) + len(path) + 40
        return True

    def fact(
        self, title: str, path: str | None = None, file_id=None, line: int | None = None
    ) -> None:
        cost = len(title) + len(path or "") + 30
        if cost <= self.left:
            self.items.append(Evidence(redact(title)[0], path, file_id, line, line))
            self.left -= cost

    def take(self, others: list[Evidence]) -> None:
        """Adds what was found elsewhere, as far as there is room."""
        for e in others:
            if e.text is None:
                self.fact(e.title, e.path, e.file_id, e.start)
            elif self.left > 600:
                self.code(e.title, e.path, e.file_id, e.start, e.end, 1800)


def _sure(confidence: float) -> str:
    return "" if confidence >= SURE else " (possible, not certain)"


# ---- one file, definition or route


def _links_to(c: Collector, ids: set[uuid.UUID], most: int) -> None:
    source, target = aliased(Node), aliased(Node)
    rows = c.db.execute(
        select(source.name, target.name, Edge.type, Edge.confidence, Edge.evidence, File)
        .join(source, source.id == Edge.source_id)
        .join(target, target.id == Edge.target_id)
        .join(File, File.id == source.file_id)
        .where(
            Edge.target_id.in_(ids),
            Edge.source_id.not_in(ids),
            Edge.type.in_(WORDS),
        )
        .order_by(Edge.confidence.desc(), File.path, source.start_line, source.name)
        .limit(most * 3)
    ).all()
    rows.sort(key=lambda r: is_test(r[5].path))
    for name, called, kind, confidence, found, file in rows[:most]:
        test = ", a test" if is_test(file.path) else ""
        c.fact(
            f"{name}{test}, {WORDS[kind]} {called}{_sure(confidence)}",
            file.path, file.id, found[0]["line"],
        )  # fmt: skip
    if len(rows) > most:
        c.fact("There are more places that use it than are listed here")
    if not rows:
        c.fact("The scan found nothing that uses it, which does not prove that it is unused")


def _callees(c: Collector, symbol_id: uuid.UUID, most: int) -> None:
    """The beginning of each function that is called, in the order of the calls."""
    rows = c.db.execute(
        select(CallSite, Symbol, File)
        .join(Symbol, Symbol.id == CallSite.target_id)
        .join(File, File.id == Symbol.file_id)
        .where(CallSite.caller_id == symbol_id, CallSite.resolution == "resolved")
        .order_by(CallSite.line, CallSite.callee)
    )
    seen: set[uuid.UUID] = set()
    for _, target, file in rows:
        if target.id in seen or len(seen) == most:
            continue
        seen.add(target.id)
        title = f"{target.qualified_name}, which it calls"
        c.code(title, file.path, file.id, target.start_line, target.end_line, 700)


def _unfollowed(c: Collector, symbol_id: uuid.UUID, path: str, file_id: uuid.UUID) -> None:
    rows = c.db.execute(
        select(CallSite.callee, func.min(CallSite.line))
        .where(CallSite.caller_id == symbol_id, CallSite.resolution == "unresolved")
        .group_by(CallSite.callee)
        .order_by(func.min(CallSite.line))
        .limit(6)
    ).all()
    if rows:
        names = ", ".join(f"{name} (line {line})" for name, line in rows)
        c.fact(f"The scan could not tell what these calls lead to: {names}", path, file_id)


def _outline(c: Collector, file_id: uuid.UUID, path: str, parent: uuid.UUID | None) -> None:
    for s in c.db.scalars(
        select(Symbol)
        .where(Symbol.file_id == file_id, Symbol.parent_id == parent)
        .order_by(Symbol.start_line, Symbol.name)
        .limit(25)
    ):
        about = f": {s.docstring[:160]}" if s.docstring else ""
        c.fact(f"defines {s.kind} {s.signature[:160]}{about}", path, file_id, s.start_line)


def for_node(db: Session, node: NodeOut) -> list[Evidence]:
    c = Collector(db)
    if node.kind == "external":
        return []
    if node.kind == "route":
        handler = db.scalar(
            select(Edge.target_id).where(Edge.source_id == node.id, Edge.type == "ROUTES_TO")
        )
        c.fact(f"The route {node.name} is declared here", node.path, node.file_id, node.start_line)
        _links_to(c, {node.id}, 6)
        if handler is None:
            end = node.start_line + 25
            c.code("Where it is declared", node.path, node.file_id, node.start_line, end, 2000)
            return c.items
        node = db.get(Node, handler)
        path = db.get(File, node.file_id).path
    else:
        path = node.path
    if node.kind == "file":
        total = len(c.lines(node.id))
        c.code("The file", path, node.id, 1, total, MAX_MAIN)
        if not c.items or c.items[0].end < total:
            _outline(c, node.id, path, None)
        inside = {node.id, *db.scalars(select(Symbol.id).where(Symbol.file_id == node.id))}
        _links_to(c, inside, 12)
        return c.items
    symbol = db.get(Symbol, node.id)
    c.code(
        symbol.qualified_name, path, symbol.file_id, symbol.start_line, symbol.end_line, MAX_MAIN
    )
    if c.items[-1].end is None or c.items[-1].end < symbol.end_line:
        _outline(c, symbol.file_id, path, symbol.id)
    _links_to(c, {symbol.id}, 10)
    _callees(c, symbol.id, 5)
    _unfollowed(c, symbol.id, path, symbol.file_id)
    return c.items


def for_impact(db: Session, node: NodeOut, workspace_id: uuid.UUID) -> list[Evidence]:
    """The changed code, everything the graph says depends on it, and the closest calls."""
    c = Collector(db)
    if node.kind == "external":
        return []
    if node.kind == "file":
        c.code("The code that would change", node.path, node.id, 1, len(c.lines(node.id)), 3000)
    else:
        end = node.end_line or node.start_line
        c.code("The code that would change", node.path, node.file_id, node.start_line, end, 3000)
    impact = get_impact(node.id, db, workspace_id, depth=5, limit=200)
    names = {n.id: n.name for n in impact.nodes} | {node.id: node.name}
    ranked = sorted(impact.nodes, key=lambda n: (not n.certain, n.distance, n.test, n.path or ""))
    for n in ranked[:28]:
        test = ", a test," if n.test else ""
        sure = "" if n.certain else " (possible, not certain)"
        c.fact(
            f"{n.distance} step{'s' if n.distance > 1 else ''} away: {n.name}{test} "
            f"{WORDS[n.type]} {names.get(n.through, 'it')}{sure}",
            n.path, n.file_id, n.line,
        )  # fmt: skip
    if len(ranked) > 28 or impact.truncated:
        c.fact(f"{len(impact.nodes)} places depend on it in all; only the closest are listed")
    if not impact.nodes:
        c.fact("The scan found nothing in the repository that depends on it")
    if impact.unlinked_total:
        c.fact(
            f"{impact.unlinked_total} calls elsewhere have the same name, but the scan could not "
            "tell whether they mean this code"
        )
    for n in [n for n in ranked if n.distance == 1 and n.file_id][:6]:
        first = max(1, n.line - 5)
        c.code(f"Where {n.name} uses it", n.path, n.file_id, first, n.line + 6, 900)
    return c.items


# ---- a question in someone's own words

# Common words of Hindi in Latin letters, as people type them.
HINGLISH = set(
    """aur bata batao batana bi bhi bolo chal chalta chalti dikhao hai hain ho hota hoti hua hui
    hn hoon isme iska iski jab jata jati ka kaam kaha kahan kaise kam karo karta karte karti
    ke kese ki kis kon kaun kya kyu kyun mein mera mere mujhe mujhko raha rahi rahe rha rhi rhe
    se samjhao
    samjha toh wala wali wo woh yaha yahan ye yeh""".split()
)
STOP = HINGLISH | set(
    """a about all an and any are as at be been by can code codebase could describe do does
    everything explain file find for from function functions get give go happen happens has
    have how i if in into is it its me method module modules my of on or other our please
    project repo repository show simple some tell than that the their them there these this to
    use used uses using want was we what when where which who whose why will with word words
    work works would you class classes component change changes changing break breaks depend
    depends call calls called defined handled implemented located happened after before
    between every each only when user clicked feature features process flow implement""".split()
)
OVERVIEW = re.compile(
    r"\b(overview|purpose|structure|architecture|stack|summar\w+|entry points?|get started"
    r"|this (project|repo|repository|codebase|app))\b",
    re.IGNORECASE,
)
# Words that people ask with, next to the words that code uses for the same thing.
RELATED = [
    "auth authentication authorization login signin token password credential jwt session",
    "database db engine connection migration sql pool orm",
    "config configuration settings env options",
    "payment checkout billing stripe invoice",
    "email mail smtp notification",
    "upload storage attachment",
    "queue worker job task schedule cron",
    "error errors exception failure",
    "log logging logger",
    "cache caching redis",
]
IRREGULAR = {"sent": "send", "built": "build", "stored": "store", "kept": "keep", "ran": "run"}
CHANGE = re.compile(
    r"\b(impact|affect\w*|break\w*|happens? if|safe to|(change|edit|rename|remove|delete)\w*)\b",
    re.IGNORECASE,
)
# Questions about one thing, which may be named in plain words: "explain authenticate".
ABOUT_ONE = re.compile(
    r"\b(explain|what does|who (calls|uses)|what (calls|uses)|where is|if i (change|rename|remove"
    r"|delete|edit)|safe to \w+|impact of|callers of)\s+(the\s+)?(\w{4,})",
    re.IGNORECASE,
)


def language(question: str) -> str:
    """The language to answer in, said outright because a model tends to follow the code."""
    if re.search(r"[\u0900-\u097f]", question):
        return "Hindi in Devanagari"
    words = re.findall(r"[a-z]+", question.lower())
    hindi = sum(w in HINGLISH and w not in ("se", "is", "me", "kis", "bi", "the") for w in words)
    if hindi >= 2 or hindi and len(words) < 5:
        return (
            "spoken Hinglish (Hindi in Latin letters, with the usual English words; say aap to the "
            "reader; full sentences such as: Aap message likh kar send dabate ho)"
        )
    return "the language of the question"


def _split(name: str) -> list[str]:
    """The words in a name: getUserById and get_user_by_id are both get, user, by, id."""
    return [w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", name)]


def _written_names(question: str) -> list[str]:
    """Names written as in code: `quoted`, snake_case, camelCase, dotted or with a path."""
    quoted = re.findall(r"`([^`]{1,200})`", question)
    loose = [w.strip("`.,;:!?()'\"“”") for w in question.split()]
    looks = re.compile(r"[a-z][A-Z]|\w_\w|\w/\w|\w\.\w|^/\w")
    names = [n.split("(")[0].strip() for n in quoted] + [
        w.split("(")[0] for w in loose if looks.search(w)
    ]
    return list(dict.fromkeys(n for n in names if n))[:6]


def _stem(word: str) -> str:
    """Enough of the word to find its other forms: configured and configuration, sent and send."""
    if word in IRREGULAR:
        return IRREGULAR[word]
    for ending in ("ing", "ed"):
        if word.endswith(ending) and len(word) - len(ending) > 3:
            return word.removesuffix(ending)
    return word[:-1] if word.endswith("s") and len(word) > 4 and word[-2] != "s" else word


def _terms(question: str) -> dict[str, float]:
    """Words to look for and how much each counts."""
    found: dict[str, float] = {}
    for word in re.findall(r"[A-Za-z][A-Za-z0-9]+", question):
        for part in {word.lower(), *_split(word)}:
            if len(part) > 2 and part not in STOP or part in ("db", "ui", "id"):
                found[_stem(part)] = 1.0
    for word in list(found):
        for group in RELATED:
            words = group.split()
            if any(w == word or len(word) > 4 and w.startswith(word) for w in words):
                for other in words:
                    found.setdefault(other, 0.35)
    return dict(sorted(found.items(), key=lambda t: (-t[1], t[0]))[:16])


@dataclass
class Spot:
    """A definition, or some lines of a file outside of any."""

    title: str
    path: str
    file_id: uuid.UUID
    start: int
    end: int
    symbol_id: uuid.UUID | None = None
    score: float = 0.0


def _exact(db: Session, run_id: uuid.UUID, name: str) -> NodeOut | None:
    wanted = name.lower().strip("/")
    last = wanted.rsplit("/", 1)[-1]
    path = func.lower(File.path)
    row = db.execute(
        select(Node, File.path)
        .join(File, File.id == Node.file_id)
        .where(
            Node.analysis_run_id == run_id,
            or_(
                func.lower(Node.name) == wanted,
                func.lower(Node.name).endswith(f".{last}", autoescape=True),
                func.lower(Node.name).endswith(f" /{wanted}", autoescape=True),
                (Node.kind == "file") & (path == wanted),
                (Node.kind == "file") & path.endswith(f"/{wanted}", autoescape=True),
            ),
        )
        .order_by(func.length(File.path), File.path, Node.start_line)
    ).all()
    row.sort(key=lambda r: (r[0].name.lower() != wanted, is_test(r[1])))
    return NodeOut(**vars(row[0][0]), path=row[0][1]) if row else None


def _search(db: Session, run_id: uuid.UUID, terms: dict[str, float], tests: bool) -> list[Spot]:
    """Definitions whose name, description, path or body has the words, best first."""
    if not terms:
        return []
    here = File.analysis_run_id == run_id
    rows = db.execute(
        select(Symbol, File.path)
        .join(File, File.id == Symbol.file_id)
        .where(
            here,
            or_(
                *(
                    func.lower(column).contains(t, autoescape=True)
                    for t in terms
                    for column in (Symbol.name, Symbol.docstring, File.path)
                )
            ),
        )
        .order_by(File.path, Symbol.start_line, Symbol.name)
        .limit(5000)
    ).all()
    # Files whose text has the most of the words.
    has = [func.lower(FileContent.content).contains(t, autoescape=True) for t in terms]
    points = sum(
        cast(func.coalesce(h, False), Integer) * int(w * 100)
        for h, w in zip(has, terms.values(), strict=True)
    )
    files = db.execute(
        select(File, FileContent.content)
        .join(FileContent, FileContent.file_id == File.id)
        .where(here, or_(*has), File.language.is_not(None))
        .order_by(points.desc(), func.length(FileContent.content), File.path)
        .limit(25)
    ).all()
    inside = defaultdict(list)
    for s in db.scalars(select(Symbol).where(Symbol.file_id.in_([f.id for f, _ in files]))):
        inside[s.file_id].append(s)

    spots: dict[tuple, Spot] = {}
    hits: dict[tuple, dict[str, float]] = defaultdict(lambda: defaultdict(float))

    def note(spot: Spot, term: str, value: float) -> None:
        key = (spot.path, spot.start, spot.end)
        spots.setdefault(key, spot)
        hits[key][term] = max(hits[key][term], value)

    def of(s: Symbol, path: str) -> Spot:
        return Spot(s.qualified_name, path, s.file_id, s.start_line, s.end_line, s.id)

    for s, path in rows:
        named, described, placed = _split(s.name), _split(s.docstring or ""), _split(path)
        for t in terms:
            whole = t in named
            begins = any(w.startswith(t) or (len(w) > 4 and t.startswith(w)) for w in named)
            value = 4 if whole else 2.5 if begins else 0
            value += 1.5 if t in described else 0
            value += 1 if t in placed else 0
            if value:
                note(of(s, path), t, value)
    for file, content in files:
        ranges = sorted(inside[file.id], key=lambda s: (s.start_line - s.end_line, s.start_line))
        for number, line in enumerate(content.split("\n"), 1):
            low = line.lower()
            for t in terms:
                if t not in low:
                    continue
                # The smallest definition around the line; the list goes from large to small.
                around = [s for s in ranges if s.start_line <= number <= s.end_line]
                if around:
                    note(of(around[-1], file.path), t, 1.2)
                else:
                    first = (number - 1) // 30 * 30 + 1
                    spot = Spot(file.path.rsplit("/", 1)[-1], file.path, file.id, first, first + 29)
                    note(spot, t, 1.0)

    # A word that is everywhere says less than a rare one.
    common = Counter(t for found in hits.values() for t in found)
    for key, found in hits.items():
        spot = spots[key]
        spot.score = sum(
            value * terms[t] * (1 + math.log((1 + len(hits)) / (1 + common[t])))
            for t, value in found.items()
        ) * (1 + 0.35 * (sum(terms[t] == 1 for t in found) - 1 if found else 0))
        if is_test(spot.path) and not tests:
            spot.score *= 0.25
        if re.search(r"(^|/)(generated|dist|migrations?|alembic)/|\.gen\.|\.min\.", spot.path):
            spot.score *= 0.4
        if re.search(r"(^|/)(change-?log|release-?notes|history)[^/]*$", spot.path, re.IGNORECASE):
            spot.score *= 0.05
        elif spot.path.lower().endswith((".md", ".mdx", ".rst", ".txt")):
            spot.score *= 0.3  # code shows what is true now; documents may not
    return sorted(spots.values(), key=lambda s: (-s.score, s.path, s.start, s.end))


def _with_neighbours(db: Session, spots: list[Spot]) -> list[Spot]:
    """Adds what the best matches call, and the routes and code that lead to them."""
    near = {s.symbol_id: s for s in spots if s.symbol_id}
    top = [s for s in spots[:4] if s.symbol_id]
    for spot in top:
        for mine, other, share in (
            (Edge.source_id, Edge.target_id, 0.5),
            (Edge.target_id, Edge.source_id, 0.35),
        ):
            rows = db.execute(
                select(Symbol, File.path)
                .join(Edge, other == Symbol.id)
                .join(File, File.id == Symbol.file_id)
                .where(mine == spot.symbol_id, Edge.confidence >= SURE, Edge.type.in_(WORDS))
                .order_by(File.path, Symbol.start_line)
                .limit(8)
            )
            for s, path in rows:
                if is_test(path):
                    continue
                score = spot.score * share
                if s.id in near:
                    near[s.id].score = max(near[s.id].score, score)
                else:
                    near[s.id] = found = Spot(
                        s.qualified_name, path, s.file_id, s.start_line, s.end_line, s.id, score
                    )
                    spots.append(found)
    return sorted(spots, key=lambda s: (-s.score, s.path, s.start, s.end))


def _overview(c: Collector, run: AnalysisRun) -> None:
    summary = run.summary or {}
    languages = sorted(summary.get("languages", []), key=lambda x: (-x["lines"], x["name"]))[:6]
    c.fact(
        f"{summary.get('files_discovered', 0)} files. Lines of code by language: "
        + ", ".join(f"{x['name']} {x['lines']}" for x in languages)
    )
    packages = list_packages(run, c.db, limit=25)
    if packages:
        c.fact(
            "Outside packages by files that import them: "
            + ", ".join(f"{p.framework or p.name} ({p.files})" for p in packages)
        )
    if summary.get("graph"):
        found = architecture_of(c.db, run, c.db.get(Repository, run.repository_id).name)
        groups = [g for g in found.groups.values() if g.kind == "app" and g.files]
        for g in sorted(groups, key=lambda g: (-len(g.files), g.path))[:6]:
            layers = Counter(f.layer for f in g.files).most_common()
            said = ", ".join(f"{layer} {n}" for layer, n in sorted(layers))
            c.fact(f"The application {g.label} in /{g.path} has files by layer: {said}")
        outside = [g for g in found.groups.values() if g.kind in ("database", "queue", "service")]
        if outside:
            names = ", ".join(sorted(f"{g.label} ({g.kind})" for g in outside))
            c.fact(f"Outside systems it connects to: {names}")
    routes = c.db.scalars(
        select(Node.name)
        .where(Node.analysis_run_id == run.id, Node.kind == "route")
        .order_by(Node.name)
        .limit(30)
    ).all()
    if routes:
        c.fact("Some of its API routes: " + ", ".join(routes))
    readme = c.db.scalar(
        select(File)
        .where(
            File.analysis_run_id == run.id,
            func.lower(File.path).regexp_match(r"(^|/)readme(\.\w+)?$"),
            File.status == "included",
        )
        .order_by(func.length(File.path), File.path)
        .limit(1)
    )
    if readme:
        c.code("The README", readme.path, readme.id, 1, 150, 4500)


def for_question(
    db: Session,
    run: AnalysisRun,
    question: str,
    workspace_id: uuid.UUID,
    file_id: uuid.UUID | None = None,
    before: str = "",
) -> list[Evidence]:
    names = _written_names(question)
    terms = _terms(question)
    if before and len(terms) < 2:  # "and who calls it?" means what was asked before
        names = names or _written_names(before)
        terms = {t: w * 0.8 for t, w in _terms(before).items()} | terms
    targets = [n for n in (_exact(db, run.id, name) for name in names) if n]
    if not targets and (one := ABOUT_ONE.search(question)):
        node = _exact(db, run.id, one[len(one.groups())])
        targets = [node] if node and node.kind != "file" else []
    if not targets and file_id and re.search(r"\bthis (file|module|code)\b", question, re.I):
        row = db.execute(
            select(Node, File.path)
            .join(File, File.id == Node.file_id)
            .where(Node.id == file_id, Node.analysis_run_id == run.id)
        ).first()
        targets = [NodeOut(**vars(row[0]), path=row[1])] if row else []
    if targets:
        if CHANGE.search(question):
            return for_impact(db, targets[0], workspace_id)
        if len(targets) == 1:
            return for_node(db, targets[0])

    c = Collector(db)
    if OVERVIEW.search(question) and not [t for t, w in terms.items() if w == 1 and t not in VAGUE]:
        _overview(c, run)
        return c.items
    for node in targets[:3]:
        if node.kind == "file":
            c.code("The file", node.path, node.id, 1, len(c.lines(node.id)), 3000)
        elif node.start_line:
            end = node.end_line or node.start_line + 15
            c.code(node.name, node.path, node.file_id, node.start_line, end, 3000)
    tests = bool(re.search(r"\btest", question, re.IGNORECASE))
    spots = _with_neighbours(db, _search(db, run.id, terms, tests))
    best = spots[0].score if spots else 0
    chosen: list[Spot] = []
    for spot in spots:
        if len(chosen) == 9 or spot.score < best * 0.18 or c.left < 1200:
            break
        if any(s.path == spot.path and s.start <= spot.start and spot.end <= s.end for s in chosen):
            continue
        most = 2600 if len(chosen) < 3 else 1300
        if c.code(spot.title, spot.path, spot.file_id, spot.start, spot.end, most):
            chosen.append(spot)
    _between(c, {s.symbol_id for s in chosen if s.symbol_id})
    return c.items


VAGUE = {
    "overview", "purpose", "structure", "architecture", "stack", "summary", "summarise",
    "summarize", "entry", "point", "started", "main", "part", "app", "big", "picture", "tech",
}  # fmt: skip


def _between(c: Collector, ids: set[uuid.UUID], most: int = 14) -> None:
    """How the chosen pieces are linked to each other and to routes."""
    source, target = aliased(Node), aliased(Node)
    rows = c.db.execute(
        select(source, target, Edge, File)
        .join(source, source.id == Edge.source_id)
        .join(target, target.id == Edge.target_id)
        .join(File, File.id == source.file_id)
        .where(
            Edge.type.in_(WORDS),
            or_(
                Edge.source_id.in_(ids) & Edge.target_id.in_(ids),
                Edge.target_id.in_(ids) & Edge.type.in_(("ROUTES_TO", "REQUESTS", "RENDERS")),
            ),
        )
        .order_by(File.path, source.start_line, source.name, target.name, Edge.type)
        .limit(most)
    )
    for a, b, edge, file in rows:
        c.fact(
            f"{a.name} {WORDS[edge.type]} {b.name}{_sure(edge.confidence)}",
            file.path, file.id, edge.evidence[0]["line"],
        )  # fmt: skip


# ---- a feature from its beginning to its end

HOPS = 5
BUSY = 15  # code used from more places than this is a helper, not a step of one feature
# How much of a match's score its neighbours get, along a link and against it.
ALONG = {"CALLS": 0.8, "USES": 0.5, "RENDERS": 0.3, "REQUESTS": 0.95, "ROUTES_TO": 0.95}
AGAINST = {"CALLS": 0.4, "USES": 0.3, "RENDERS": 0.2, "REQUESTS": 0.9, "ROUTES_TO": 0.95}


def _activity(db: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, float]:
    """More for code that does things and calls others, less for types that only describe data."""
    calls = dict(
        db.execute(
            select(CallSite.caller_id, func.count(func.distinct(CallSite.callee)))
            .where(CallSite.caller_id.in_(ids), CallSite.resolution != "external")
            .group_by(CallSite.caller_id)
        ).all()
    )
    kinds = dict(db.execute(select(Symbol.id, Symbol.kind).where(Symbol.id.in_(ids))).all())
    least = {i: 0.8 if kinds.get(i) in ("function", "method") else 0.4 for i in ids}
    return {i: least[i] + 0.2 * math.log2(1 + calls.get(i, 0)) for i in ids}


def for_flow(db: Session, run: AnalysisRun, question: str) -> list[Evidence]:
    """The code that fits the question, and what leads to it and follows from it."""
    targets = [n for n in (_exact(db, run.id, name) for name in _written_names(question)) if n]
    tests = bool(re.search(r"\btest", question, re.IGNORECASE))
    spots = _search(db, run.id, _terms(question), tests)
    best = spots[0].score if spots else 1.0
    active = _activity(db, [s.symbol_id for s in spots[:40] if s.symbol_id])
    scores = {s.symbol_id: s.score * active[s.symbol_id] for s in spots[:40] if s.symbol_id}
    best = max(scores.values(), default=best)
    scores = dict(sorted(scores.items(), key=lambda t: (-t[1], str(t[0])))[:12])
    scores |= {n.id: best * 2 for n in targets if n.kind != "file"}

    frontier = dict(sorted(scores.items(), key=lambda t: -t[1])[:5])
    for _ in range(HOPS):
        source, target = aliased(File), aliased(File)
        from_node, to_node = aliased(Node), aliased(Node)
        rows = db.execute(
            select(Edge.source_id, Edge.target_id, Edge.type, source.path, target.path)
            .join(from_node, from_node.id == Edge.source_id)
            .join(to_node, to_node.id == Edge.target_id)
            .join(source, source.id == from_node.file_id)
            .join(target, target.id == to_node.file_id)
            .where(
                Edge.type.in_(ALONG),
                or_(Edge.source_id.in_(frontier), Edge.target_id.in_(frontier)),
            )
        ).all()
        used = dict(
            db.execute(
                select(Edge.target_id, func.count())
                .where(Edge.target_id.in_({r[1] for r in rows}))
                .group_by(Edge.target_id)
            ).all()
        )
        reached: dict[uuid.UUID, float] = {}
        for a, b, kind, a_path, b_path in rows:
            if a in frontier and not is_test(b_path):
                share = ALONG[kind] * (0.3 if used[b] > BUSY else 1)
                reached[b] = max(reached.get(b, 0), frontier[a] * share)
            if b in frontier and not is_test(a_path) and used[b] <= BUSY:
                reached[a] = max(reached.get(a, 0), frontier[b] * AGAINST[kind])
        better = {i: v for i, v in reached.items() if v > scores.get(i, 0) and v > best * 0.08}
        scores |= better
        frontier = dict(sorted(better.items(), key=lambda t: (-t[1], str(t[0])))[:20])
        if not frontier:
            break

    nodes = db.execute(
        select(Node, File.path).join(File, File.id == Node.file_id).where(Node.id.in_(scores))
    ).all()
    active = _activity(db, [n.id for n, _ in nodes])
    # A match has its activity counted already; what it leads to has not.
    seeds = {s.symbol_id for s in spots[:40]}
    found = [
        Spot(
            n.name,
            path,
            n.file_id,
            n.start_line,
            n.end_line,
            n.id,
            scores[n.id] * (1 if n.id in seeds else active[n.id]),
        )
        for n, path in nodes
        if n.kind != "route" and n.start_line and n.end_line
    ]
    # Code outside of any definition, such as a router table or a socket handler.
    found += [s for s in spots[:12] if not s.symbol_id]
    found.sort(key=lambda s: (-s.score, s.path, s.start, s.end))
    c = Collector(db, left=MAX_CHARS - 1800)  # leaves room for the links
    chosen: list[Spot] = []
    for spot in found:
        if len(chosen) == 14 or c.left < 500:
            break
        if any(s.path == spot.path and s.start <= spot.start and spot.end <= s.end for s in chosen):
            continue
        most = 3000 if len(chosen) < 2 else 1500 if len(chosen) < 5 else 750
        if c.code(spot.title, spot.path, spot.file_id, spot.start, spot.end, most):
            chosen.append(spot)
    c.left += 1800
    _between(c, {s.symbol_id for s in chosen if s.symbol_id}, 24)
    return c.items
