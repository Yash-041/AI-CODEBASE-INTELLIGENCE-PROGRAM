"""Golden graph tests: small projects must give exactly these links, and no invented ones."""

from textwrap import dedent

import pytest
from sqlalchemy import select
from sqlalchemy.orm import aliased

from app.graph.modules import read_json
from app.models import CallSite, Edge, Import, Node, Route
from app.services.runs import execute_run
from tests.test_api import connect, get_run, start


@pytest.fixture
def build(api, github, queue, db):
    def run(**files: str):
        github.files = {
            path: dedent(text).lstrip("\n").encode() for path, text in files["files"].items()
        }
        analysis = start(api, connect(api)).json()
        execute_run(queue[-1], github.client())
        done = get_run(api, analysis)
        assert done["status"] == "completed", done["error_message"]
        return done

    return run


def links(db, *types):
    source, target = aliased(Node), aliased(Node)
    rows = db.execute(
        select(source.name, Edge.type, target.name, Edge.evidence, Edge.confidence)
        .join(source, source.id == Edge.source_id)
        .join(target, target.id == Edge.target_id)
        .where(Edge.type.in_(types))
    )
    return {(s, kind, t): (e[0]["rule"], e[0]["line"], round(c, 2)) for s, kind, t, e, c in rows}


def calls(db):
    rows = db.execute(select(CallSite).where(CallSite.kind != "ref")).scalars()
    return {(c.callee, c.line): (c.resolution, c.detail) for c in rows}


def test_python_calls(build, db):
    done = build(
        files={
            "app/__init__.py": "",
            "app/db.py": """
                class Base:
                    def save(self): ...
                class Repo(Base):
                    def find(self):
                        self.save()
                        self.missing()
                        return helper()
                def helper(): ...
                def get_db(): ...
            """,
            "app/api.py": """
                import json
                from fastapi import Depends
                from . import db
                from .db import Repo as R, helper
                import app.db

                class Service:
                    repo: R
                    def run(self):
                        self.repo.find()
                        super().run()

                def view(repo: R, helper, d=Depends(db.get_db)):
                    repo.find()
                    repo.save()
                    helper()
                    db.helper()
                    app.db.helper()
                    R().find()
                    json.dumps(1)
                    len([])
                    x = something()
                    x.find()
            """,
        }
    )
    assert links(db, "CALLS", "USES", "INHERITS") == {
        ("Repo", "INHERITS", "Base"): ("same_file", 3, 0.95),
        ("Repo.find", "CALLS", "Base.save"): ("inherited_member", 5, 0.85),
        ("Repo.find", "CALLS", "helper"): ("same_file", 7, 0.95),
        ("Service.run", "CALLS", "Repo.find"): ("attribute_type", 10, 0.75),
        ("app/api.py", "USES", "get_db"): ("module_member", 13, 0.95),
        ("view", "CALLS", "Repo.find"): ("stated_type", 14, 0.85),
        ("view", "CALLS", "Base.save"): ("inherited_member", 15, 0.8),
        ("view", "CALLS", "helper"): ("module_member", 17, 0.95),
        ("view", "CALLS", "Repo"): ("imported_name", 19, 0.95),
    }
    found = calls(db)
    assert found["self.missing", 6] == ("unresolved", "unknown_attribute")
    assert found["helper", 16] == ("unresolved", "local_variable")
    assert found["json.dumps", 20] == ("external", "json")
    assert found["len", 21] == ("external", "builtins")
    assert found["something", 22] == ("unresolved", "unknown_name")
    assert found["x.find", 23] == ("unresolved", "unknown_type")
    graph = done["summary"]["graph"]
    assert graph["calls"]["total"] == sum(
        graph["calls"][k] for k in ("resolved", "external", "unresolved")
    )


