"""Answers questions about the map on screen, and says which of its boxes the answer is about."""

import re
import uuid
from collections import Counter

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.ai import answers
from app.ai.evidence import MAX_CHARS, SURE, Collector, Evidence, for_question, language
from app.ai.walkthrough import told
from app.api.schemas import MapAnswer
from app.architecture.map import ArchitectureMap, Group, architecture_of
from app.models import AnalysisRun, Edge, File, Node, Repository

TASK = """The developer looks at a map of this architecture: boxes, and arrows from the code that \
depends to what it depends on. The evidence lists the boxes and arrows on screen, then code.
{picked}
Their question: {question}

- "This", "here", "it" or "ye" means {this}, unless the question names something else.
- The first statement is the answer itself, starting with yes or no if they ask so. Then explain \
in at most 5 statements how the boxes work together: what each is responsible for, what goes from \
one to the next, and why. Do not only list files or count links.
- If they assume something that the map or the code does not show, say so first.
- If they ask about a concept, explain it with basis "general", and show where this system uses it.
- Call boxes by their names in a text, never by their keys.
- boxes: the keys of the boxes that the answer is about, at most 6, in the order in which a \
request or the data passes through them. Take the inner box, not also the one around it. Leave it \
empty if no box fits.
- next_questions: up to 2 short questions about this architecture, worded as the developer would \
type them.
- Write everything in {language}, but keep technical terms in English."""

MAX_MAP = 6_000  # characters for the map; the rest is for code
VERBS = {
    "REQUESTS": "sends requests to", "CALLS": "calls", "RENDERS": "renders", "USES": "uses",
    "INHERITS": "inherits from", "IMPORTS": "imports", "CONNECTS": "connects to",
}  # fmt: skip


def _name(group: Group) -> str:
    """With the boxes around it, because labels repeat between applications."""
    above = [g.label for g in group.ancestors() if g.kind != "root"]
    return " / ".join([*reversed(above), group.label])


def _about(key: str, group: Group, is_open: bool) -> str:
    if not group.files:
        return f"{key} is {_name(group)}, a {group.kind} that runs outside this repository"
    if group.kind == "file":
        return f"{key} is {_name(group)}, a file of the layer {group.layer}"
    heavy = sorted(group.files, key=lambda f: (-f.symbols, f.path))[:5]
    layer = f" of the layer {group.layer}" if group.layer else ""
    inside = "; its parts have boxes of their own" if is_open else ""
    names = ", ".join(f.path.rsplit("/", 1)[-1] for f in heavy)
    return f"{key} is {_name(group)}{layer}, {len(group.files)} files such as {names}{inside}"


def _behind(c: Collector, run: AnalysisRun, start: Group, end: Group) -> None:
    """The lines that make one arrow."""
    near, far = aliased(Node), aliased(Node)
    rows = c.db.execute(
        select(Edge, near, far.name, File.path)
        .join(near, near.id == Edge.source_id)
        .join(far, far.id == Edge.target_id)
        .join(File, File.id == near.file_id)
        .where(
            Edge.analysis_run_id == run.id,
            Edge.type.in_(VERBS),
            near.file_id.in_([f.id for f in start.files]),
            far.file_id.in_([f.id for f in end.files]),
            near.file_id != far.file_id,
        )
        .order_by(
            Edge.type == "IMPORTS", Edge.confidence.desc(), Edge.occurrences.desc(), File.path,
            near.start_line, far.name,
        )
        .limit(10)
    ).all()  # fmt: skip
    for edge, source, target, path in rows:
        sure = "" if edge.confidence >= SURE else " (possible, not certain)"
        line = edge.evidence[0]["line"]
        c.fact(f"{source.name} {VERBS[edge.type]} {target}{sure}", path, source.file_id, line)
    for edge, source, _, path in rows[:3]:
        line = edge.evidence[0]["line"]
        c.code("Code behind the arrow", path, source.file_id, max(1, line - 4), line + 8, 900)


