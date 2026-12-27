"""Extracts facts from Python source with the standard `ast` module. Nothing is executed."""

import ast
import re
import warnings

from app.parsers.model import (
    Call,
    Import,
    Mount,
    Origins,
    ParsedFile,
    Route,
    Router,
    Symbol,
    Variable,
)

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

SIMPLE_NAME = re.compile(r"[^\W\d]\w*(?:\.[^\W\d]\w*)*")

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
            case (
                ast.Constant(value=str() | bytes() | int() | float())
                | ast.JoinedStr() | ast.List() | ast.Dict() | ast.Set() | ast.Tuple()
                | ast.ListComp() | ast.DictComp() | ast.SetComp()
            ):  # fmt: skip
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


def _type_name(node: ast.AST | None) -> str:
    """The class named by an annotation: "Repo" for Repo, Repo | None, Optional[Repo], "Repo"."""
    match node:
        case ast.Name() | ast.Attribute():
            name = _dotted(node)
            return name if SIMPLE_NAME.fullmatch(name) else ""
        case ast.Constant(value=str(text)):
            return text if SIMPLE_NAME.fullmatch(text) else ""
        case ast.BinOp(left=left, op=ast.BitOr(), right=ast.Constant(value=None)):
            return _type_name(left)
        case ast.Subscript(value=value, slice=inner):
            wrapper = _dotted(value).rpartition(".")[2]
            if wrapper == "Annotated" and isinstance(inner, ast.Tuple) and inner.elts:
                return _type_name(inner.elts[0])
            if wrapper == "Optional":
                return _type_name(inner)
    return ""


def _value_type(node: ast.AST | None) -> str:
    """The class a value is built from: "Repo" for Repo(...). It may turn out to be a function."""
    if isinstance(node, ast.Call):
        return _type_name(node.func) if isinstance(node.func, ast.Name | ast.Attribute) else ""
    if isinstance(node, ast.Subscript):  # SessionDep = Annotated[Session, ...]
        return _type_name(node)
    return ""


class _Locals(Origins):
    """Names bound inside one function (or module), with their types where the code says so."""

    def __init__(self, owner: ast.AST, parent: _Locals | None, is_method: bool):
        self.parent = parent
        # None marks a nested def, class or import, which is resolved by name instead.
        self.names: dict[str, str | None] = {}
        self.values: dict[str, str] = {}
        self.origins: dict[str, str | None] = {}
        if arguments := getattr(owner, "args", None):
            self._add_arguments(arguments, is_method)
        body = owner.body if isinstance(owner.body, list) else [owner.body]
        stack: list[ast.AST] = list(reversed(body))
        released: set[str] = set()
        while stack:
            node = stack.pop()
            match node:
                case ast.FunctionDef() | ast.AsyncFunctionDef() | ast.ClassDef():
                    self.names[node.name] = None
                    continue
                case ast.Lambda():
                    continue
                case ast.Import(names=names) | ast.ImportFrom(names=names):
                    for item in names:
                        self.names[item.asname or item.name.partition(".")[0]] = None
                    continue
                case ast.Global(names=names) | ast.Nonlocal(names=names):
                    released.update(names)
                case ast.Assign(targets=[ast.Name(id=name)], value=value):
                    self._bind(name, _value_type(value))
                    self._came(node.targets[0], value)
                    if (text := _literal(value)) is not None:
                        self.values[name] = text
                    stack.append(value)
                    continue
                case ast.AnnAssign(target=ast.Name(id=name), annotation=annotation, value=value):
                    self._bind(name, _type_name(annotation))
                    if (text := _literal(value)) is not None:
                        self.values[name] = text
                    if value is not None:
                        self._came(node.target, value)
                        stack.append(value)
                    continue
                case ast.Assign(targets=[ast.Tuple() as target], value=value):
                    self._came(target, value)
                case ast.withitem(context_expr=value, optional_vars=ast.expr() as target):
                    self._came(target, value)
                case (
                    ast.For(target=target, iter=value)
                    | ast.AsyncFor(target=target, iter=value)
                    | ast.comprehension(target=target, iter=value)
                ):
                    self._came(target, value, "[]")
                case ast.Name(id=name, ctx=ast.Store()) | ast.ExceptHandler(name=str(name)):
                    self._bind(name, "")
            stack.extend(ast.iter_child_nodes(node))
        for name in released:
            self.names.pop(name, None)

    def _came(self, target: ast.expr, value: ast.expr, suffix: str = "") -> None:
        if isinstance(value, ast.Await):
            value = value.value
        if isinstance(value, ast.Constant) and value.value is None:
            return
        for name in target.elts if isinstance(target, ast.Tuple) else [target]:
            if isinstance(name, ast.Name):
                self.came_from(name.id, _dotted(value) + suffix)

    def _add_arguments(self, arguments: ast.arguments, is_method: bool) -> None:
        named = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
        for position, argument in enumerate(named):
            if not (is_method and position == 0 and argument.arg in ("self", "cls")):
                self._bind(argument.arg, _type_name(argument.annotation))
        for argument in (arguments.vararg, arguments.kwarg):
            if argument:
                self._bind(argument.arg, "")

    def _bind(self, name: str, type_name: str) -> None:
        if name in self.names and self.names[name] is None:
            return
        if self.names.get(name, type_name) != type_name:
            type_name = ""  # assigned different things
        self.names[name] = type_name

    def lookup(self, name: str) -> str | None:
        scope: _Locals | None = self
        while scope is not None:
            if name in scope.names:
                return scope.names[name]
            scope = scope.parent
        return None


