"""Golden tests: known JavaScript and TypeScript must give exactly these facts."""

import time
from textwrap import dedent

import pytest

from app.parsers.javascript import parse_javascript


def parse(source, path="src/file.tsx"):
    return parse_javascript(dedent(source).lstrip("\n"), path)


def symbols(parsed):
    return [(s.kind, s.qualified_name, s.start_line, s.end_line) for s in parsed.symbols]


def routes(parsed):
    return [(r.framework, r.method, r.prefix, r.path, r.handler, r.line) for r in parsed.routes]


def test_symbols():
    parsed = parse("""
        /** Adds numbers.
         *  More text. */
        export async function add(a: number, b = 1): Promise<number> {
          const inner = () => a
          return inner() + b
        }

        @Injectable()
        export default class Repo<T> extends Base<T> implements Store {
          @Log()
          find(id: string) { return this.db.get(id) }
          save = async (x: T) => { x }
          count = 0
        }

        const Card = memo(({ title }: Props) => <h1>{title}</h1>)
        interface Props { title: string }
        type Id = string
        enum Color { Red }
        namespace Util { export function go() {} }
        run(function () {}, { onDone() {} })
    """)
    assert parsed.error is None
    assert symbols(parsed) == [
        ("function", "add", 3, 6),
        ("function", "add.inner", 4, 4),
        ("class", "Repo", 8, 14),
        ("method", "Repo.find", 10, 11),
        ("method", "Repo.save", 12, 12),
        ("function", "Card", 16, 16),
        ("interface", "Props", 17, 17),
        ("type", "Id", 18, 18),
        ("enum", "Color", 19, 19),
        ("namespace", "Util", 20, 20),
        ("function", "Util.go", 20, 20),
    ]
    add, inner, repo, find, _, card, *_ = parsed.symbols
    assert add.docstring == "Adds numbers."
    assert add.signature == "async function add(a: number, b = 1): Promise<number>"
    assert add.details == {"exported": True}
    assert inner.signature == "inner = () =>"
    assert repo.signature == "class Repo<T> extends Base<T> implements Store"
    assert repo.details == {
        "bases": ["Base", "Store"], "decorators": ["Injectable()"], "exported": True,
    }  # fmt: skip
    assert (find.parent, find.details) == (2, {"decorators": ["Log()"]})
    assert card.details == {"component": True}


def test_functions_named_by_assignment():
    parsed = parse(
        """
        export const api = {
          list: () => get("/a"),
          remove(id) { return del(id) },
          nested: { deep: function () {} },
        }
        Foo.prototype.bar = function () {}
        exports.helper = () => 1
        module.exports = { run() {} }
        export default function () {}
    """,
        "a.js",
    )
    assert symbols(parsed) == [
        ("function", "api.list", 2, 2),
        ("function", "api.remove", 3, 3),
        ("function", "api.nested.deep", 4, 4),
        ("function", "Foo.prototype.bar", 6, 6),
        ("function", "helper", 7, 7),
        ("function", "run", 8, 8),
        ("function", "default", 9, 9),
    ]


def test_imports():
    parsed = parse("""
        import React, { useState as useS, type FC } from "react"
        import * as path from 'path'
        import "./side.css"
        const { a, b: c } = require("./lib")
        const fs = require("fs")
        const Page = lazy(() => import("./Page"))
        import old = require("old")
        require(dynamic)
    """)
    assert [(i.module, i.name, i.alias, i.line) for i in parsed.imports] == [
        ("react", "default", "React", 1),
        ("react", "useState", "useS", 1),
        ("react", "FC", None, 1),
        ("path", "*", "path", 2),
        ("./side.css", None, None, 3),
        ("./lib", "a", None, 4),
        ("./lib", "b", "c", 4),
        ("fs", None, "fs", 5),
        ("./Page", None, None, 6),
        ("old", None, "old", 7),
    ]
    assert [c.callee for c in parsed.calls] == ["lazy", "require"]