def _evidence(
    db: Session,
    run: AnalysisRun,
    found: ArchitectureMap,
    shown: dict[str, tuple[Group, bool]],
    links: dict[tuple[str, str], dict],
    picked: list[str],
    question: str,
    workspace_id: uuid.UUID,
) -> tuple[list[Evidence], dict[str, Group]]:
    """What is known about the boxes, and the key of each box that was listed."""
    c = Collector(db)
    near = {end for link in links if set(link) & set(picked) for end in link}
    order = sorted(shown, key=lambda i: (i not in picked, i not in near))  # keeps the map's order
    keys: dict[str, str] = {}
    for group_id in order:
        # A third is kept for the arrows, without which the boxes say little.
        if c.left < MAX_CHARS - MAX_MAP * 2 // 3:
            c.fact(f"{len(order) - len(keys)} more boxes are on the map than are listed here")
            break
        keys[group_id] = f"box{len(keys) + 1}"
        c.fact(_about(keys[group_id], *shown[group_id]))
    ranked = sorted(
        ((s, t, link) for (s, t), link in links.items() if s in keys and t in keys),
        key=lambda x: (
            not {x[0], x[1]} & set(picked), -x[2]["types"].total(), keys[x[0]], keys[x[1]],
        ),
    )  # fmt: skip
    for source, target, link in ranked:
        if c.left < MAX_CHARS - MAX_MAP:
            break
        kinds = ", ".join(f"{VERBS.get(k, 'uses')} ({n})" for k, n in link["types"].most_common())
        sure = "" if max(link["confidence"].values()) >= SURE else " (possible, not certain)"
        path, file_id, line = link["example"]
        c.fact(
            f"Arrow: {keys[source]} ({shown[source][0].label}) {kinds} "
            f"{keys[target]} ({shown[target][0].label}){sure}, for example in",
            path, file_id, line,
        )  # fmt: skip

    groups = [shown[i][0] for i in picked]
    if len(groups) == 2:
        _behind(c, run, *groups)
    elif groups:
        # What others use most says best what a box is for.
        used = Counter()
        for link in found.links:
            used[link.target] += link.count
        for file in sorted(groups[0].files, key=lambda f: (-used[f.id], f.path))[:3]:
            c.code("The start of a file in the chosen box", file.path, file.id, 1, 40, 1100)
    c.take(for_question(db, run, question, workspace_id))
    return c.items, {key: shown[i][0] for i, key in keys.items()}


def reply(
    db: Session,
    run: AnalysisRun,
    question: str,
    opened: list[str] | None,
    focus: uuid.UUID | None,
    picked: list[str],
    history: list[tuple[str, str]],
    workspace_id: uuid.UUID,
    client: httpx.Client,
) -> MapAnswer:
    repo = db.get(Repository, run.repository_id)
    found = architecture_of(db, run, repo.name)
    target = found.groups.get(str(focus)) if focus else None
    visible = found.visible(found.first_view() if opened is None else opened, target)
    links = found.visible_links(visible)
    shown = {
        v.group.id: (v.group, v.open)
        for v in visible
        if v.group.layer != "tests" or v.group.id in picked
    }
    picked = [i for i in dict.fromkeys(picked) if i in shown]
    evidence, boxes = _evidence(db, run, found, shown, links, picked, question, workspace_id)
    if not boxes:
        return MapAnswer(**answers.nothing_found().model_dump(), boxes=[])

    names = [_name(shown[i][0]) for i in picked]
    this = {0: "the architecture on screen", 1: f"the box {names[0]}" if names else ""}.get(
        len(names), f"the arrow from {' to '.join(names)}"
    )
    task = TASK.format(
        question=question, language=language(question), this=this,
        picked=f"They have chosen {this}." if names else "They have not chosen a box.",
    )  # fmt: skip
    # Not an enum: the service refuses a whole answer that says "Backend" where it wants "box2".
    schema = answers.obj(**answers.REPLY["properties"], boxes=answers.array({"type": "string"}))
    messages = answers.build(repo, run, evidence, task, history)
    result, cached = answers.ask(db, repo.id, messages, schema, client)
    answer = answers.out(result, evidence, cached)

    def named(text: str) -> str:
        """The keys mean nothing to a reader. The model often adds the name itself: box1 (Pages)."""
        text = told(text)
        for key, group in reversed(boxes.items()):
            label = re.escape(group.label)
            text = re.sub(
                rf"`?\b{key}\b`?(\s*\(`?{label}`?\))?", lambda _, name=group.label: name, text
            )
            text = re.sub(rf"(?i)\b({label})\s*\(`?{label}`?\)", r"\1", text)
        return text

    for claim in (c for section in answer.sections for c in section.claims):
        claim.text = named(claim.text)
        for source in claim.sources:
            source.title = named(source.title)
    answer.caveats = [named(x) for x in answer.caveats]
    answer.next_questions = [named(x) for x in answer.next_questions]
    by_name: dict[str, Group] = {}
    # When names repeat, a closed box goes before the open one around it.
    for key, group in sorted(boxes.items(), key=lambda item: shown[item[1].id][1]):
        for name in (key, _name(group), group.label):
            by_name.setdefault(name.casefold(), group)
    about = {}
    for name in result.content["boxes"] if answer.found else []:
        if group := by_name.get(name.strip().casefold()):
            about[group.id] = {"id": group.id, "label": group.label}
    return MapAnswer(**answer.model_dump(), boxes=list(about.values())[:6])
