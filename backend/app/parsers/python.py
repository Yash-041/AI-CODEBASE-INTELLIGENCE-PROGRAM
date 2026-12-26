"""Extracts facts from Python source with the standard `ast` module. Nothing is executed."""

import ast
import warnings

from app.parsers.model import Call, Import, ParsedFile, Route, Symbol

MAX_TEXT = 500
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}
ROUTERS = {
    "fastapi.FastAPI": ("fastapi", None),
    "fastapi.APIRouter": ("fastapi", "prefix"),
    "fastapi.routing.APIRouter": ("fastapi", "prefix"),
    "fastapi.applications.FastAPI": ("fastapi", None),
    "flask.Flask": ("flask", None),
    "flask.Blueprint": ("flask", "url_prefix"),
}
DJANGO_ROUTES = {"django.urls.path", "django.urls.re_path", "django.conf.urls.url"}

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef


def parse_python(source: str) -> ParsedFile:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(source)
        return _Extractor().run(tree)
    except SyntaxError as error:
        where = f"line {error.lineno}: " if error.lineno else ""
        return ParsedFile(error=f"{where}{error.msg}"[:MAX_TEXT])
    except RecursionError, MemoryError:
        return ParsedFile(error="The code is nested too deeply to parse.")
    except ValueError as error:
        return ParsedFile(error=str(error)[:MAX_TEXT])


def _dotted(node: ast.AST) -> str:
    """The name being used, as written: "self.repo.find", "build().run", or "?" if unnamed."""
    parts: list[str] = []
    while len(parts) < 100:
        match node:
            case ast.Attribute(value=value, attr=attr):
                parts.append("." + attr)
                node = value
            case ast.Call(func=func):
                parts.append("()")
                node = func
            case ast.Subscript(value=value):
                parts.append("[]")
                node = value
            case ast.Name(id=name):
                parts.append(name)
                break
            case ast.Constant(value=str()) | ast.JoinedStr():
                parts.append("''")
                break
            case _:
                parts.append("?")
                break
    else:
        parts.append("?")
    return "".join(reversed(parts))


def _unparse(node: ast.AST) -> str:
    return ast.unparse(node)[:MAX_TEXT]


