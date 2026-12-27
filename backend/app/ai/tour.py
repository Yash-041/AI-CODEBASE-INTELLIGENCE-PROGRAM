"""Explains the whole system: what it is for, what each part does, and which features it has.

The parts and their links come from the scan. The model only writes about them.
"""

import re

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import answers
from app.ai.evidence import Collector, Evidence
from app.ai.walkthrough import told
from app.api.schemas import Feature, NamedFile, SystemStory, ToldLink, ToldPart
from app.architecture.parts import Part, System
from app.models import AnalysisRun, File, Node, Repository

TASK = """Explain the architecture of this system to an engineer who opens it for the first time.
The parts and links were found by static analysis; write about these, and add none.
- purpose: two sentences. What people do with this product, then how it is built, in plain words. \
No list of packages.
- parts: one entry for each part key. role: its job in 3 to 7 words. text: two or three \
sentences. Start with what it does for this product, not with where it lives. Then say how the \
work is divided inside it, or for a service what is kept there or asked of it. Name the files that \
matter in `backticks`. Do not write what would happen without it.
- links: one entry for each link in the evidence, with the same two part keys. text: one sentence \
on why the first needs the second, and what goes over.
- features: the 4 to 8 main things that a user of this product can do, most important first. \
title: 2 to 4 words. text: one sentence. question: asks how it works from its start to its \
result, naming it as the code does, such as "How does the login work, from the form to the \
session?". A library has features too: what its callers can do. \
List signing in if there is one, and nothing twice.
- Do not mention the evidence, the scan or the part keys in a text.
- caveats: at most 2, on what the evidence leaves open.
- Write in English."""


def _schema(system: System) -> dict:
    key = {"type": "string", "enum": [part.key for part in system.parts]}
    text = answers.TEXT
    return answers.obj(
        found={"type": "boolean"},
        purpose=text,
        parts=answers.array(answers.obj(part=key, role=text, text=text)),
        links=answers.array(answers.obj(source=key, target=key, text=text)),
        features=answers.array(answers.obj(title=text, text=text, question=text)),
        caveats=answers.array(text),
    )


def _about(part: Part) -> str:
    where = f" in /{part.path}" if part.path else ""
    said = f"Part {part.key} is {part.name}{where}"
    if not part.files:
        used = f". Used in {', '.join(f.path for f in part.used_in[:6])}" if part.used_in else ""
        return f"{said}, which runs outside this repository{used}"
    inside = "; ".join(
        f"{m.name}/ ({len(m.files)}): {', '.join(f.name for f in m.files[:7])}"
        for m in part.modules
    )
    built = f". Uses {', '.join(part.packages)}" if part.packages else ""
    return f"{said}, {len(part.files)} files. Folders: {inside or 'none'}{built}"


def _evidence(db: Session, run: AnalysisRun, system: System) -> list[Evidence]:
    c = Collector(db)
    for part in system.parts:
        c.fact(_about(part))
    names = {part.key: part.name for part in system.parts}
    for link in system.links:
        sure = "" if link.certain else " (possible, not certain)"
        c.fact(
            f"Link: {link.source} ({names[link.source]}) {link.verb} "
            f"{link.target} ({names[link.target]}){sure}"
        )
    routes = db.scalars(
        select(Node.name)
        .where(Node.analysis_run_id == run.id, Node.kind == "route")
        .order_by(Node.name)
        .limit(60)
    ).all()
    if routes:
        c.fact("API routes: " + ", ".join(routes))
    readme = db.scalar(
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
        c.code("The README", readme.path, readme.id, 1, 120, 3200)
    # The heads of the largest files say what they are for.
    heads = [f for part in system.parts for m in part.modules for f in m.files[:3]]
    for file in [*(f for f, _, _ in system.first), *heads]:
        if c.left < 700:
            break
        c.code("The start of a file", file.path, file.id, 1, 12, 480)
    return c.items


def explain(
    db: Session, run: AnalysisRun, system: System, client: httpx.Client | None
) -> SystemStory | None:
    """What was written before, or a new text. Without a client only a kept one is given."""
    evidence = _evidence(db, run, system)
    repo = db.get(Repository, run.repository_id)
    messages = answers.build(repo, run, evidence, TASK)
    asked = answers.ask(db, repo.id, messages, _schema(system), client)
    if not asked:
        return None
    result, _ = asked
    raw, corpus = result.content, answers.shown(evidence).lower()
    dropped, parts, features = 0, {}, []

    def text_of(given: dict) -> str | None:
        """None if it names code that the model was not shown."""
        nonlocal dropped
        text = _named(told(given["text"]), system)
        if text and all(answers.knows(n, corpus) for n in re.findall(r"`([^`]+)`", text)):
            return text
        dropped += 1
        return None

    for given in raw["parts"]:
        if given["part"] not in parts and (text := text_of(given)):
            role = told(given["role"]).replace("`", "").rstrip(".")
            files = _files(text, system)
            parts[given["part"]] = ToldPart(part=given["part"], role=role, text=text, files=files)
    for given in raw["features"][:8]:
        if text := text_of(given):
            title, question = (told(given[k]).replace("`", "") for k in ("title", "question"))
            features.append(Feature(title=title.rstrip("."), text=text, question=question))
    real = {(link.source, link.target) for link in system.links}
    links = [
        ToldLink(source=x["source"], target=x["target"], text=text)
        for x in raw["links"]
        if (x["source"], x["target"]) in real and (text := text_of(x))
    ]
    if not raw["found"] or not parts:
        return None
    return SystemStory(
        purpose=_named(told(raw["purpose"]), system).replace("`", ""),
        parts=list(parts.values()),
        links=links,
        features=features,
        caveats=[_named(told(x), system) for x in answers.clean_lines(raw["caveats"], 2)],
        dropped=dropped,
        model=result.model,
    )


def _named(text: str, system: System) -> str:
    """The keys of the parts mean nothing to a reader."""
    names = {part.key: part.name for part in system.parts}
    text = re.sub(r"\bthe evidence\b", "the code it was shown", text)
    return re.sub(r"`?\b(part\d+)\b`?", lambda m: names.get(m[1], m[1]), text)


def _files(text: str, system: System) -> list[NamedFile]:
    """The files that a text names, if it is clear which ones it means."""
    paths = {f.path: f.id for part in system.parts for f in part.files}
    found = []
    for name in dict.fromkeys(re.findall(r"`([^`\s]+\.\w+)`", text)):
        fits = [p for p in paths if f"/{p}".endswith(f"/{name.strip('/')}")]
        if len(fits) == 1:
            found.append(NamedFile(path=fits[0], file_id=paths[fits[0]]))
    return found