def test_python_imports_and_reexports(build, db):
    build(
        files={
            "backend/app/__init__.py": "",
            "backend/app/models/__init__.py": "from .user import *\nfrom .item import Item",
            "backend/app/models/user.py": "class User:\n    @classmethod\n    def make(cls): ...",
            "backend/app/models/item.py": "class Item: ...",
            "backend/tests/test_a.py": """
                from app.models import User, Item
                from app import models
                import nothere
                from .gone import x
                def test_one():
                    User.make()
                    Item()
                    models.User()
            """,
            "other/run.py": "import helper\nhelper.go()",
            "deep/helper.py": "def go(): ...",
        }
    )
    assert links(db, "CALLS") == {
        ("test_one", "CALLS", "User.make"): ("class_member", 6, 0.85),
        ("test_one", "CALLS", "Item"): ("imported_name", 7, 0.95),
        ("test_one", "CALLS", "User"): ("module_member", 8, 0.85),
    }
    rows = db.scalars(select(Import).where(Import.module.in_(["nothere", "gone", "helper"])))
    assert {i.module: (i.resolution, i.detail) for i in rows} == {
        "nothere": ("external", "nothere"),
        "gone": ("unresolved", "module_not_found"),
        "helper": ("external", "helper"),  # one matching name elsewhere is not evidence
    }


def test_script_modules(build, db):
    build(
        files={
            "tsconfig.json": """
                { // comments are allowed
                  "compilerOptions": { "paths": { "@/*": ["./src/*"], }, },
                }
            """,
            "packages/ui/package.json": '{"name": "@acme/ui"}',
            "packages/ui/src/index.ts": """
                export * from './button'
                export { default as Card } from './card'
            """,
            "packages/ui/src/button.tsx": "export const Button = () => <b />",
            "packages/ui/src/card.tsx": "export default function CardImpl() { return <i /> }",
            "src/api.ts": """
                export const api = { list() {}, save: () => {} }
                export class Client { send() {} }
                export const client = new Client()
                export default api
            """,
            "src/legacy.js": "exports.go = () => {}\n",
            "src/single.js": "function run() {}\nmodule.exports = run",
            "src/App.tsx": """
                import React from "react"
                import fs from "node:fs"
                import { Button, Card } from "@acme/ui"
                import main, { api, client } from "@/api"
                import * as all from "./api.js"
                const legacy = require("./legacy")
                const run = require("./single")
                export function App({ list }) {
                  const save = () => api.save()
                  api.list(); client.send(); all.client.send(); main.list()
                  legacy.go(); run(); list(); fetch("/x"); fs.readFile()
                  useMutation({ fn: api.save })
                  return <Card><Button onClick={save} /></Card>
                }
            """,
        }
    )
    assert links(db, "CALLS", "RENDERS", "USES") == {
        ("src/api.ts", "CALLS", "Client"): ("same_file", 3, 0.95),
        ("App.save", "CALLS", "api.save"): ("object_member", 9, 0.95),
        ("App", "CALLS", "api.list"): ("object_member", 10, 0.95),
        ("App", "CALLS", "Client.send"): ("stated_type", 10, 0.8),
        ("App", "CALLS", "go"): ("module_member", 11, 0.95),
        ("App", "CALLS", "run"): ("module_member", 11, 0.95),
        ("App", "USES", "api.save"): ("object_member", 12, 0.95),
        ("App", "RENDERS", "CardImpl"): ("imported_name", 13, 0.9),
        ("App", "RENDERS", "Button"): ("imported_name", 13, 0.9),
        ("App", "USES", "App.save"): ("same_file", 13, 0.95),
    }
    found = calls(db)
    assert found["list", 11] == ("unresolved", "local_variable")
    assert found["fetch", 11] == ("external", "globals")
    assert found["fs.readFile", 11] == ("external", "fs")
    assert found["useMutation", 12] == ("unresolved", "unknown_name")
    imports = links(db, "IMPORTS")
    assert imports["src/App.tsx", "IMPORTS", "src/api.ts"][0] == "path_alias"
    assert imports["src/App.tsx", "IMPORTS", "packages/ui/src/index.ts"][0] == "workspace_package"
    assert ("src/App.tsx", "IMPORTS", "react") in imports


def test_nest_injection_and_inheritance(build, db):
    build(
        files={
            "a.service.ts": "export class A<T> { find() {} }\nexport class B extends A<X> {}",
            "a.controller.ts": """
                import { B } from "./a.service"
                class C {
                  constructor(private readonly b: B) {}
                  get() { return this.b.find() }
                }
            """,
        }
    )
    assert links(db, "CALLS", "INHERITS") == {
        ("B", "INHERITS", "A"): ("same_file", 2, 0.95),
        ("C.get", "CALLS", "A.find"): ("inherited_member", 4, 0.75),
    }


