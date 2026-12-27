"""Works out what a name in the source refers to.

A link is made only when the code itself says what the target is: a definition in scope, an import,
or a variable whose type is written down. Anything else is left unresolved with a reason. Method
names are never matched on their own, because `item.save()` could be any `save`.

A call on a value that came from outside, or of a method that every string or list has, goes outside
as well. That is only said when nothing in the repository has the name of the method.
"""

import builtins
import re
from dataclasses import dataclass

from app.architecture.classify import is_test
from app.graph.index import ImportFact, Index, SourceFile, Sym
from app.graph.modules import External, ModuleFinder, Package

MAX_DEPTH = 12
REQUIRED = re.compile(r"require\('([^']*)'\)(?:\.(.*))?", re.DOTALL)
PYTHON_BUILTINS = frozenset(dir(builtins))
SCRIPT_GLOBALS = frozenset(
    "Array ArrayBuffer Atomics BigInt Boolean Buffer DataView Date Error EvalError Function "
    "Infinity Intl JSON Map Math NaN Number Object Promise Proxy RangeError ReferenceError Reflect "
    "RegExp Set String Symbol SyntaxError TypeError URIError Uint8Array WeakMap WeakRef WeakSet "
    "AbortController AbortSignal Blob CustomEvent DOMParser Element Event EventSource File "
    "FileReader FormData HTMLElement Headers Image IntersectionObserver MutationObserver Node "
    "Request ResizeObserver Response TextDecoder TextEncoder URL URLSearchParams WebSocket Worker "
    "XMLHttpRequest alert atob btoa cancelAnimationFrame clearInterval clearTimeout confirm "
    "console crypto decodeURI decodeURIComponent document encodeURI encodeURIComponent eval fetch "
    "getComputedStyle globalThis history indexedDB isFinite isNaN localStorage location matchMedia "
    "navigator parseFloat parseInt performance process prompt queueMicrotask requestAnimationFrame "
    "require self sessionStorage setImmediate setInterval setTimeout structuredClone window "
    "Uint8ClampedArray Uint16Array Uint32Array Int8Array Int16Array Int32Array Float32Array "
    "Float64Array BigInt64Array Iterator module exports global".split()
)

PYTHON_METHODS = frozenset(
    name
    for kind in (str, bytes, int, float, list, tuple, dict, set, Exception, re.Pattern, re.Match)
    for name in dir(kind)
    if not name.startswith("_")
) | {"group", "groups", "groupdict", "span"}
SCRIPT_METHODS = frozenset(
    "at charAt charCodeAt codePointAt concat copyWithin endsWith entries every fill filter find "
    "findIndex findLast findLastIndex flat flatMap forEach includes indexOf join keys lastIndexOf "
    "localeCompare map match matchAll normalize padEnd padStart pop push reduce reduceRight repeat "
    "replace replaceAll reverse search shift slice some sort splice split startsWith substring "
    "substr test toFixed toLocaleDateString toLocaleString toLocaleTimeString toLowerCase "
    "toPrecision toReversed toSorted toSpliced toString toUpperCase trim trimEnd trimStart unshift "
    "values valueOf exec hasOwnProperty getTime toISOString toDateString getFullYear getMonth "
    "getDate getHours getMinutes then catch finally call apply bind has clear "
    "addEventListener removeEventListener dispatchEvent preventDefault stopPropagation "
    "appendChild removeChild replaceChildren replaceWith insertBefore cloneNode closest contains "
    "querySelector querySelectorAll getAttribute setAttribute removeAttribute hasAttribute "
    "getBoundingClientRect scrollIntoView scrollTo getContext getPropertyValue setProperty "
    "removeProperty requestSubmit showModal".split()
)
TEST_GLOBALS = frozenset(
    "describe context suite it test specify expect assert before after beforeEach afterEach "
    "beforeAll afterAll jest vi cy".split()
)
# What these return is made by React, whatever name it is given: const [open, setOpen] = ...
REACT_STATE = re.compile(
    r"(?:React\.)?use(?:State|Reducer|Transition|Optimistic|ActionState|FormState)\(\)"
)
ROOT = re.compile(r"require\('[^']*'\)(?:\.[\w$]+)*|[\w$]+(?:\.#?[\w$]+)*")