class _Extractor:
    def __init__(self) -> None:
        self.out = ParsedFile()
        self.names: dict[str, str] = {}  # local name -> imported dotted name
        self.routers: dict[str, tuple[str, str]] = {}  # variable -> (framework, prefix)

    def run(self, tree: ast.Module) -> ParsedFile:
        self._find_routers(tree)
        module = _Locals(tree, None, False)
        # An explicit stack, because long expressions nest deeper than Python can recurse.
        stack: list[tuple[ast.AST, int | None, _Locals]] = [(tree, None, module)]
        while stack:
            node, scope, names = stack.pop()
            children = [(child, scope, names) for child in ast.iter_child_nodes(node)]
            match node:
                case ast.FunctionDef() | ast.AsyncFunctionDef() | ast.ClassDef():
                    index = self._add_symbol(node, scope)
                    inner = names
                    if not isinstance(node, ast.ClassDef):
                        is_method = self.out.symbols[index].kind == "method"
                        inner = _Locals(node, names, is_method)
                    # Decorators, defaults and base classes run in the enclosing scope.
                    body = {id(statement) for statement in node.body}
                    children = [
                        (c, index, inner) if id(c) in body else (c, scope, names)
                        for c, _, _ in children
                    ]
                    for decorator in node.decorator_list:
                        self._add_reference(decorator, scope, names)
                case ast.Lambda():
                    inner = _Locals(node, names, False)
                    children = [(c, scope, inner) for c, _, _ in children]
                case ast.Assign() | ast.AnnAssign():
                    self._add_attribute(node, scope, names)
                case ast.Dict(values=values):
                    for value in values:
                        self._add_reference(value, scope, names)
                case ast.Import() | ast.ImportFrom():
                    self._add_imports(node, scope)
                case ast.Call():
                    callee = _dotted(node.func)
                    if callee != "?":
                        binding = names.binding(re.split(r"[.(\[]", callee, maxsplit=1)[0])
                        self.out.calls.append(
                            Call(callee[:MAX_TEXT], node.lineno, scope, binding=binding)
                        )
                    for argument in (*node.args, *(k.value for k in node.keywords)):
                        self._add_reference(argument, scope, names)
                    self._add_django_route(node)
                    self._add_mount(node)
            stack.extend(reversed(children))
        # Decorators come after the body in the tree; put everything back in source order.
        known = self.names.keys() | {s.name for s in self.out.symbols} | {"self", "cls"}
        self.out.references = [
            r for r in self.out.references if r.callee.partition(".")[0] in known
        ]
        self.out.variables = {
            name: Variable(type_name or module.binding(name) or "", module.values.get(name))
            for name, type_name in module.names.items()
            if type_name is not None
        }
        for facts in (self.out.imports, self.out.calls, self.out.references, self.out.routes):
            facts.sort(key=lambda fact: fact.line)
        return self.out

    def _add_reference(self, node: ast.AST, scope: int | None, names: _Locals) -> None:
        """A function or class passed along rather than called, such as Depends(get_db)."""
        if not isinstance(node, ast.Name | ast.Attribute):
            return
        name = _dotted(node)
        if SIMPLE_NAME.fullmatch(name) and names.lookup(name.partition(".")[0]) is None:
            self.out.references.append(Call(name[:MAX_TEXT], node.lineno, scope, "ref"))

    def _add_attribute(
        self, node: ast.Assign | ast.AnnAssign, scope: int | None, names: _Locals
    ) -> None:
        """Types and literal values of class attributes, from the class body or self.x = ..."""
        if scope is None:
            return
        owner = self.out.symbols[scope]
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if len(targets) != 1:
            return
        match targets[0]:
            case ast.Name(id=name) if owner.kind == "class":
                if (text := _literal(node.value)) is not None:
                    owner.constants[name] = text
            case ast.Attribute(value=ast.Name(id="self"), attr=name) if owner.kind == "method":
                owner = self.out.symbols[owner.parent]
            case _:
                return
        type_name = _type_name(getattr(node, "annotation", None)) or _value_type(node.value)
        if not type_name and isinstance(node.value, ast.Name):
            type_name = names.lookup(node.value.id) or ""  # self.repo = repo
        if owner.attributes.setdefault(name, type_name) != type_name:
            owner.attributes[name] = owner.attributes[name] or type_name

    def _add_mount(self, call: ast.Call) -> None:
        if not isinstance(call.func, ast.Attribute):
            return
        if call.func.attr == "include_router":
            target, prefix = _argument(call, 0, "router"), _argument(call, 9, "prefix")
        elif call.func.attr == "register_blueprint":
            target, prefix = _argument(call, 0, "blueprint"), _argument(call, 9, "url_prefix")
        else:
            return
        if isinstance(target, ast.Name | ast.Attribute):
            self._save_mount(_dotted(call.func.value), _dotted(target), prefix, call.lineno)

    def _save_mount(self, router: str, target: str, prefix: ast.AST | None, line: int) -> None:
        text = "" if prefix is None else _literal(prefix)
        name = _unparse(prefix) if text is None else None
        self.out.mounts.append(Mount(router, target, text, name, line))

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
                self.out.routers[_dotted(target)] = Router(framework, prefix or "", option is None)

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
        variable = _dotted(decorator.func.value)
        router = self.routers.get(variable)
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
                Route(framework, method, prefix, path, handler, symbol, decorator.lineno, variable)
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
        ):  # fmt: skip
            included = _literal(view.args[0]) if view.args else None
            if included:
                prefix = _argument(call, 0, "route", "regex")
                self._save_mount("urlpatterns", included, prefix, call.lineno)
            return
        if handler == "?":
            return
        path = _literal(_argument(call, 0, "route", "regex"))
        self.out.routers.setdefault("urlpatterns", Router("django", "", False))
        self.out.routes.append(
            Route("django", "ANY", "", path, handler[:MAX_TEXT], None, call.lineno, "urlpatterns")
        )