def paths(db):
    return {
        (r.method, r.handler): [(p["path"], p["complete"]) for p in r.full_paths]
        for r in db.scalars(select(Route))
    }


def test_fastapi_paths(build, db):
    build(
        files={
            "app/config.py": """
                class Settings(BaseSettings):
                    API: str = "/api/v1"
                settings = Settings()
            """,
            "app/users.py": """
                from fastapi import APIRouter
                router = APIRouter(prefix="/users")
                @router.get("/{id}")
                def read(): ...
            """,
            "app/lonely.py": """
                from fastapi import APIRouter
                router = APIRouter()
                @router.get("/lonely")
                def lonely(): ...
            """,
            "app/main.py": """
                from fastapi import APIRouter, FastAPI
                from app import users
                from app.config import settings
                api = APIRouter()
                api.include_router(users.router, prefix="/v")
                app = FastAPI()
                app.include_router(api, prefix=settings.API)
                app.include_router(users.router, prefix=dynamic())
                @app.get("/")
                def home(): ...
            """,
        }
    )
    assert paths(db) == {
        ("GET", "read"): [("/api/v1/v/users/{id}", True), ("/{dynamic()}/users/{id}", False)],
        ("GET", "lonely"): [("/lonely", False)],
        ("GET", "home"): [("/", True)],
    }
    route = db.scalar(select(Route).where(Route.handler == "read"))
    assert route.full_paths[0]["via"] == [
        {"file": "app/main.py", "line": 7}, {"file": "app/main.py", "line": 5},
    ]  # fmt: skip
    assert ("GET /api/v1/v/users/{id}", "ROUTES_TO", "read") in links(db, "ROUTES_TO")


def test_express_and_django_paths(build, db):
    build(
        files={
            "server.js": """
                const express = require("express")
                const app = express()
                app.use("/api", require("./routes"))
            """,
            "routes.js": """
                const router = require("express").Router()
                const users = require("./users")
                router.get("/users", users.list)
                module.exports = router
            """,
            "users.js": "exports.list = (req, res) => {}",
            "site/urls.py": """
                from django.urls import include, path
                urlpatterns = [path("shop/", include("site.shop.urls"))]
            """,
            "site/shop/urls.py": """
                from django.urls import path
                from . import views
                urlpatterns = [path("cart/", views.Cart.as_view())]
            """,
            "site/shop/views.py": "class Cart: ...",
        }
    )
    assert paths(db) == {
        ("GET", "users.list"): [("/api/users", True)],
        ("ANY", "views.Cart.as_view()"): [("/shop/cart/", True)],
    }
    assert set(links(db, "ROUTES_TO")) == {
        ("GET /api/users", "ROUTES_TO", "list"),
        ("ANY /shop/cart/", "ROUTES_TO", "Cart"),
    }


def test_cycles_end(build, db):
    build(
        files={
            "a.py": "from b import *\nfrom b import x\nclass A(B): ...\nx()\nA().go()",
            "b.py": "from a import *\nfrom a import x\nclass B(A): ...",
            "a.ts": "export * from './b'\nimport { q } from './b'\nq()",
            "b.ts": "export * from './a'\nexport { q } from './a'",
        }
    )
    assert calls(db)["x", 4] == ("unresolved", "unknown_name")


def test_tolerant_json():
    text = '{"a": "x // not a comment", /* c */ "b": [1, 2,], }'
    assert read_json(text) == {"a": "x // not a comment", "b": [1, 2]}
    assert read_json("nope") == {}


