"""Golden tests: known source must give exactly these facts."""

from textwrap import dedent

import pytest

from app.parsers.python import parse_python


def parse(source):
    return parse_python(dedent(source).lstrip("\n"))


def test_symbols():
    parsed = parse('''
        import functools

        class Repo(Base, metaclass=Meta):
            """Stores users.

            More text.
            """

            @functools.cache
            def find(self, email: str, *, limit: int = 10) -> "User | None":
                def key(row):
                    return row
                return key

            class Config:
                pass

        async def load(*ids): ...

        if FAST:
            def pick(): ...
        else:
            def pick(): ...
    ''')
    assert [(s.kind, s.qualified_name, s.start_line, s.end_line) for s in parsed.symbols] == [
        ("class", "Repo", 3, 16),
        ("method", "Repo.find", 9, 13),
        ("function", "Repo.find.key", 11, 12),
        ("class", "Repo.Config", 15, 16),
        ("function", "load", 18, 18),
        ("function", "pick", 21, 21),
        ("function", "pick", 23, 23),
    ]
    repo, find, key, *_ = parsed.symbols
    assert repo.signature == "class Repo(Base, metaclass=Meta)"
    assert repo.docstring == "Stores users."
    assert repo.details == {"bases": ["Base"]}
    assert find.signature == "def find(self, email: str, *, limit: int=10) -> 'User | None'"
    assert find.details == {"decorators": ["functools.cache"]}
    assert (repo.parent, find.parent, key.parent) == (None, 0, 1)
    assert parsed.symbols[4].signature == "async def load(*ids)"


def test_imports():
    parsed = parse("""
        import os, numpy.linalg as la
        from . import models
        from ..core.db import (
            get_db as db,
            Session,
        )
        from x import *
        def f():
            import json
    """)
    assert [(i.module, i.name, i.alias, i.level, i.line, i.scope) for i in parsed.imports] == [
        ("os", None, None, 0, 1, None),
        ("numpy.linalg", None, "la", 0, 1, None),
        ("", "models", None, 1, 2, None),
        ("core.db", "get_db", "db", 2, 4, None),
        ("core.db", "Session", None, 2, 5, None),
        ("x", "*", None, 0, 7, None),
        ("json", None, None, 0, 9, 0),
    ]


def test_calls_record_the_enclosing_symbol_and_never_guess():
    parsed = parse("""
        setup()
        @register(name="x")
        def outer(a=default()):
            self.repo.find(a)
            build().run()
            table[0].go()
            ", ".join(sorted(a))
            (lambda: 1)()
            def inner():
                return helper()
            return [inner() for _ in a]
        class C(make_base()):
            attr = field()
    """)
    names = [None, *(s.qualified_name for s in parsed.symbols)]
    calls = [(c.callee, c.line, names[0 if c.scope is None else c.scope + 1]) for c in parsed.calls]
    assert calls == [
        ("setup", 1, None),
        ("register", 2, None),
        ("default", 3, None),
        ("self.repo.find", 4, "outer"),
        ("build().run", 5, "outer"),
        ("build", 5, "outer"),
        ("table[].go", 6, "outer"),
        ("''.join", 7, "outer"),
        ("sorted", 7, "outer"),
        ("helper", 10, "outer.inner"),
        ("inner", 11, "outer"),
        ("make_base", 12, None),
        ("field", 13, "C"),
    ]


def routes(parsed):
    return [(r.framework, r.method, r.prefix, r.path, r.handler, r.line) for r in parsed.routes]


def test_fastapi_routes():
    parsed = parse("""
        import fastapi
        from fastapi import APIRouter as R
        app = fastapi.FastAPI()
        router = R(prefix="/users", tags=["x"])

        @router.get("/{id}")
        @router.head("/{id}")
        def read(id): ...

        @app.api_route("/any", methods=["GET", "POST"])
        async def anything(): ...

        @app.websocket(path="/ws")
        async def ws(): ...

        @router.post(PATH)
        def dynamic(): ...
    """)
    assert routes(parsed) == [
        ("fastapi", "GET", "/users", "/{id}", "read", 6),
        ("fastapi", "HEAD", "/users", "/{id}", "read", 7),
        ("fastapi", "GET", "", "/any", "anything", 10),
        ("fastapi", "POST", "", "/any", "anything", 10),
        ("fastapi", "WEBSOCKET", "", "/ws", "ws", 13),
        ("fastapi", "POST", "/users", None, "dynamic", 16),
    ]
    assert parsed.symbols[parsed.routes[0].symbol].name == "read"


def test_flask_and_django_routes():
    assert routes(
        parse("""
        from flask import Blueprint
        bp = Blueprint("shop", __name__, url_prefix="/shop")
        @bp.route("/cart", methods=("POST",))
        def cart(): ...
        @bp.route("/")
        def index(): ...
    """)
    ) == [
        ("flask", "POST", "/shop", "/cart", "cart", 3),
        ("flask", "GET", "/shop", "/", "index", 5),
    ]
    assert routes(
        parse("""
        from django.urls import include, path
        from . import views
        urlpatterns = [
            path("items/", views.ItemList.as_view()),
            path("about/", views.about, name="about"),
            path("api/", include("api.urls")),
        ]
    """)
    ) == [
        ("django", "ANY", "", "items/", "views.ItemList.as_view()", 4),
        ("django", "ANY", "", "about/", "views.about", 5),
    ]