def test_exports():
    parsed = parse("""
        export const one = 1, { two, x: three } = obj
        export { a as b, c }
        export { default as D } from "./d"
        export * from "./all"
        export * as ns from "./ns"
        export type T = string
        export default thing
        export class K {}
        module.exports = { m, n: o }
        exports.p = q
    """)
    assert [(e.name, e.local_name, e.module, e.line) for e in parsed.exports] == [
        ("one", "one", None, 1),
        ("two", "two", None, 1),
        ("three", "three", None, 1),
        ("b", "a", None, 2),
        ("c", "c", None, 2),
        ("D", "default", "./d", 3),
        ("*", "*", "./all", 4),
        ("ns", "*", "./ns", 5),
        ("T", "T", None, 6),
        ("default", "thing", None, 7),
        ("K", "K", None, 8),
        ("m", "m", None, 9),
        ("n", "o", None, 9),
        ("p", "q", None, 10),
    ]


def test_calls():
    parsed = parse("""
        setup()
        function App() {
          const [x] = useState(0)
          this.repo?.find(x)!.go()
          items[0].run()
          new Foo.Bar(x)
          list.map((i) => format(i))
          return <Layout.Main><Item onClick={() => save()} /><div /></Layout.Main>
        }
    """)
    names = [None, *(s.qualified_name for s in parsed.symbols)]
    calls = [
        (c.kind, c.callee, c.line, names[0 if c.scope is None else c.scope + 1])
        for c in parsed.calls
    ]
    assert calls == [
        ("call", "setup", 1, None),
        ("call", "useState", 3, "App"),
        ("call", "this.repo.find().go", 4, "App"),
        ("call", "this.repo.find", 4, "App"),
        ("call", "items[].run", 5, "App"),
        ("new", "Foo.Bar", 6, "App"),
        ("call", "list.map", 7, "App"),
        ("call", "format", 7, "App"),
        ("jsx", "Layout.Main", 8, "App"),
        ("jsx", "Item", 8, "App"),
        ("call", "save", 8, "App"),
    ]


def test_express_routes():
    parsed = parse(
        """
        const express = require("express")
        const app = express()
        const router = require("express").Router()
        app.get("/a", auth, users.list)
        app.get("env")
        router.route("/b").get(show).post((req, res) => {})
        router.delete(PATH, remove)
        axios.get("/c", config)
    """,
        "server.js",
    )
    assert routes(parsed) == [
        ("express", "GET", "", "/a", "users.list", 4),
        ("express", "GET", "", "/b", "show", 6),
        ("express", "POST", "", "/b", "(inline function)", 6),
        ("express", "DELETE", "", None, "remove", 7),
    ]


def test_nest_next_and_unknown_routes():
    nest = parse(
        """
        import { Controller, Get, Post } from "@nestjs/common"
        @Controller("cats")
        export class Cats {
          @Get(":id")
          one() {}
          @Post()
          add() {}
        }
    """,
        "cats.ts",
    )
    assert routes(nest) == [
        ("nestjs", "GET", "/cats", "/:id", "Cats.one", 4),
        ("nestjs", "POST", "/cats", "", "Cats.add", 6),
    ]
    assert nest.symbols[nest.routes[0].symbol].name == "one"

    source = (
        "export async function GET() {}\nexport const POST = () => {}\nexport const dynamic = 1"
    )
    assert routes(parse(source, "web/src/app/(shop)/api/items/[id]/route.ts")) == [
        ("nextjs", "GET", "", "/api/items/[id]", "GET", 1),
        ("nextjs", "POST", "", "/api/items/[id]", "POST", 2),
    ]
    assert routes(parse("export default function h() {}", "pages/api/user/index.ts")) == [
        ("nextjs", "ANY", "", "/api/user", "h", 1)
    ]
    assert routes(parse("export function GET() {}", "src/other.ts")) == []

    unknown = parse('export default (app) => { app.get("/x", handler) }\nclient.get("/y", handler)')
    assert routes(unknown) == [(None, "GET", "", "/x", "handler", 1)]


def test_syntax_errors_keep_what_was_understood():
    parsed = parse("function ok() {}\nconst = = 3\nfunction also() {}\n", "a.js")
    assert parsed.partial
    assert parsed.error.startswith("line 2:")
    assert [s.name for s in parsed.symbols] == ["ok", "also"]