def test_graph_endpoints(build, db, api):
    build(
        files={
            "a.py": """
                from b import helper
                def one():
                    helper()
                    helper()
                    print()
                def two():
                    one()
            """,
            "b.py": "def helper(): ...",
        }
    )
    ids = dict(db.execute(select(Node.name, Node.id)).all())

    url = f"/api/v1/symbols/{ids['one']}"
    helper, _, outside = api.get(url).json()["calls"]
    assert (helper["resolution"], helper["target"]["path"]) == ("resolved", "b.py")
    assert (outside["target"], outside["resolution"]) == (None, "external")

    data = api.get(f"{url}/relationships").json()
    [called_by, defined_by] = data["incoming"]
    assert (called_by["type"], called_by["total"]) == ("CALLS", 1)
    assert called_by["items"][0]["node"]["name"] == "two"
    assert defined_by["items"][0]["node"]["name"] == "a.py"
    [calls_out] = data["outgoing"]
    [link] = calls_out["items"]
    assert (link["occurrences"], [e["line"] for e in link["evidence"]]) == (2, [3, 4])

    only = {"direction": "incoming", "type": "IMPORTS"}
    data = api.get(f"/api/v1/nodes/{ids['b.py']}/relationships", params=only).json()
    assert [i["node"]["name"] for g in data["incoming"] for i in g["items"]] == ["a.py"]
    assert data["outgoing"] == []

    def near(**params):
        params = {"direction": "incoming", "type": "CALLS", **params}
        data = api.get(f"/api/v1/nodes/{ids['helper']}/neighborhood", params=params).json()
        return [n["name"] for n in data["nodes"]], len(data["edges"]), data["truncated"]

    assert near() == (["helper", "one"], 1, False)
    assert near(depth=5) == (["helper", "one", "two"], 2, False)
    assert near(depth=5, limit=2) == (["helper", "one"], 1, True)
    bad = api.get(f"/api/v1/nodes/{ids['helper']}/neighborhood", params={"depth": 99})
    assert bad.status_code == 422


def test_same_name_in_different_callbacks(build, db):
    build(
        files={
            "a.test.ts": """
                describe("one", () => {
                  const make = () => 1
                  class Box { open() {} }
                  it("x", () => { make(); new Box().open() })
                  const box = { shut() {} }
                  box.shut()
                })
                describe("two", () => {
                  function make() {}
                  class Box { open() {} }
                  make(); new Box().open()
                })
                make()
                function outer() {
                  if (1) { const f = () => 1; f() } else { const f = () => 2
                    f() }
                  var g = function () {}
                  { g() }
                }
            """,
        }
    )
    targets = {
        (e["line"], name): start
        for name, start, evidence in db.execute(
            select(Node.name, Node.start_line, Edge.evidence)
            .join(Edge, Edge.target_id == Node.id)
            .where(Edge.type == "CALLS")
        )
        for e in evidence
    }
    assert targets == {
        (4, "make"): 2, (4, "Box"): 3, (4, "Box.open"): 3, (6, "box.shut"): 5,
        (11, "make"): 9, (11, "Box"): 10, (11, "Box.open"): 10,
        (15, "outer.f"): 15, (16, "outer.f"): 15, (18, "outer.g"): 17,
    }  # fmt: skip
    assert calls(db)["make", 13] == ("unresolved", "unknown_name")


def test_static_methods_and_fields(build, db):
    build(
        files={
            "a.ts": """
                class Log {
                  static error() { this.write() }
                  error() { this.write() }
                  static write() {}
                  write() {}
                  debug() {}
                }
                class Quiet extends Log { debug = noop }
                Log.error()
                new Log().error()
                new Quiet().debug()
                new Quiet().error()
            """
        }
    )
    targets = {
        (e["line"], name): start
        for name, start, evidence in db.execute(
            select(Node.name, Node.start_line, Edge.evidence)
            .join(Edge, Edge.target_id == Node.id)
            .where(Edge.type == "CALLS", Node.kind == "method")
        )
        for e in evidence
    }
    assert targets == {
        (2, "Log.write"): 4, (3, "Log.write"): 5,
        (9, "Log.error"): 2, (10, "Log.error"): 3, (12, "Log.error"): 3,
    }  # fmt: skip