@dataclass(frozen=True)
class Variable:
    file: SourceFile
    name: str
    # The functions of an object declared inside a block; those of other objects are found by name.
    functions: tuple[Sym, ...] = ()


@dataclass(frozen=True)
class Instance:
    """A value known to be an object of this class."""

    cls: Sym


Entity = Sym | SourceFile | Package | External | Variable | Instance


@dataclass(frozen=True)
class Link:
    entity: Entity
    confidence: float
    rule: str


@dataclass(frozen=True)
class Unresolved:
    reason: str


UNKNOWN_ATTRIBUTE = Unresolved("unknown_attribute")


class Resolver:
    def __init__(self, index: Index):
        self.finder = ModuleFinder(index)
        self.exports: dict[tuple[SourceFile, str], Link | None] = {}
        # Names that a call may mean, for Python (True) and for the rest (False).
        self.own_names: dict[bool, set[str]] = {True: set(), False: set()}
        for file in index.files.values():
            names = self.own_names[file.language == "Python"]
            names.update(s.name for s in file.symbols)
            names.update(file.facts.get("variables", ()))

    # ---- entry point

    def resolve(
        self,
        file: SourceFile,
        scope: Sym | None,
        name: str,
        binding: str | None = None,
        line: int = 0,
    ) -> Link | Unresolved:
        """`line` is where the name is used. Without it, names inside blocks are not seen."""
        from_value = binding is not None and binding.startswith("=")
        found = self._resolve(file, scope, name, "" if from_value else binding, line)
        if isinstance(found, Link):
            return found
        return self._outside(file, scope, name, binding, line) or found

    def _outside(
        self, file: SourceFile, scope: Sym | None, name: str, binding: str | None, line: int
    ) -> Link | None:
        """A link out of the repository for a call that has no other target."""
        python = file.language == "Python"
        last = name.rpartition(".")[2]
        is_method = "." in name
        own = not re.fullmatch(r"[\w$]+", last) or last in self.own_names[python]
        builtin = is_method and last in (PYTHON_METHODS if python else SCRIPT_METHODS)
        built_in = Link(External("builtins" if python else "globals", "builtin"), 0.8, "builtin")

        head = re.split(r"[.(\[]", name, maxsplit=1)[0]
        value = name  # with the local variable replaced by where it came from
        if binding:
            value = (binding[1:] if binding[0] == "=" else binding + "()") + name[len(head) :]
        if value.startswith("''"):
            return built_in if builtin or not own else None
        if own and (is_method or not REACT_STATE.fullmatch(value)):
            return None
        root = ROOT.match(value)
        if root and root[0] != value and binding != "":
            start = self.resolve(file, scope, root[0], None, line)
            if isinstance(start, Link) and isinstance(start.entity, Variable):
                start = self.maker(start.entity) or start
            if self._goes_out(start):
                return Link(start.entity, 0.7, "outside_value")
        if head in ("self", "cls", "this", "super") and name.count(".") == 1:
            return None  # a member that its class does not show
        if builtin:
            return built_in
        if not python and binding is None and head in TEST_GLOBALS and is_test(file.path):
            return Link(External("test framework", "package"), 0.8, "builtin")
        return None

    def maker(self, variable: Variable) -> Link | None:
        """The package that made a module-level variable, as in SessionLocal = sessionmaker()."""
        type_name = variable.file.facts.get("variables", {}).get(variable.name, {}).get("type")
        if not type_name:
            return None
        root = ROOT.match(type_name.removeprefix("="))
        found = root and self._resolve(variable.file, None, root[0])
        return found if found and self._goes_out(found) else None

    @staticmethod
    def _goes_out(found: Link | Unresolved) -> bool:
        return isinstance(found, Link) and isinstance(found.entity, External)

    def _resolve(
        self,
        file: SourceFile,
        scope: Sym | None,
        name: str,
        binding: str | None = None,
        line: int = 0,
    ) -> Link | Unresolved:
        if match := REQUIRED.fullmatch(name):
            found = self.finder.script(file, match[1])
            if found is None:
                return Unresolved("module_not_found")
            link = Link(found.target, found.confidence, found.rule)
            return self._descend(link, match[2].split(".") if match[2] else [])

        # `Repo(db).find` is a call on a new Repo; anything deeper is a value of unknown type.
        start, called, rest = name.partition("()")
        if called and rest.startswith(".") and "(" not in rest and "[" not in name and start:
            path = rest[1:].split(".")
            if start == "super":
                return self._inherited(scope, path)
            made = self.resolve(file, scope, start, binding, line)
            if isinstance(made, Unresolved):
                return Unresolved("unknown_receiver")
            if isinstance(made.entity, External):
                return made
            if isinstance(made.entity, Sym) and made.entity.kind == "class":
                return self._member(made.entity, path, min(made.confidence, 0.85), "new_instance")
            return Unresolved("unknown_receiver")
        if "(" in name or "[" in name or "?" in name or "'" in name:
            return Unresolved("unknown_receiver")

        head, *path = name.split(".")
        if head in ("self", "this", "cls") and binding is None:
            return self._own_member(scope, path)
        if head == "super":
            return self._inherited(scope, path or ["constructor"])
        if binding is not None:
            if not path or not binding:
                return Unresolved("local_variable")
            cls = self._type(file, scope, binding, line)
            if cls is None:
                return Unresolved("unknown_type")
            return self._descend(Link(cls.entity, min(cls.confidence, 0.8), "stated_type"), path)

        link = self.lookup(file, scope, head, line)
        if link is None:
            return Unresolved("unknown_name")
        return self._descend(link, path)

    # ---- names

    @staticmethod
    def _in_block(file: SourceFile, scope: Sym | None, name: str, line: int) -> Link | None:
        """The innermost block around the line that defines the name."""
        found = [
            s
            for s in file.in_blocks.get((scope and scope.id, name), ())
            if s.block[0] <= line <= s.block[1]
        ]
        if not found:
            return None
        inner = min(found, key=lambda s: s.block[1] - s.block[0]).block
        found = [s for s in found if s.block == inner]
        whole = [s for s in found if s.local_name == name]
        # A type and a value may share a name.
        whole.sort(key=lambda s: s.kind in ("interface", "type"))
        entity = whole[0] if whole else Variable(file, name, tuple(found))
        return Link(entity, 0.95, "same_file")

    def lookup(self, file: SourceFile, scope: Sym | None, name: str, line: int = 0) -> Link | None:
        """Find a bare name the way the language does: innermost scope first."""
        while scope is not None:
            if link := self._in_block(file, scope, name, line):
                return link
            if fact := file.bindings.get((scope.id, name)):
                return self.imported(fact)
            # Code in a method cannot see its siblings without self or this.
            if scope.kind != "class" and (symbol := file.members.get((scope.id, name))):
                return Link(symbol, 0.95, "same_file")
            scope = scope.parent
        if link := self._in_block(file, None, name, line):
            return link
        if (symbol := file.by_name.get(name)) and symbol.parent is None:
            return Link(symbol, 0.95, "same_file")
        if fact := file.bindings.get((None, name)):
            return self.imported(fact)
        if name in file.facts.get("variables", {}):
            return Link(Variable(file, name), 0.95, "same_file")
        if any(q.startswith(name + ".") for q in self._object_names(file)):
            return Link(Variable(file, name), 0.95, "same_file")
        if file.language == "Python":
            for fact in file.imports:
                if fact.name == "*" and (link := self._star(fact, name)):
                    return link
            if name in PYTHON_BUILTINS:
                return Link(External("builtins", "builtin"), 1.0, "builtin")
        elif name in SCRIPT_GLOBALS:
            return Link(External("globals", "builtin"), 1.0, "builtin")
        return None

    @staticmethod
    def _object_names(file: SourceFile) -> list[str]:
        """Names of functions inside top-level object literals, such as "api.list"."""
        cached = file.facts.get("_objects")
        if cached is None:
            cached = [
                s.qualified_name
                for s in file.symbols
                if not s.parent and not s.block and s.name != s.qualified_name
            ]
            file.facts["_objects"] = cached
        return cached

    def _star(self, fact: ImportFact, name: str) -> Link | None:
        found = self.finder.python(fact.file, fact.module, fact.level)
        if found is None or not isinstance(found.target, SourceFile):
            return None
        link = self.exported(found.target, name)
        return link and Link(link.entity, min(link.confidence, 0.85), "star_import")

    def imported(self, fact: ImportFact, depth: int = 0) -> Link | None:
        """What an import statement brings into scope."""
        python = fact.file.language == "Python"
        if python:
            module = fact.module
            if fact.name is None and fact.alias is None:
                module = module.partition(".")[0]  # `import a.b` binds "a"
            found = self.finder.python(fact.file, module, fact.level)
        else:
            found = self.finder.script(fact.file, fact.module)
        if found is None:
            return None
        whole = Link(found.target, found.confidence, found.rule)
        if fact.name is None or fact.name == "*" or isinstance(found.target, External):
            return whole
        link = self.member_of_module(found.target, fact.name, depth + 1)
        if link is None and fact.name == "default" and isinstance(found.target, SourceFile):
            return whole  # a CommonJS module imported as a default
        return link and Link(link.entity, min(link.confidence, found.confidence), "imported_name")

    def member_of_module(
        self, module: SourceFile | Package, name: str, depth: int = 0
    ) -> Link | None:
        if isinstance(module, SourceFile) and (link := self.exported(module, name, depth)):
            return link
        if isinstance(module, Package) or module.language == "Python":
            if inner := self.finder.submodule(module, name):
                return Link(inner, 0.95, "import_path")
        return None

    def exported(self, file: SourceFile, name: str, depth: int = 0) -> Link | None:
        """A name as seen by other files, following re-exports."""
        key = (file, name)
        if key in self.exports:
            return self.exports[key]
        if depth > MAX_DEPTH:
            return None
        self.exports[key] = None  # stops import cycles
        link = self._exported(file, name, depth)
        self.exports[key] = link
        return link

    def _exported(self, file: SourceFile, name: str, depth: int) -> Link | None:
        if file.language == "Python":
            if (symbol := file.by_name.get(name)) and symbol.parent is None:
                return Link(symbol, 0.95, "module_member")
            if fact := file.bindings.get((None, name)):
                return self.imported(fact, depth)
            if name in file.facts.get("variables", {}):
                return Link(Variable(file, name), 0.95, "module_member")
            for fact in file.imports:
                if fact.name == "*" and fact.scope is None:
                    found = self.finder.python(file, fact.module, fact.level)
                    if found and isinstance(found.target, SourceFile):
                        if link := self.exported(found.target, name, depth + 1):
                            return Link(link.entity, min(link.confidence, 0.85), "star_import")
            return None

        for fact in file.exports.get(name, ()):
            if fact.module is None:
                local = fact.local_name or name
                if (symbol := file.by_name.get(local)) and symbol.parent is None:
                    return Link(symbol, 0.95, "module_member")
                if imported := file.bindings.get((None, local)):
                    return self.imported(imported, depth)
                return Link(Variable(file, local), 0.95, "module_member")
            found = self.finder.script(file, fact.module)
            if found is None or isinstance(found.target, External):
                return found and Link(found.target, found.confidence, found.rule)
            if fact.local_name == "*":
                return Link(found.target, found.confidence, found.rule)
            if isinstance(found.target, SourceFile):
                return self.exported(found.target, fact.local_name or name, depth + 1)
        for fact in file.exports.get("*", ()) if name != "default" else ():
            found = self.finder.script(file, fact.module or "")
            if found and isinstance(found.target, SourceFile):
                if link := self.exported(found.target, name, depth + 1):
                    return link
        for fact in file.exports.get("*", ()) if name != "default" else ():
            found = self.finder.script(file, fact.module or "")
            if found and isinstance(found.target, External):
                return Link(found.target, 0.7, "star_import")
        return None

    # ---- attributes

    def _descend(self, link: Link, path: list[str]) -> Link | Unresolved:
        """Follow `.a.b.c` from something already identified."""
        entity, confidence, rule = link.entity, link.confidence, link.rule
        for position, name in enumerate(path):
            rest = path[position:]
            if isinstance(entity, External):
                break
            if isinstance(entity, Instance):
                return self._member(entity.cls, rest, confidence, rule)
            if isinstance(entity, Sym):
                if entity.kind == "class":
                    # The rule says how the class was found when only its type was stated.
                    how = rule if rule in ("stated_type", "new_instance") else "class_member"
                    return self._member(entity, rest, confidence, how, how == "class_member")
                found = entity.file.by_name.get(f"{entity.qualified_name}.{'.'.join(rest)}")
                if found and entity.kind == "namespace":
                    return Link(found, confidence, "module_member")
                return Unresolved("unknown_attribute")
            if isinstance(entity, Variable):
                return self._variable_member(entity, rest, confidence)
            step = self.member_of_module(entity, name)
            if step is None and isinstance(entity, SourceFile) and entity.language != "Python":
                whole = self.exported(entity, "module.exports") or self.exported(entity, "default")
                if whole and whole.entity is not entity:
                    return self._descend(whole, rest)
            if step is None:
                return Unresolved("unknown_attribute")
            entity, confidence, rule = (
                step.entity,
                min(confidence, step.confidence),
                "module_member",
            )
        if isinstance(entity, SourceFile) and entity.language != "Python" and not path:
            # `const handler = require("./handler"); handler()`
            whole = self.exported(entity, "module.exports") or self.exported(entity, "default")
            if whole and isinstance(whole.entity, SourceFile) and whole.entity is not entity:
                return self._descend(whole, [])  # module.exports = require("./lib")
            if whole and isinstance(whole.entity, Sym):
                return Link(whole.entity, min(confidence, whole.confidence), "module_member")
        return Link(entity, confidence, rule)

    def _variable_member(
        self, variable: Variable, path: list[str], confidence: float
    ) -> Link | Unresolved:
        file = variable.file
        if variable.functions:
            name = ".".join([variable.name, *path])
            found = [s for s in variable.functions if s.local_name == name]
            return Link(found[-1], confidence, "object_member") if found else UNKNOWN_ATTRIBUTE
        if symbol := file.by_name.get(".".join([variable.name, *path])):
            return Link(symbol, confidence, "object_member")
        if variable.name in ("default", "module.exports") and len(path) == 1:
            symbol = file.by_name.get(path[0])
            if symbol and symbol.parent is None:
                return Link(symbol, min(confidence, 0.85), "object_member")
        type_name = file.facts.get("variables", {}).get(variable.name, {}).get("type")
        if type_name and type_name.startswith("="):
            own = path[-1] in self.own_names[file.language == "Python"]
            return (None if own else self.maker(variable)) or Unresolved("unknown_receiver")
        if not type_name:
            return Unresolved("unknown_receiver")
        cls = self._type(file, None, type_name)
        if cls is None:
            return Unresolved("unknown_type")
        if isinstance(cls.entity, External):
            return cls
        return self._descend(Link(cls.entity, min(cls.confidence, 0.8), "stated_type"), path)

    def _type(
        self, file: SourceFile, scope: Sym | None, name: str, line: int = 0, depth: int = 0
    ) -> Link | None:
        """The class (or outside package) a written type refers to."""
        head, *path = name.split(".")
        link = self.lookup(file, scope, head, line)
        if link is None:
            return None
        found = self._descend(link, path) if path else link
        if isinstance(found, Unresolved):
            return None
        entity = found.entity
        if isinstance(entity, External):
            return found if entity.group != "builtin" else None
        if isinstance(entity, Sym) and entity.kind in ("class", "interface"):
            return found
        # SessionDep = Annotated[Session, Depends(...)]
        if isinstance(entity, Variable) and depth < 3:
            alias = entity.file.facts.get("variables", {}).get(entity.name, {}).get("type")
            if alias and not alias.startswith("="):
                return self._type(entity.file, None, alias, 0, depth + 1)
        return None

    # ---- classes

    def bases(self, cls: Sym) -> list[Link | Unresolved]:
        return [
            self.resolve(cls.file, cls.parent, base.partition("[")[0].strip(), None, cls.line)
            for base in cls.details.get("bases", ())
        ]

    def _find_member(
        self, cls: Sym, name: str, static: bool, seen: set
    ) -> tuple[Sym | External | None, bool]:
        """The method and whether it was inherited. External when a base class is outside."""
        if cls.id in seen or len(seen) > MAX_DEPTH * 4:
            return None, True
        seen.add(cls.id)
        own = [cls.file.members.get((cls.id, name)), cls.file.static_members.get((cls.id, name))]
        if symbol := (own[static] or own[not static]):
            return symbol, False
        if name in cls.details.get("attributes", {}):
            return None, False  # a value, which hides any inherited method
        outside: External | None = None
        for base in self.bases(cls):
            if isinstance(base, Unresolved):
                continue
            if isinstance(base.entity, External):
                if base.entity.group != "builtin":
                    outside = outside or base.entity
            elif isinstance(base.entity, Sym) and base.entity.kind == "class":
                found, _ = self._find_member(base.entity, name, static, seen)
                if isinstance(found, Sym):
                    return found, True
                outside = outside or found
        return outside, True

    def _member(
        self, cls: Sym, path: list[str], confidence: float, rule: str, static: bool = False
    ) -> Link | Unresolved:
        name, *rest = path
        found, inherited = self._find_member(cls, name, static, set())
        if isinstance(found, Sym) and not rest:
            if inherited:
                return Link(found, min(confidence, 0.85), "inherited_member")
            return Link(found, confidence, rule)
        if rest and (type_name := cls.details.get("attributes", {}).get(name)):
            owner = self._type(cls.file, cls, type_name, cls.line)
            if owner is None:
                return Unresolved("unknown_type")
            if isinstance(owner.entity, External):
                return owner
            if isinstance(owner.entity, Sym) and owner.entity.kind == "class":
                return self._member(
                    owner.entity, rest, min(owner.confidence, 0.75), "attribute_type"
                )
            return Unresolved("unknown_type")
        if isinstance(found, External) and not rest:
            return Link(found, 0.8, "inherited_member")
        return Unresolved("unknown_receiver" if rest else "unknown_attribute")

    def _own_member(self, scope: Sym | None, path: list[str]) -> Link | Unresolved:
        cls = scope.owner_class if scope else None
        if cls is None:
            # app.init = function () { this.configure() } next to app.configure = function ...
            owner = scope.qualified_name.rpartition(".")[0] if scope else ""
            if owner and path and (found := scope.file.by_name.get(f"{owner}.{path[0]}")):
                if len(path) == 1 and found is not scope and scope.file.language != "Python":
                    return Link(found, 0.7, "same_object")
            return Unresolved("unknown_receiver")
        if not path:
            return Link(cls, 0.9, "own_member")
        method = scope
        while method.parent is not None and method.parent is not cls:
            method = method.parent
        static = bool(method.details.get("static"))
        return self._member(cls, path, 0.9, "own_member", static)

    def _inherited(self, scope: Sym | None, path: list[str]) -> Link | Unresolved:
        cls = scope.owner_class if scope else None
        if cls is None:
            return Unresolved("unknown_receiver")
        outside: Link | None = None
        for base in self.bases(cls):
            if isinstance(base, Unresolved):
                continue
            if isinstance(base.entity, External):
                outside = outside or base
            elif isinstance(base.entity, Sym) and base.entity.kind == "class":
                found = self._member(base.entity, path, 0.85, "inherited_member")
                if isinstance(found, Link):
                    return found
        return outside or Unresolved("unknown_attribute")

    # ---- literal values

    def text_value(self, file: SourceFile, name: str) -> str | None:
        """The literal string a name such as `settings.API_PREFIX` defaults to."""
        head, *path = name.split(".")
        if not re.fullmatch(r"[\w$.]+", name):
            return None
        link = self.lookup(file, None, head)
        if link is None:
            return None
        entity = link.entity
        while path:
            if isinstance(entity, Variable):
                type_name = entity.file.facts.get("variables", {}).get(entity.name, {}).get("type")
                known = type_name and not type_name.startswith("=")
                cls = self._type(entity.file, None, type_name) if known else None
                entity = cls.entity if cls else None
            if isinstance(entity, Sym):
                constants = entity.details.get("constants", {})
                return constants.get(path[0]) if len(path) == 1 else None
            if not isinstance(entity, SourceFile | Package):
                return None
            step = self.member_of_module(entity, path.pop(0))
            entity = step.entity if step else None
        if isinstance(entity, Variable):
            return entity.file.facts.get("variables", {}).get(entity.name, {}).get("value")
        return None