def test_grammar_follows_the_extension():
    # A type assertion in .ts would be a JSX tag in .tsx.
    assert parse("const a = <string>b; f()", "a.ts").error is None
    assert parse("const a = <b>{f()}</b>", "a.jsx").error is None
    assert parse("", "a.js").error is None


@pytest.mark.parametrize(
    "source",
    [
        "(" * 20_000,
        "a" + ".b()" * 20_000,
        "x = " + "{a:" * 20_000,
        "f(" * 20_000 + ")" * 20_000,
        "<A>" * 10_000,
        "f();" * 50_000,
    ],
)
def test_hostile_input_is_survivable(source):
    started = time.monotonic()
    parse_javascript(source, "a.jsx")
    assert time.monotonic() - started < 10


def test_syntax_the_grammar_does_not_know_yet():
    parsed = parse(
        """
        export type * from "./types"
        const real = await load<
          typeof import("./x")
        >()
        if (!this.ok!(1)) after()
    """,
        "a.ts",
    )
    assert parsed.error is None
    assert [(e.name, e.module) for e in parsed.exports] == [("*", "./types")]
    assert [(c.callee, c.line) for c in parsed.calls] == [("load", 2), ("this.ok", 5), ("after", 5)]


def test_local_names_and_stated_types():
    parsed = parse("""
        const client = new Client()
        const BASE = "/api"
        function get() {}
        function a(get, repo: Repo | null, { b }: Props, n: Map<string, X>) {
          get(); repo.find(); b(); n.get()
        }
        const Page = () => {
          const { data } = useThing()
          const save = () => {}
          const made = new Foo.Bar()
          save(); data.map((x) => x.go()); made.run(); get(); client.send()
          for (const i of data) i.go()
          try { get() } catch (e) { e.log() }
        }
    """)
    assert sorted({(c.callee, c.binding) for c in parsed.calls}, key=str) == [
        ("Client", None),
        ("Foo.Bar", None),
        ("b", ""),
        ("client.send", "Client"),
        ("data.map", "=useThing()"),
        ("e.log", ""),
        ("get", ""),
        ("get", None),
        ("i.go", ""),
        ("made.run", "Foo.Bar"),
        ("n.get", "Map"),
        ("repo.find", "Repo"),
        ("save", None),
        ("useThing", None),
        ("x.go", "=useThing().map()"),
    ]
    assert (parsed.variables["client"].type, parsed.variables["BASE"].value) == ("Client", "/api")


def test_references_and_attribute_types():
    parsed = parse("""
        import { api, Guard } from "./api"
        const Page = () => {
          const save = () => {}
          useMutation({ mutationFn: api.save, onDone: save, other: unknown })
          return <Form onSubmit={save} items={list} />
        }
        class S {
          cache = new Cache()
          readonly log: Logger
          constructor(private repo: Repo, plain: X) { this.x = plain; on(this.stop) }
        }
    """)
    names = [s.name for s in parsed.symbols]
    assert [(r.callee, r.line, names[r.scope]) for r in parsed.references] == [
        ("api.save", 4, "Page"),
        ("save", 4, "Page"),
        ("save", 5, "Page"),
        ("this.stop", 10, "constructor"),
    ]
    assert parsed.symbols[names.index("S")].attributes == {
        "cache": "Cache", "log": "Logger", "repo": "Repo", "x": "X",
    }  # fmt: skip


def test_mounts():
    parsed = parse(
        """
        const express = require("express")
        const app = express()
        const api = express.Router()
        app.use(express.json())
        app.use("/api", auth, api)
        api.use(require("./users"))
        app.use(PREFIX, other.router)
    """,
        "a.js",
    )
    assert [(m.router, m.target, m.prefix, m.prefix_name) for m in parsed.mounts] == [
        ("app", "auth", "/api", None),
        ("app", "api", "/api", None),
        ("api", "require('./users')", "", None),
        ("app", "other.router", None, "PREFIX"),
    ]
    assert {n: r.root for n, r in parsed.routers.items()} == {"app": True, "api": False}
