"""Extracts facts from JavaScript and TypeScript with Tree-sitter. Nothing is executed."""

import re
from dataclasses import dataclass, field, replace

import tree_sitter_javascript
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

from app.parsers.model import (
    Call,
    Export,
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
MAX_CHAIN = 50

JAVASCRIPT = Language(tree_sitter_javascript.language())  # includes JSX
TYPESCRIPT = Language(tree_sitter_typescript.language_typescript())
TSX = Language(tree_sitter_typescript.language_tsx())

FUNCTIONS = {"function_expression", "generator_function", "arrow_function"}
DECLARATIONS = {
    "function_declaration": "function",
    "generator_function_declaration": "function",
    "function_signature": "function",
    "class_declaration": "class",
    "abstract_class_declaration": "class",
    "interface_declaration": "interface",
    "type_alias_declaration": "type",
    "enum_declaration": "enum",
    "internal_module": "namespace",
}
CLASS_MEMBERS = {"method_definition", "abstract_method_signature", "method_signature"}
CLASS_FIELDS = {"public_field_definition", "field_definition"}
# Statements that only wrap a declaration, so its comment and position belong to the declaration.
FUNCTION_NODES = FUNCTIONS | {
    "function_declaration", "generator_function_declaration", "method_definition",
}  # fmt: skip
SIMPLE_NAME = re.compile(r"[\w$]+(?:\.#?[\w$]+)*")
WRAPPERS = {
    "export_statement", "lexical_declaration", "variable_declaration", "expression_statement",
    "ambient_declaration",
}  # fmt: skip
TRANSPARENT = {
    "parenthesized_expression", "as_expression", "satisfies_expression", "non_null_expression",
    "await_expression", "type_assertion",
}  # fmt: skip
# Calls that return the function they are given, so it keeps the variable's name.
PASS_THROUGH = {
    f"{prefix}{name}" for prefix in ("", "React.") for name in ("memo", "forwardRef", "useCallback")
} | {"observer"}

# "module:exported name" of things that create a router
ROUTERS = {
    "express:": "express", "express:Router": "express", "fastify:": "fastify",
    "fastify:fastify": "fastify", "fastify:Fastify": "fastify", "hono:Hono": "hono",
    "@koa/router:": "koa", "koa-router:": "koa",
}  # fmt: skip
VERBS = {"get", "post", "put", "patch", "delete", "head", "options", "all"}
NEST_VERBS = {f"@nestjs/common:{verb.capitalize()}": verb for verb in VERBS}
NEXT_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
NEXT_APP = re.compile(r"(?:^|/)app/(?:(.*)/)?route\.[jt]sx?$")
NEXT_PAGES = re.compile(r"(?:^|/)pages/(api(?:/.*)?)\.[jt]sx?$")
REQUIRED = re.compile(r"require\('([^']*)'\)\.?(.*)", re.DOTALL)


# Valid TypeScript that the grammar does not know yet, and an equivalent it does.
EXPORT_TYPE_ALL = re.compile(r"^([ \t]*export[ \t]+)type(?=[ \t]*\*)", re.MULTILINE)
TYPEOF_IMPORT = re.compile(r"(?<=<)\s{0,40}typeof\s{1,40}import\([^()]{0,300}\)\s{0,40}(?=>)")


def _normalize(source: str) -> str:
    """Rewrite unsupported syntax without moving any line."""
    source = EXPORT_TYPE_ALL.sub(r"\1", source)
    return TYPEOF_IMPORT.sub(lambda match: "any" + "\n" * match[0].count("\n"), source)


def parse_javascript(source: str, path: str) -> ParsedFile:
    extension = path.rpartition(".")[2].lower()
    if extension == "tsx":
        language = TSX
    elif extension in ("ts", "mts", "cts"):
        language = TYPESCRIPT
    else:
        language = JAVASCRIPT
    if language is not JAVASCRIPT:
        source = _normalize(source)
    tree = Parser(language).parse(source.encode())
    return _Extractor(path).run(tree.root_node)


def _text(node: Node | None) -> str:
    return node.text.decode(errors="replace") if node is not None and node.text else ""


def _line(node: Node) -> int:
    return node.start_point[0] + 1


def _literal(node: Node | None) -> str | None:
    """A plain string, including a template without substitutions."""
    if node is None or node.type not in ("string", "template_string"):
        return None
    if any(child.type == "template_substitution" for child in node.named_children):
        return None
    return _text(node)[1:-1][:MAX_TEXT]


def _arguments(call: Node) -> list[Node]:
    arguments = call.child_by_field_name("arguments")
    if arguments is None or arguments.type != "arguments":
        return []
    return [a for a in arguments.named_children if a.type != "comment"]


def _unwrap(node: Node | None) -> Node | None:
    while node is not None and node.type in TRANSPARENT and node.named_children:
        # `<T>value` puts the type first; every other wrapper puts the value first.
        node = node.named_children[-1 if node.type == "type_assertion" else 0]
    return node


def _required_module(call: Node) -> str | None:
    """The module in require("x") or import("x")."""
    function = call.child_by_field_name("function")
    if function is None or not (
        function.type == "import"
        or (function.type == "identifier" and _text(function) == "require")
    ):
        return None
    arguments = _arguments(call)
    return _literal(arguments[0]) if arguments else None


def _verb_node(call: Node) -> Node:
    """The `get` in `app.get(...)`."""
    return _unwrap(call.child_by_field_name("function")).child_by_field_name("property")


def _dotted(node: Node | None) -> str:
    """The name being used, as written: "this.repo.find", "build().run", or "?" if unnamed."""
    parts: list[str] = []
    while True:
        node = _unwrap(node)
        if node is None or len(parts) > MAX_CHAIN:
            parts.append("?")
            break
        kind = node.type
        if kind in ("member_expression", "nested_identifier"):
            prop = node.child_by_field_name("property")
            parts.append("." + _text(prop))
            node = node.child_by_field_name("object")
        elif kind == "call_expression":
            if (module := _required_module(node)) is not None:
                parts.append(f"require('{module}')")
                break
            parts.append("()")
            node = node.child_by_field_name("function")
        elif kind == "new_expression" and parts:  # `new Repo().find`
            parts.append("()")
            node = node.child_by_field_name("constructor")
        elif kind == "unary_expression":  # the grammar reads `!a.b!(c)` as `(!a.b!)(c)`
            node = node.child_by_field_name("argument")
        elif kind == "subscript_expression":
            parts.append("[]")
            node = node.child_by_field_name("object")
        elif kind in ("identifier", "this", "super", "import", "type_identifier"):
            parts.append(_text(node))
            break
        elif kind in ("string", "template_string", "array", "regex", "number"):
            parts.append("''")
            break
        else:
            parts.append("?")
            break
    return "".join(reversed(parts))


def _pattern_names(pattern: Node) -> list[tuple[str, str]]:
    """(property, local name) pairs bound by a variable name or destructuring pattern."""
    if pattern.type == "identifier":
        return [(_text(pattern), _text(pattern))]
    found = []
    for item in pattern.named_children:
        target, key = item, None
        if item.type == "pair_pattern":
            key, target = _text(item.child_by_field_name("key")), item.child_by_field_name("value")
        if target is not None and target.type in (
            "object_assignment_pattern",
            "assignment_pattern",
        ):
            target = target.child_by_field_name("left")
        if target is not None and target.type in (
            "identifier", "shorthand_property_identifier_pattern",
        ):  # fmt: skip
            found.append((key or _text(target), _text(target)))
    return found


def _type_name(annotation: Node | None) -> str:
    """The class named by a type annotation: "Repo" for `: Repo`, `: Repo<T>` or `: Repo | null`."""
    if annotation is None:
        return ""
    node = annotation.named_children[0] if annotation.named_children else None
    while node is not None and node.type == "union_type":
        parts = [c for c in node.named_children if _text(c) not in ("null", "undefined")]
        node = parts[0] if len(parts) == 1 else None
    if node is not None and node.type == "generic_type":
        node = node.child_by_field_name("name")
    if node is None or node.type not in ("type_identifier", "nested_type_identifier"):
        return ""
    return _text(node)[:MAX_TEXT]


def _value_type(value: Node | None) -> str:
    """ "Repo" for `new Repo()`."""
    if value is None or value.type != "new_expression":
        return ""
    name = _dotted(value.child_by_field_name("constructor"))
    return name if SIMPLE_NAME.fullmatch(name) else ""


class _Locals(Origins):
    """Names bound inside one function (or the module), with their types where stated."""

    def __init__(self, owner: Node, parent: _Locals | None):
        self.parent = parent
        # None marks a nested function, class or object, which is resolved by name instead.
        self.names: dict[str, str | None] = {}
        self.values: dict[str, str] = {}
        self.origins: dict[str, str | None] = {}
        # A function written as an argument gets its own arguments from whoever it is given to.
        self.caller = ""
        around = owner.parent
        if owner.type in FUNCTIONS and around is not None and around.type == "arguments":
            call = around.parent
            made = call.child_by_field_name("constructor")  # new Promise((resolve) => ...)
            self.caller = _dotted(made) + "()" if made is not None else _dotted(call)
        stack: list[Node] = []
        for child in owner.named_children:
            if child.type == "formal_parameters":
                for parameter in child.named_children:
                    self._add_parameter(parameter)
            elif child.type == "identifier" and owner.type == "arrow_function":
                self._bind(_text(child), "")  # x => ...
                if self.caller:
                    self.came_from(_text(child), self.caller)
            stack.append(child)
        stack.reverse()
        while stack:
            node = stack.pop()
            kind = node.type
            if kind in DECLARATIONS:
                if name := _text(node.child_by_field_name("name")):
                    self.names[name] = None
                continue
            if kind in FUNCTION_NODES or kind in ("class", "formal_parameters"):
                continue
            if kind == "variable_declarator":
                self._add_variable(node)
            elif kind in ("catch_clause", "for_in_statement"):
                field_name = "parameter" if kind == "catch_clause" else "left"
                pattern = node.child_by_field_name(field_name)
                if pattern is not None:
                    for _, local in _pattern_names(pattern):
                        self._bind(local, "")
            stack.extend(reversed(node.named_children))

    def _add_parameter(self, node: Node) -> None:
        pattern = node.child_by_field_name("pattern") or node
        if pattern.type == "assignment_pattern":
            pattern = pattern.child_by_field_name("left") or pattern
        type_name = _type_name(node.child_by_field_name("type"))
        simple = pattern.type == "identifier"
        for _, local in _pattern_names(pattern):
            self._bind(local, type_name if simple else "")
            if self.caller:
                self.came_from(local, self.caller)

    def _add_variable(self, node: Node) -> None:
        pattern, value = node.child_by_field_name("name"), node.child_by_field_name("value")
        if pattern is None:
            return
        value = _unwrap(value)
        if value is not None and value.type == "call_expression":
            wrapped = _dotted(value.child_by_field_name("function")) in PASS_THROUGH
            if wrapped or _required_module(value) is not None:
                for _, local in _pattern_names(pattern):
                    self.names[local] = None
                return
        if pattern.type != "identifier":
            for _, local in _pattern_names(pattern):
                self._bind(local, "")
                if value is not None:
                    self.came_from(local, _dotted(value))
            return
        name = _text(pattern)
        if value is not None and value.type in FUNCTIONS | {"class", "object"}:
            self.names[name] = None
            return
        self._bind(name, _type_name(node.child_by_field_name("type")) or _value_type(value))
        if value is not None and value.type not in ("null", "undefined"):
            self.came_from(name, _dotted(value))
        if (text := _literal(value)) is not None:
            self.values[name] = text

    def _bind(self, name: str, type_name: str) -> None:
        if name in self.names and self.names[name] is None:
            return
        if self.names.get(name, type_name) != type_name:
            type_name = ""
        self.names[name] = type_name

    def lookup(self, name: str) -> str | None:
        scope: _Locals | None = self
        while scope is not None:
            if name in scope.names:
                return scope.names[name]
            scope = scope.parent
        return None


def _doc_line(comment: Node | None, before: Node) -> str | None:
    """First line of a /** comment */ that directly precedes a node."""
    if comment is None or comment.type != "comment":
        return None
    if before.start_point[0] - comment.end_point[0] > 1:
        return None
    text = _text(comment)
    if not text.startswith("/**"):
        return None
    for line in text[3:].removesuffix("*/").split("\n"):
        if cleaned := line.strip().lstrip("*").strip():
            return None if cleaned.startswith("@") else cleaned[:MAX_TEXT]
    return None


@dataclass(frozen=True)
class _Context:
    """What the surrounding statement says about the node inside it."""

    line: int = 0  # 0 means the node's own line
    doc: str | None = None
    decorators: tuple[Node, ...] = ()


@dataclass(frozen=True)
class _Naming:
    kind: str
    name: str
    prefix: str  # e.g. "api." for a function inside `const api = {...}`
    start: Node  # where the signature begins
    context: _Context


@dataclass(frozen=True)
class _Blocks:
    """The innermost nested block and function body around a node, up to the enclosing symbol.
    None means the whole of that symbol, or of the module."""

    block: Node | None = None
    function: Node | None = None

    def inside(self, node: Node, is_symbol: bool) -> _Blocks:
        """The blocks around the children of a node."""
        if is_symbol:
            return _Blocks()
        if node.type in FUNCTION_NODES and (body := node.child_by_field_name("body")):
            return _Blocks(body, body)
        if node.type in ("statement_block", "switch_body") and node != self.function:
            # The body of a named function is the function itself, not a block inside it.
            if self.block is None and node.parent and node.parent.type in FUNCTION_NODES:
                return self
            if node.parent and node.parent.type == "internal_module":
                return self
            return _Blocks(node, self.function)
        return self


@dataclass
class _Extractor:
    path: str
    out: ParsedFile = field(default_factory=ParsedFile)
    # Functions and classes that get their name from the code around them, by node id.
    named: dict[int, _Naming] = field(default_factory=dict)
    imported: dict[str, str] = field(default_factory=dict)  # local name -> "module:name"
    routers: dict[str, str] = field(default_factory=dict)  # variable -> framework
    names: _Locals | None = None  # locals of the function being visited
    blocks: _Blocks = field(default_factory=lambda: _Blocks())
    mount_calls: list[Node] = field(default_factory=list)
    controllers: dict[int, str] = field(default_factory=dict)  # Nest class symbol -> prefix
    route_calls: list[tuple[Node, str]] = field(default_factory=list)
    error_line: int | None = None

    def run(self, root: Node) -> ParsedFile:
        # An explicit stack, because expressions nest deeper than Python can recurse.
        module = _Locals(root, None)
        stack = [(root, None, _Context(), module, _Blocks())]
        while stack:
            node, scope, context, self.names, self.blocks = stack.pop()
            if (node.is_error or node.is_missing) and self.error_line is None:
                self.error_line = _line(node)
            inner = self._visit(node, scope, context)
            names = self.names
            if node.type in FUNCTION_NODES:
                names = _Locals(node, names)
            children = self._children(node, scope, inner, context)
            blocks = self.blocks.inside(node, inner != scope)
            stack.extend((*child, names, blocks) for child in reversed(children))

        # A chain such as route("/x").get(a).post(b) is nested inside out; restore its order.
        self.route_calls.sort(key=lambda item: _verb_node(item[0]).start_byte)
        for call, verb in self.route_calls:
            self._add_router_route(call, verb)
        self._add_next_routes()
        for call in self.mount_calls:
            self._add_mounts(call)
        known = self.imported.keys() | {"this"}
        known |= {s.qualified_name.partition(".")[0] for s in self.out.symbols}
        known |= {s.name for s in self.out.symbols}
        self.out.references = [
            r for r in self.out.references if r.callee.partition(".")[0] in known
        ]
        self.out.variables = {
            name: Variable(type_name or module.binding(name) or "", module.values.get(name))
            for name, type_name in module.names.items()
            if type_name is not None
        }
        exported = {e.local_name for e in self.out.exports if e.module is None}
        for symbol in self.out.symbols:
            if symbol.qualified_name in exported and symbol.parent is None and not symbol.block:
                symbol.details["exported"] = True
        out = self.out
        for facts in (out.imports, out.exports, out.calls, out.references, out.routes):
            facts.sort(key=lambda fact: fact.line)
        if root.has_error:
            self.out.partial = True
            self.out.error = f"line {self.error_line or 1}: syntax not understood"
        return self.out

    def _children(self, node: Node, scope: int | None, inner: int | None, context: _Context):
        result = []
        previous: Node | None = None
        decorators: list[Node] = []
        for child in node.named_children:
            if child.type == "decorator":
                decorators.append(child)
                result.append((child, scope, _Context()))  # runs in the enclosing scope
                continue
            if child.type == "comment":
                previous = child
                continue
            if node.type in WRAPPERS:
                own = replace(
                    context,
                    line=context.line or _line(node),
                    decorators=(*context.decorators, *decorators),
                )
            elif node.type in ("program", "class_body", "statement_block"):
                first = decorators[0] if decorators else child
                own = _Context(
                    _line(first) if decorators else 0,
                    _doc_line(previous, first),
                    tuple(decorators),
                )
            else:
                own = _Context()
            result.append((child, inner, own))
            previous, decorators = child, []
        return result

    def _visit(self, node: Node, scope: int | None, context: _Context) -> int | None:
        """Record the facts at one node. Returns the scope for its children."""
        kind = node.type
        if naming := self.named.pop(node.id, None):
            return self._add_symbol(node, scope, naming)
        if kind in DECLARATIONS:
            name = _text(node.child_by_field_name("name"))
            if name:
                naming = _Naming(DECLARATIONS[kind], name.strip("'\""), "", node, context)
                return self._add_symbol(node, scope, naming)
        elif kind == "variable_declarator":
            self._visit_variable(node, scope, context)
        elif kind == "assignment_expression":
            self._visit_assignment(node, scope, context)
        elif kind == "class_body":
            self._name_members(node, None if scope is None else self.out.symbols[scope])
        elif kind == "export_statement":
            self._visit_export(node, context)
        elif kind == "import_statement":
            self._visit_import(node, scope)
        elif kind == "call_expression":
            self._visit_call(node, scope)
        elif kind == "new_expression":
            self._add_call(node, node.child_by_field_name("constructor"), scope, "new")
        elif kind in ("jsx_opening_element", "jsx_self_closing_element"):
            name = node.child_by_field_name("name")
            # Lowercase tags are plain HTML elements.
            if name is not None and ("." in _text(name) or _text(name)[:1].isupper()):
                self._add_call(node, name, scope, "jsx")
        elif kind == "pair":
            self._add_reference(node.child_by_field_name("value"), scope)
        elif kind == "shorthand_property_identifier":
            self._add_reference(node, scope)
        elif kind == "jsx_expression" and node.named_children:
            self._add_reference(node.named_children[0], scope)
        elif kind == "decorator" and node.named_children:
            self._add_reference(node.named_children[0], scope)
        if kind.startswith("jsx_") and scope is not None:
            symbol = self.out.symbols[scope]
            if symbol.kind == "function" and symbol.name[:1].isupper():
                symbol.details["component"] = True
        return scope

    def _add_reference(self, node: Node | None, scope: int | None) -> None:
        """A function or class passed along rather than called, such as onClick={save}."""
        if node is None or node.type not in (
            "identifier", "member_expression", "shorthand_property_identifier",
        ):  # fmt: skip
            return
        name = _text(node) if node.type == "shorthand_property_identifier" else _dotted(node)
        if SIMPLE_NAME.fullmatch(name) and self.names.lookup(name.partition(".")[0]) is None:
            self.out.references.append(Call(name[:MAX_TEXT], _line(node), scope, "ref"))

    # ---- symbols

    def _visible_block(self, start: Node) -> tuple[int, int] | None:
        if start.type == "assignment_expression":
            return None  # assigned to something that may be declared further out
        is_var = start.parent is not None and start.parent.type == "variable_declaration"
        block = self.blocks.function if is_var else self.blocks.block
        return block and (_line(block), block.end_point[0] + 1)

    def _add_symbol(self, node: Node, scope: int | None, naming: _Naming) -> int:
        parent = self.out.symbols[scope] if scope is not None else None
        qualified = f"{naming.prefix}{naming.name}"
        details: dict = {}
        decorators = [*naming.context.decorators]
        decorators += [c for c in node.named_children if c.type == "decorator"]
        if decorators:
            details["decorators"] = [_text(d)[1:][:MAX_TEXT] for d in decorators]
        if naming.kind == "method" and any(c.type == "static" for c in naming.start.children):
            details["static"] = True
        if naming.kind == "class" and (bases := self._bases(node)):
            details["bases"] = bases

        self.out.symbols.append(
            Symbol(
                kind=naming.kind,
                name=naming.name[:MAX_TEXT],
                qualified_name=(f"{parent.qualified_name}.{qualified}" if parent else qualified)[
                    :MAX_TEXT
                ],
                parent=scope,
                start_line=naming.context.line or _line(naming.start),
                end_line=node.end_point[0] + 1,
                signature=self._signature(node, naming.start),
                docstring=naming.context.doc,
                details=details,
                block=self._visible_block(naming.start),
            )
        )
        index = len(self.out.symbols) - 1
        self._add_nest_facts(index, scope, decorators)
        return index

    @staticmethod
    def _bases(node: Node) -> list[str]:
        heritage = next((c for c in node.named_children if c.type == "class_heritage"), None)
        if heritage is None:
            return []
        names = []
        for clause in heritage.named_children:
            if clause.type in ("extends_clause", "implements_clause"):
                items = [c for c in clause.named_children if c.type != "type_arguments"]
            else:  # JavaScript puts the expression directly inside
                items = [clause]
            for item in items:
                if item.type == "generic_type":
                    item = item.child_by_field_name("name") or item
                names.append(_text(item)[:MAX_TEXT])
        return names

    @staticmethod
    def _signature(node: Node, start: Node) -> str:
        body = node.child_by_field_name("body") or (
            node.child_by_field_name("value") if node.type == "type_alias_declaration" else None
        )
        first = next((c for c in start.children if c.type != "decorator"), start)
        end = body.start_byte if body is not None else node.end_byte
        # Slice the parent text rather than re-reading the file.
        raw = (start.text or b"")[first.start_byte - start.start_byte : end - start.start_byte]
        text = " ".join(raw[:4000].decode(errors="replace").split())
        return text.removesuffix("=").strip()[: MAX_TEXT * 2]

    def _name_value(
        self, value: Node | None, name: str, prefix: str, start: Node, context: _Context
    ) -> None:
        """Give a function, class, or the functions inside an object literal their names."""
        work = [(value, name, prefix, start, context)]
        while work:
            value, name, prefix, start, context = work.pop()
            value = _unwrap(value)
            for _ in range(5):  # memo(forwardRef(...))
                if value is None or value.type != "call_expression":
                    break
                arguments = _arguments(value)
                if (
                    not arguments
                    or _dotted(value.child_by_field_name("function")) not in PASS_THROUGH
                ):
                    break
                value = _unwrap(arguments[0])
            if value is None:
                continue
            if value.type in FUNCTIONS:
                self.named[value.id] = _Naming("function", name, prefix, start, context)
            elif value.type == "class":
                self.named[value.id] = _Naming("class", name, prefix, start, context)
            elif value.type == "object":
                inner = f"{prefix}{name}." if name else prefix
                previous = None
                for member in value.named_children:
                    if member.type == "comment":
                        previous = member
                        continue
                    own = _Context(doc=_doc_line(previous, member))
                    previous = member
                    if member.type == "method_definition":
                        key = _text(member.child_by_field_name("name"))
                        self.named[member.id] = _Naming("function", key, inner, member, own)
                    elif member.type == "pair" and len(inner) < MAX_TEXT:
                        key = _text(member.child_by_field_name("key")).strip("'\"")
                        work.append((member.child_by_field_name("value"), key, inner, member, own))

    @staticmethod
    def _add_member_types(owner: Symbol, member: Node, name: str) -> None:
        """Types of class attributes, from fields and `constructor(private repo: Repo)`."""
        if member.type in CLASS_FIELDS:
            value = _unwrap(member.child_by_field_name("value"))
            type_name = _type_name(member.child_by_field_name("type")) or _value_type(value)
            if value is None or value.type not in FUNCTIONS:
                owner.attributes[name] = type_name  # "" when unknown; it still hides a base's
            if (text := _literal(value)) is not None:
                owner.constants[name] = text
        elif member.type == "method_definition" and name == "constructor":
            parameters = member.child_by_field_name("parameters")
            for parameter in parameters.named_children if parameters else ():
                if any(
                    c.type in ("accessibility_modifier", "readonly") for c in parameter.children
                ):
                    pattern = parameter.child_by_field_name("pattern")
                    type_name = _type_name(parameter.child_by_field_name("type"))
                    if type_name and pattern is not None:
                        owner.attributes[_text(pattern)] = type_name

    def _name_members(self, body: Node, owner: Symbol | None) -> None:
        previous, decorators = None, []
        for member in body.named_children:
            if member.type == "decorator":
                decorators.append(member)
                continue
            if member.type == "comment":
                previous = member
                continue
            first = decorators[0] if decorators else member
            context = _Context(_line(first), _doc_line(previous, first), tuple(decorators))
            previous, decorators = member, []
            name = _text(
                member.child_by_field_name("name") or member.child_by_field_name("property")
            )
            if owner is not None:
                self._add_member_types(owner, member, name)
            if member.type in CLASS_MEMBERS:
                self.named[member.id] = _Naming("method", name, "", member, context)
            elif member.type in CLASS_FIELDS:
                value = _unwrap(member.child_by_field_name("value"))
                if value is not None and value.type in FUNCTIONS:
                    self.named[value.id] = _Naming("method", name, "", member, context)

    def _visit_variable(self, node: Node, scope: int | None, context: _Context) -> None:
        name, value = node.child_by_field_name("name"), node.child_by_field_name("value")
        if name is None or value is None:
            return
        value = _unwrap(value)
        if value.type == "call_expression" and (module := _required_module(value)) is not None:
            if name.type == "identifier":
                self._add_import(value, module, None, _text(name), scope)
            else:
                for key, local in _pattern_names(name):
                    self._add_import(value, module, key, None if key == local else local, scope)
            return
        if name.type == "identifier":
            self._name_value(value, _text(name), "", node, context)
            self._note_router(_text(name), value)

    def _visit_assignment(self, node: Node, scope: int | None, context: _Context) -> None:
        left, value = node.child_by_field_name("left"), _unwrap(node.child_by_field_name("right"))
        target = _dotted(left)
        if value is None or "?" in target or "[" in target or "(" in target:
            return
        self._note_router(target, value)
        if target.startswith("this.") and target.count(".") == 1 and scope is not None:
            parent = self.out.symbols[scope].parent  # this.repo = repo, inside a method
            if self.out.symbols[scope].kind == "method" and parent is not None:
                type_name = _value_type(value)
                if value.type == "identifier":
                    type_name = self.names.lookup(_text(value)) or ""
                if type_name:
                    self.out.symbols[parent].attributes.setdefault(target[5:], type_name)
        name = target
        if scope is None and target == "module.exports":
            name = ""
            self._export_object(value, node)
        elif scope is None and target.startswith(("module.exports.", "exports.")):
            name = target.partition("exports.")[2]
            self._add_export(name, _text(value) if value.type == "identifier" else name, None, node)
        name = name.removeprefix("this.")
        prefix, dot, last = name.rpartition(".")
        if value.type != "object" and not last:
            last = "module.exports"
        self._name_value(value, last, prefix + dot, node, context)

    # ---- imports and exports

    def _add_import(
        self, node: Node, module: str, name: str | None, alias: str | None, scope: int | None
    ) -> None:
        self.out.imports.append(Import(module, name, alias, 0, _line(node), scope))
        if local := alias or name:
            whole = name in (None, "default", "*")
            self.imported[local] = f"{module}:{'' if whole else name}"

    def _visit_import(self, node: Node, scope: int | None) -> None:
        clause = next((c for c in node.named_children if c.type == "import_clause"), None)
        required = next((c for c in node.named_children if c.type == "import_require_clause"), None)
        if required is not None:  # import x = require("y")
            module = _literal(required.child_by_field_name("source"))
            local = next(
                (_text(c) for c in required.named_children if c.type == "identifier"), None
            )
            if module is not None:
                self._add_import(node, module, None, local, scope)
            return
        module = _literal(node.child_by_field_name("source"))
        if module is None:
            return
        if clause is None:
            self._add_import(node, module, None, None, scope)
            return
        for item in clause.named_children:
            if item.type == "identifier":
                self._add_import(item, module, "default", _text(item), scope)
            elif item.type == "namespace_import":
                self._add_import(item, module, "*", _text(item.named_children[0]), scope)
            elif item.type == "named_imports":
                for spec in item.named_children:
                    if spec.type == "import_specifier":
                        alias = _text(spec.child_by_field_name("alias")) or None
                        name = _text(spec.child_by_field_name("name"))
                        self._add_import(spec, module, name, alias, scope)

    def _add_export(self, name: str, local: str | None, module: str | None, node: Node) -> None:
        self.out.exports.append(Export(name, local, module, _line(node)))

    def _export_object(self, value: Node, node: Node) -> None:
        """module.exports = value"""
        if value.type == "call_expression" and (module := _required_module(value)) is not None:
            self._add_export("module.exports", "*", module, node)
            return
        if value.type != "object":
            local = _text(value) if value.type == "identifier" else "module.exports"
            self._add_export("module.exports", local, None, node)
            return
        for member in value.named_children:
            if member.type == "shorthand_property_identifier":
                self._add_export(_text(member), _text(member), None, member)
            elif member.type == "method_definition":
                name = _text(member.child_by_field_name("name"))
                self._add_export(name, name, None, member)
            elif member.type == "pair":
                name = _text(member.child_by_field_name("key")).strip("'\"")
                target = member.child_by_field_name("value")
                is_name = target is not None and target.type == "identifier"
                self._add_export(name, _text(target) if is_name else name, None, member)

    def _visit_export(self, node: Node, context: _Context) -> None:
        module = _literal(node.child_by_field_name("source"))
        tokens = {child.type for child in node.children}
        clause = next((c for c in node.named_children if c.type == "export_clause"), None)
        if clause is not None:
            for spec in clause.named_children:
                if spec.type == "export_specifier":
                    local = _text(spec.child_by_field_name("name"))
                    name = _text(spec.child_by_field_name("alias")) or local
                    self._add_export(name, local, module, spec)
            return
        if module is not None:
            space = next((c for c in node.named_children if c.type == "namespace_export"), None)
            name = _text(space.named_children[0]) if space and space.named_children else "*"
            self._add_export(name, "*", module, node)
            return

        declaration = node.child_by_field_name("declaration")
        if declaration is not None:
            if declaration.type in ("lexical_declaration", "variable_declaration"):
                for item in declaration.named_children:
                    pattern = item.child_by_field_name("name")
                    if pattern is not None:
                        for _, local in _pattern_names(pattern):
                            self._add_export(local, local, None, node)
                return
            local = _text(declaration.child_by_field_name("name"))
            if local:
                self._add_export("default" if "default" in tokens else local, local, None, node)
            return

        value = _unwrap(node.child_by_field_name("value"))
        if value is not None:  # export default <expression>
            local = _text(value) if value.type == "identifier" else "default"
            self._add_export("default", local, None, node)
            own = replace(context, line=context.line or _line(node))
            self._name_value(value, "" if value.type == "object" else "default", "", value, own)
        elif "=" in tokens and node.named_children:  # export = value
            self._add_export("module.exports", _dotted(node.named_children[-1]), None, node)

    # ---- calls and routes

    def _add_call(self, node: Node, target: Node | None, scope: int | None, kind: str) -> None:
        callee = _text(target) if kind == "jsx" else _dotted(target)
        if callee != "?":
            binding = self.names.binding(re.split(r"[.(\[]", callee, maxsplit=1)[0])
            self.out.calls.append(Call(callee[:MAX_TEXT], _line(node), scope, kind, binding))
        for argument in _arguments(node):
            self._add_reference(argument, scope)

    def _visit_call(self, node: Node, scope: int | None) -> None:
        if (module := _required_module(node)) is not None:
            # `const x = require("y")` was already recorded with its name.
            if not any(
                i.module == module and i.line == _line(node) for i in self.out.imports[-20:]
            ):
                self._add_import(node, module, None, None, scope)
            return
        function = _unwrap(node.child_by_field_name("function"))
        self._add_call(node, function, scope, "call")
        if function is not None and function.type == "member_expression":
            verb = _text(function.child_by_field_name("property"))
            if verb in VERBS:
                self.route_calls.append((node, verb))
            elif verb in ("use", "route"):
                self.mount_calls.append(node)

    def _resolve(self, callee: str) -> str:
        """ "express.Router" -> "express:Router", using this file's imports."""
        if match := REQUIRED.fullmatch(callee):
            return f"{match[1]}:{match[2]}"
        head, _, rest = callee.partition(".")
        base = self.imported.get(head)
        if base is None:
            return callee
        return base + rest if base.endswith(":") or not rest else f"{base}.{rest}"

    def _note_router(self, name: str, value: Node) -> None:
        if value.type in ("call_expression", "new_expression"):
            field_name = "function" if value.type == "call_expression" else "constructor"
            created = _dotted(value.child_by_field_name(field_name))
            if framework := ROUTERS.get(self._resolve(created)):
                self.routers[name] = framework
                root = not created.endswith("Router") and framework != "koa"
                self.out.routers[name] = Router(framework, "", root)

    def _add_mounts(self, call: Node) -> None:
        """app.use("/api", auth, router): any argument may turn out to be a router."""
        function = _unwrap(call.child_by_field_name("function"))
        router = _dotted(function.child_by_field_name("object"))
        verb = _text(function.child_by_field_name("property"))
        if router not in self.routers or (verb == "route" and self.routers[router] != "hono"):
            return
        arguments = _arguments(call)
        prefix: str | None = ""
        prefix_name = None
        if len(arguments) > 1 and arguments[0].type not in FUNCTIONS:
            prefix = _literal(arguments[0])
            if prefix is None:
                prefix_name = _text(arguments[0])[:MAX_TEXT]
            arguments = arguments[1:]
        for argument in arguments:
            target = _dotted(argument)
            if SIMPLE_NAME.fullmatch(target) or REQUIRED.fullmatch(target):
                self.out.mounts.append(Mount(router, target, prefix, prefix_name, _line(call)))

    def _add_router_route(self, call: Node, verb: str) -> None:
        function = _unwrap(call.child_by_field_name("function"))
        receiver = _unwrap(function.child_by_field_name("object"))
        arguments = _arguments(call)
        path_node = None
        # router.route("/x").get(a).post(b)
        for _ in range(12):
            if receiver is None or receiver.type != "call_expression":
                break
            function = _unwrap(receiver.child_by_field_name("function"))
            if function is None or function.type != "member_expression":
                return
            prop = _text(function.child_by_field_name("property"))
            chained = _arguments(receiver)
            receiver = _unwrap(function.child_by_field_name("object"))
            if prop == "route" and chained:
                path_node = chained[0]
                break
            if prop not in VERBS:
                return
        if path_node is None:
            if len(arguments) < 2:  # app.get("setting") only reads a value
                return
            path_node, arguments = arguments[0], arguments[1:]
        if not arguments:
            return

        name = _dotted(receiver)
        framework = self.routers.get(name)
        path = _literal(path_node)
        # Without a known router, HTTP clients look the same, so accept only the usual names.
        if framework is None and (
            name.rpartition(".")[2] not in ("app", "router", "server")
            or not (path or "").startswith("/")
        ):
            return
        handler = arguments[-1]
        label = "(inline function)" if handler.type in FUNCTIONS else _dotted(handler)[:MAX_TEXT]
        line = _line(_verb_node(call))
        method = "ANY" if verb == "all" else verb.upper()
        self.out.routes.append(Route(framework, method, "", path, label, None, line, name))

    def _add_nest_facts(self, index: int, scope: int | None, decorators: list[Node]) -> None:
        for decorator in decorators:
            call = next((c for c in decorator.named_children if c.type == "call_expression"), None)
            if call is None:
                continue
            name = self._resolve(_dotted(call.child_by_field_name("function")))
            arguments = _arguments(call)
            argument = arguments[0] if arguments else None
            if argument is not None and argument.type == "object":
                argument = next(
                    (
                        pair.child_by_field_name("value")
                        for pair in argument.named_children
                        if pair.type == "pair" and _text(pair.child_by_field_name("key")) == "path"
                    ),
                    None,
                )
            literal = _literal(argument)
            path = "/" + literal.strip("/") if literal and literal.strip("/") else ""
            if name == "@nestjs/common:Controller":
                self.controllers[index] = path
            elif name in NEST_VERBS and scope in self.controllers:
                verb = NEST_VERBS[name]
                known = argument is None or literal is not None
                self.out.routes.append(
                    Route(
                        "nestjs",
                        "ANY" if verb == "all" else verb.upper(),
                        self.controllers[scope],
                        path if known else None,
                        self.out.symbols[index].qualified_name,
                        index,
                        _line(decorator),
                    )
                )

    def _add_next_routes(self) -> None:
        """Next.js takes the URL from the file's location."""
        if match := NEXT_APP.search(self.path):
            folders = [
                part
                for part in (match[1] or "").split("/")
                if part and not (part.startswith("(") and part.endswith(")"))
            ]
            url, methods = "/" + "/".join(folders), NEXT_METHODS
        elif match := NEXT_PAGES.search(self.path):
            url, methods = "/" + match[1].removesuffix("/index"), {"default"}
        else:
            return
        top = {s.name: i for i, s in enumerate(self.out.symbols) if s.parent is None}
        for item in self.out.exports:
            if item.name in methods and item.module is None:
                method = "ANY" if item.name == "default" else item.name
                handler = item.local_name or item.name
                self.out.routes.append(
                    Route("nextjs", method, "", url, handler, top.get(handler), item.line)
                )