def test_requests_to_routes(build, db):
    build(
        files={
            "api/main.py": """
                from fastapi import FastAPI, APIRouter
                app = FastAPI()
                router = APIRouter(prefix="/users")
                @router.get("/")
                def list_users(): ...
                @router.post("/")
                def add_user(): ...
                @router.get("/{user_id}")
                def get_user(user_id): ...
                app.include_router(router, prefix="/api/v1")
            """,
            "web/client.ts": """
                export const list = () => fetch("/api/v1/users?page=1")
                export const add = () => fetch(`${BASE}/api/v1/users`, { method: "POST" })
                export function one(id) { return api.get<User>(`/users/${id}`) }
                export const both = [{ method: "POST", url: "/api/v1/users/" }, { url: "/none" }]
                cache.get("users"); api.get(`/${id}`); api.delete("/users")
                const gen = (o) => (o.client ?? client).get<A, B, C>({ url: "/api/v1/users" })
                export type T = { body?: never; url: "/api/v1/users/{user_id}" }
            """,
            "web/client.test.ts": """
                const server = express()
                server.get("/ping", () => 1)
                fetch("/ping"); api.get("/users/3"); api.post("/users")
            """,
            "web/ping.ts": 'fetch("/ping")',
        }
    )
    assert links(db, "REQUESTS") == {
        ("list", "REQUESTS", "GET /api/v1/users/"): ("same_url", 1, 0.85),
        ("add", "REQUESTS", "POST /api/v1/users/"): ("same_url", 2, 0.75),
        ("one", "REQUESTS", "GET /api/v1/users/{user_id}"): ("url_ending", 3, 0.6),
        ("web/client.ts", "REQUESTS", "POST /api/v1/users/"): ("same_url", 4, 0.85),
        ("gen", "REQUESTS", "GET /api/v1/users/"): ("same_url", 6, 0.85),
        ("web/client.test.ts", "REQUESTS", "GET /ping"): ("same_url", 3, 0.85),
    }


def test_impact(build, db, api):
    build(
        files={
            "shop/__init__.py": "",
            "shop/price.py": """
                class Price:
                    def total(self): ...
                def tax(): ...
            """,
            "shop/cart.py": """
                from shop.price import Price
                def checkout():
                    Price().total()
                def guess(thing):
                    thing.total()
            """,
            "shop/auth.py": """
                from fastapi import Depends
                def current(): ...
                User = Depends(current)
            """,
            "shop/api.py": """
                from fastapi import FastAPI
                from shop.auth import User
                from shop.cart import checkout
                app = FastAPI()
                @app.post("/pay")
                def pay():
                    checkout()
            """,
            "tests/test_cart.py": """
                from shop.cart import checkout
                def test_checkout():
                    checkout()
            """,
        }
    )
    ids = dict(db.execute(select(Node.name, Node.id)).all())

    def impact(name, **params):
        data = api.get(f"/api/v1/nodes/{ids[name]}/impact", params=params).json()
        return data, {n["name"]: n for n in data["nodes"]}

    # Changing a class changes its methods.
    data, found = impact("Price")
    assert {n: v["distance"] for n, v in found.items()} == {
        "checkout": 1,
        "pay": 2,
        "test_checkout": 2,
        "POST /pay": 3,
    }
    assert found["checkout"]["through"] == str(ids["Price"])
    assert found["pay"]["through"] == str(ids["checkout"])
    assert (found["test_checkout"]["test"], found["pay"]["test"]) == (True, False)
    assert found["pay"]["certain"]

    _, found = impact("shop/price.py")
    assert (found["shop/cart.py"]["distance"], found["shop/cart.py"]["certain"]) == (1, True)
    # A file that imports an importing file may not use the changed part.
    assert (found["shop/api.py"]["distance"], found["shop/api.py"]["certain"]) == (2, False)

    # Its own file passes it on, and the files that import that file may use the result.
    _, found = impact("current")
    assert {n: (v["distance"], v["certain"], v["type"]) for n, v in found.items()} == {
        "shop/auth.py": (1, True, "USES"),
        "shop/api.py": (2, False, "IMPORTS"),
    }

    data, _ = impact("Price.total")
    assert data["unlinked_total"] == 1
    assert (data["unlinked"][0]["callee"], data["unlinked"][0]["line"]) == ("thing.total", 5)

    data, found = impact("Price", depth=1)
    assert {n["distance"] for n in data["nodes"]} == {1}
    data, found = impact("Price", limit=1)
    assert (len(found), data["truncated"]) == (1, True)
    assert impact("tax")[0]["nodes"] == []