def _literal(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value[:MAX_TEXT]
    return None


def _argument(call: ast.Call, index: int, *names: str) -> ast.AST | None:
    if len(call.args) > index:
        return call.args[index]
    return next((k.value for k in call.keywords if k.arg in names), None)


class _Extractor:
    def __init__(self) -> None:
        self.out = ParsedFile()
        self.names: dict[str, str] = {}  # local name -> imported dotted name
        self.routers: dict[str, tuple[str, str]] = {}  # variable -> (framework, prefix)

    def run(self, tree: ast.Module) -> ParsedFile:
        self._find_routers(tree)
        # An explicit stack, because long expressions nest deeper than Python can recurse.
        stack: list[tuple[ast.AST, int | None]] = [(tree, None)]
        while stack:
            node, scope = stack.pop()
            children = [(child, scope) for child in ast.iter_child_nodes(node)]
            match node:
                case ast.FunctionDef() | ast.AsyncFunctionDef() | ast.ClassDef():
                    index = self._add_symbol(node, scope)
                    # Decorators, defaults and base classes run in the enclosing scope.
                    body = {id(statement) for statement in node.body}
                    children = [(c, index if id(c) in body else scope) for c, _ in children]
                case ast.Import() | ast.ImportFrom():
                    self._add_imports(node, scope)
                case ast.Call():
                    callee = _dotted(node.func)
                    if callee != "?":
                        self.out.calls.append(Call(callee[:MAX_TEXT], node.lineno, scope))
                    self._add_django_route(node)
            stack.extend(reversed(children))
        # Decorators come after the body in the tree; put everything back in source order.
        for facts in (self.out.imports, self.out.calls, self.out.routes):
            facts.sort(key=lambda fact: fact.line)
        return self.out

    def _resolve(self, name: str) -> str:
        """Expand the first part of a name using this file's imports."""
        head, dot, rest = name.partition(".")
        return self.names.get(head, head) + dot + rest

    def _find_routers(self, tree: ast.Module) -> None:
        assignments = []
        for node in ast.walk(tree):
            match node:
                case ast.Import(names=names):
                    for item in names:
                        name = item.asname or item.name.partition(".")[0]
                        self.names[name] = item.name if item.asname else name
                case ast.ImportFrom(module=module, names=names, level=level):
                    for item in names:
                        self.names[item.asname or item.name] = (
                            "." * level + f"{module or ''}.{item.name}"
                        )
                case ast.Assign(targets=targets, value=ast.Call() as call):
                    assignments += [(target, call) for target in targets]
                case ast.AnnAssign(target=target, value=ast.Call() as call):
                    assignments.append((target, call))
        for target, call in assignments:
            known = ROUTERS.get(self._resolve(_dotted(call.func)))
            if known:
                framework, option = known
                prefix = next((_literal(k.value) for k in call.keywords if k.arg == option), None)
                self.routers[_dotted(target)] = (framework, prefix or "")

    def _add_symbol(self, node: FunctionNode | ast.ClassDef, scope: int | None) -> int:
        parent = self.out.symbols[scope] if scope is not None else None
        details: dict = {}
        if isinstance(node, ast.ClassDef):
            kind = "class"
            arguments = [_unparse(base) for base in node.bases]
            if arguments:
                details["bases"] = arguments
            arguments = arguments + [
                f"{k.arg}={_unparse(k.value)}" if k.arg else f"**{_unparse(k.value)}"
                for k in node.keywords
            ]
            signature = f"class {node.name}" + (f"({', '.join(arguments)})" if arguments else "")
        else:
            kind = "method" if parent and parent.kind == "class" else "function"
            keyword = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
            returns = f" -> {_unparse(node.returns)}" if node.returns else ""
            signature = f"{keyword} {node.name}({_unparse(node.args)}){returns}"
        if node.decorator_list:
            details["decorators"] = [_unparse(d) for d in node.decorator_list]

        docstring = (ast.get_docstring(node) or "").strip().partition("\n")[0]
        self.out.symbols.append(
            Symbol(
                kind=kind,
                name=node.name,
                qualified_name=f"{parent.qualified_name}.{node.name}" if parent else node.name,
                parent=scope,
                start_line=min([node.lineno, *(d.lineno for d in node.decorator_list)]),
                end_line=node.end_lineno or node.lineno,
                signature=signature[: MAX_TEXT * 2],
                docstring=docstring[:MAX_TEXT] or None,
                details=details,
            )
        )
        index = len(self.out.symbols) - 1
        if kind != "class":
            for decorator in node.decorator_list:
                self._add_decorated_route(decorator, node.name, index)
        return index

    def _add_imports(self, node: ast.Import | ast.ImportFrom, scope: int | None) -> None:
        for item in node.names:
            if isinstance(node, ast.Import):
                found = Import(item.name, None, item.asname, 0, item.lineno, scope)
            else:
                found = Import(
                    node.module or "", item.name, item.asname, node.level, item.lineno, scope
                )
            self.out.imports.append(found)

    def _add_decorated_route(self, decorator: ast.AST, handler: str, symbol: int) -> None:
        if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
            return
        verb = decorator.func.attr
        if verb not in HTTP_METHODS | {"route", "api_route", "websocket"}:
            return
        router = self.routers.get(_dotted(decorator.func.value))
        path = _literal(_argument(decorator, 0, "path", "rule"))
        # Without a known router, only something that looks exactly like a route counts.
        if router is None and not (path or "").startswith("/"):
            return
        framework, prefix = router or (None, "")

        methods = [verb.upper()]
        if verb in ("route", "api_route"):
            option = next((k.value for k in decorator.keywords if k.arg == "methods"), None)
            values = option.elts if isinstance(option, ast.List | ast.Tuple | ast.Set) else []
            named = [m.upper() for m in map(_literal, values) if m]
            methods = named or (["GET"] if option is None else ["ANY"])
        for method in methods:
            self.out.routes.append(
                Route(framework, method, prefix, path, handler, symbol, decorator.lineno)
            )

    def _add_django_route(self, call: ast.Call) -> None:
        if self._resolve(_dotted(call.func)) not in DJANGO_ROUTES:
            return
        view = _argument(call, 1, "view")
        if view is None:
            return
        handler = _dotted(view)
        if self._resolve(handler.removesuffix("()")) in (
            "django.urls.include", "django.conf.urls.include",
        ) or handler == "?":  # fmt: skip
            return
        path = _literal(_argument(call, 0, "route", "regex"))
        self.out.routes.append(
            Route("django", "ANY", "", path, handler[:MAX_TEXT], None, call.lineno)
        )