def test_uncertain_and_lookalike_routes():
    parsed = parse("""
        from .main import app
        from os import path
        @app.get("/imported")
        def a(): ...
        @cache.get("key")
        def b(): ...
        path("x/", y)
    """)
    # The router is defined in another file, so its framework is unknown rather than assumed.
    assert routes(parsed) == [(None, "GET", "", "/imported", "a", 3)]


def test_syntax_error_is_reported_with_its_line():
    parsed = parse('x = 1\nprint "old"\n')
    assert parsed.symbols == []
    assert parsed.error.startswith("line 2:")


@pytest.mark.parametrize(
    "source",
    [
        "(" * 5000,
        "-" * 200_000 + "1",
        "x = " + "+".join(["f()"] * 20_000),
        "a" + ".b" * 50_000 + "()",
    ],
)
def test_hostile_nesting_never_crashes(source):
    parse_python(source)


def test_large_flat_file_keeps_all_calls():
    assert len(parse_python("f()\n" * 20_000).calls) == 20_000
    assert parse_python("").error is None


def test_reads_the_newest_syntax():
    # The parser understands only what its own Python does, so the backend must stay current.
    parsed = parse("""
        type Pair[T] = tuple[T, T]
        def f[T](x: T):
            try:
                g(t"{x}")
            except ValueError, KeyError:
                pass
    """)
    assert parsed.error is None
    assert parsed.calls[0].callee == "g"


def bindings(parsed):
    return [(c.callee, c.binding) for c in parsed.calls]


def test_local_names_and_stated_types():
    parsed = parse("""
        def get(): ...
        client = Client()
        Dep = Annotated[Session, Depends(get)]
        def a(get, repo: "Repo | None", s: Dep, opt: Optional[models.Repo]):
            get()
            repo.find()
            s.add()
            opt.find()
        def b(items):
            get()
            client.send()
            made = Repo()
            made.find()
            twice = Repo()
            twice = other
            twice.find()
            for item in items:
                item.run()
            def helper(): ...
            helper()
            items.sort(key=lambda get: get())
        class C:
            def m(self):
                self.go()
    """)
    assert bindings(parsed) == [
        ("Client", None),
        ("Depends", None),
        ("get", ""),
        ("repo.find", ""),  # a quoted union is not worth guessing at
        ("s.add", "Dep"),
        ("opt.find", "models.Repo"),
        ("get", None),
        ("client.send", "Client"),
        ("Repo", None),
        ("made.find", "Repo"),
        ("Repo", None),
        ("twice.find", ""),
        ("item.run", ""),
        ("helper", None),
        ("items.sort", ""),
        ("get", ""),
        ("self.go", None),
    ]
    assert {n: v.type for n, v in parsed.variables.items()} == {
        "client": "Client", "Dep": "Session",
    }  # fmt: skip


def test_references_attributes_and_constants():
    parsed = parse("""
        from .deps import get_db
        PREFIX = "/api"
        @login_required
        def view(db=Depends(get_db), size=len(PREFIX)): ...
        class Service(Base):
            URL: str = "/v1"
            repo: Repo
            def __init__(self, mail: Mailer, x):
                self.mail = mail
                self.cache = Cache(x)
                run(self.stop, view)
        handlers = {"a": view, "b": unknown}
    """)
    assert [(r.callee, r.line, r.scope) for r in parsed.references] == [
        ("get_db", 4, None),
        ("self.stop", 11, 2),
        ("view", 11, 2),
        ("view", 12, None),
    ]
    service = parsed.symbols[1]
    assert service.attributes == {"URL": "str", "repo": "Repo", "mail": "Mailer", "cache": "Cache"}
    assert service.constants == {"URL": "/v1"}
    assert parsed.variables["PREFIX"].value == "/api"


def test_mounts():
    def mounts(parsed):
        return [(m.router, m.target, m.prefix, m.prefix_name) for m in parsed.mounts]

    fastapi = parse("""
        from fastapi import FastAPI, APIRouter
        app = FastAPI()
        api = APIRouter(prefix="/x")
        api.include_router(users.router, prefix="/users")
        app.include_router(api, prefix=settings.API)
        app.include_router(other)
    """)
    assert mounts(fastapi) == [
        ("api", "users.router", "/users", None),
        ("app", "api", None, "settings.API"),
        ("app", "other", "", None),
    ]
    assert {n: (r.prefix, r.root) for n, r in fastapi.routers.items()} == {
        "app": ("", True), "api": ("/x", False),
    }  # fmt: skip
    django = parse("""
        from django.urls import include, path
        urlpatterns = [path("api/", include("shop.urls")), path("x/", include(router.urls))]
    """)
    assert mounts(django) == [("urlpatterns", "shop.urls", "api/", None)]