def test_packages_and_activity(build, api):
    run = build(
        files={
            "a.py": "import fastapi, json, requests\ndef f(): ...\n",
            "b.py": "import requests\n",
        }
    )
    packages = api.get(f"/api/v1/analyses/{run['id']}/packages").json()
    assert packages == [
        {"name": "fastapi", "files": 1, "framework": "FastAPI"},
        {"name": "requests", "files": 2, "framework": None},
    ]
    seen = api.get(f"/api/v1/analyses/{run['id']}/activity").json()
    assert seen["languages"] == [{"name": "Python", "files": 2}]
    assert (seen["symbols"], seen["routes"]) == (1, 0)
    assert {f["path"]: (f["lines"], f["symbols"]) for f in seen["recent"]} == {
        "a.py": (2, 1),
        "b.py": (1, 0),
    }


def test_calls_that_go_outside(build, db):
    build(
        files={
            "package.json": '{"dependencies": {"react": "19", "shop": "1"}}',
            "web/page.tsx": """
                import { useState } from "react"
                import { open } from "shop"
                export function Page({ onClose }) {
                  const [name, setName] = useState("")
                  const cart = open("x")
                  const parts = []
                  setName(name.trim())
                  parts.push(1)
                  cart.add(2)
                  cart.checkout()
                  open("y").then((order) => order.print())
                  onClose()
                }
            """,
            "web/own.ts": "export const own = { checkout() {} }\nexport function setName() {}\n",
            "web/page.test.ts": 'describe("page", () => { expect(1).toBe(1) })',
            "app/__init__.py": "",
            "app/db.py": "from sqlalchemy.orm import sessionmaker\nmake = sessionmaker()\n",
            "app/jobs.py": """
                from sqlalchemy.orm import Session
                from app.db import make

                class User:
                    def check(self): ...

                def run(db: Session):
                    rows = db.query(User).filter().all()
                    rows.sort()
                    ", ".join(rows)
                    make()
                    db.query(User).one().check()
            """,
        }
    )
    found = {callee: outcome for (callee, _), outcome in calls(db).items()}
    react, shop, database = ("external", "react"), ("external", "shop"), ("external", "sqlalchemy")
    assert found["setName"] == react  # although another file has a function of this name
    assert found["cart.add"] == found["open().then"] == found["order.print"] == shop
    assert found["parts.push"] == ("external", "globals")
    assert found["describe"] == found["expect().toBe"] == ("external", "test framework")
    assert found["db.query().filter().all"] == found["make"] == database
    assert found["rows.sort"] == database
    assert found["''.join"] == ("external", "builtins")
    # The repository has methods with these names, so they may be meant.
    assert found["cart.checkout"][0] == found["db.query().one().check"][0] == "unresolved"
    assert found["onClose"] == ("unresolved", "local_variable")


def test_commonjs_objects(build, db):
    build(
        files={
            "index.js": "module.exports = require('./lib/main')",
            "lib/main.js": """
                exports = module.exports = create
                function create() {}
                exports.helper = helper
                function helper() {}
            """,
            "lib/app.js": """
                var app = module.exports = {}
                app.start = function start() { this.configure(); this.missing() }
                app.configure = function configure() {}
            """,
            "use.js": "const main = require('./'); main(); main.helper()",
        }
    )
    found = links(db, "CALLS")
    assert ("use.js", "CALLS", "create") in found and ("use.js", "CALLS", "helper") in found
    assert found["app.start", "CALLS", "app.configure"][0] == "same_object"
    assert calls(db)["this.missing", 2][0] == "unresolved"


def test_a_variable_made_from_itself(build, db):
    build(
        files={
            "a.py": """
                def run(a, b):
                    a = a.go()
                    b = a.go()
                    a = b.go()
                    a.finish_it()
            """,
            "b.js": """
                function run(a) {
                  let b = a.x()
                  a = b.y()
                  b = a.z()
                  b.finish_it()
                }
            """,
        }
    )
    assert {outcome[0] for outcome in calls(db).values()} == {"unresolved"}
