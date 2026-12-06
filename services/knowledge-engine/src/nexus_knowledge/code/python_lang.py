"""Python extractor: modules, classes, functions, imports, calls, tests, Flask/FastAPI/Django/DRF routes,
model relations (Django fields, SQLAlchemy relationships), and entry points.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tree_sitter import Node

from nexus_knowledge.code.drafts import (
    HTTP_METHODS,
    CallDraft,
    EntryPointDraft,
    FileAnalysis,
    ImportDraft,
    IncludeDraft,
    ReferenceDraft,
    RouteDraft,
    SymbolDraft,
    compact,
    end_line,
    generic_argument,
    line,
    string_value,
    strip_generics,
    text,
)

_TEST_FILE = re.compile(r"(^|/)(test_[^/]*|[^/]*_test|tests|conftest)\.py$")
_RELATION_FIELDS = {"ForeignKey", "OneToOneField", "ManyToManyField", "relationship"}
_ENTRY_FILES = {"manage.py": "Django management script", "wsgi.py": "WSGI application",
                "asgi.py": "ASGI application", "__main__.py": "Package entry point"}  # fmt: skip
_MAIN_GUARDS = {"__name__=='__main__'", '__name__=="__main__"'}


def is_test_file(path: str) -> bool:
    return bool(_TEST_FILE.search(path)) or any(
        part in {"tests", "test"} for part in path.split("/")[:-1]
    )


def module_name(path: str) -> str:
    parts = path.removesuffix(".py").split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) or path


@dataclass(slots=True)
class _Scope:
    symbol: int
    cls: int | None = None
    locals: dict[str, str] = field(default_factory=dict)
    in_function: bool = False


def _positional(arguments: Node | None) -> list[Node]:
    if arguments is None:
        return []
    return [
        child
        for child in arguments.named_children
        if child.type not in {"keyword_argument", "comment", "list_splat", "dictionary_splat"}
    ]


def _keyword(arguments: Node | None, key: str) -> Node | None:
    if arguments is None:
        return None
    for child in arguments.named_children:
        if child.type == "keyword_argument" and text(child.child_by_field_name("name")) == key:
            return child.child_by_field_name("value")
    return None


def _strings(node: Node | None) -> list[str]:
    if node is None:
        return []
    if node.type in {"list", "tuple", "set"}:
        return [value for child in node.named_children if (value := string_value(child))]
    value = string_value(node)
    return [value] if value else []


class PythonExtractor:
    def __init__(self, path: str, is_test: bool) -> None:
        self.analysis = FileAnalysis(
            path=path, language="python", module_name=module_name(path), is_test_file=is_test
        )
        self.routers: set[str] = set()
        self.route_prefixes: dict[str, str] = {}
        self.consumed: set[int] = set()
        self.decorators: dict[int, list[Node]] = {}
        self.class_fields: dict[int, dict[str, str]] = {}

    # Helpers -------------------------------------------------------------------------------------------
    def _imports(self, *prefixes: str) -> bool:
        return any(
            item.module.startswith(prefixes) or any(n.startswith(prefixes) for n, _ in item.names)
            for item in self.analysis.imports
        )

    def _framework(self) -> str:
        if self._imports("fastapi", "starlette"):
            return "fastapi"
        if self._imports("flask"):
            return "flask"
        return "python"

    def _url_conf(self) -> bool:
        return self.analysis.path.endswith("urls.py") or self._imports(
            "django.urls", "django.conf.urls"
        )

    def _enclosing_class(self, index: int | None) -> int | None:
        symbols = self.analysis.symbols
        while index is not None:
            if symbols[index].kind in {"class", "model"}:
                return index
            index = symbols[index].parent
        return None

    # Traversal -----------------------------------------------------------------------------------------
    def run(self, root: Node) -> FileAnalysis:
        analysis = self.analysis
        name = analysis.module_name.rsplit(".", 1)[-1]
        analysis.add(SymbolDraft("module", name, analysis.module_name, 1, end_line(root)))
        filename = analysis.path.rsplit("/", 1)[-1]
        if filename in _ENTRY_FILES:
            analysis.entry_points.append(EntryPointDraft("script", _ENTRY_FILES[filename], 1))
        stack: list[tuple[Node, _Scope]] = [(root, _Scope(0))]
        while stack:
            node, scope = stack.pop()
            inner = self._handle(node, scope)
            if inner is not None:
                stack.extend((child, inner) for child in reversed(node.named_children))
        for call in analysis.calls:
            if (
                call.receiver
                and call.receiver.startswith("self.")
                and call.receiver.count(".") == 1
            ):
                cls = self._enclosing_class(call.caller)
                if cls is not None:
                    call.receiver_type = self.class_fields.get(cls, {}).get(call.receiver[5:])
        return analysis

    def _handle(self, node: Node, scope: _Scope) -> _Scope | None:
        kind = node.type
        if kind == "decorated_definition":
            definition = node.child_by_field_name("definition")
            if definition is not None:
                self.decorators[definition.id] = [c for c in node.children if c.type == "decorator"]
            return scope
        if kind == "class_definition":
            return self._class(node, scope)
        if kind == "function_definition":
            return self._function(node, scope)
        if kind in {"import_statement", "import_from_statement"}:
            self._import(node)
            return None
        if kind == "call":
            self._call(node, scope)
        elif kind == "assignment":
            self._assignment(node, scope)
        elif kind == "if_statement" and scope.symbol == 0:
            condition = text(node.child_by_field_name("condition")).replace(" ", "")
            if condition in _MAIN_GUARDS:
                self.analysis.entry_points.append(
                    EntryPointDraft("main", "if __name__ == '__main__'", line(node))
                )
        elif (
            kind == "attribute"
            and node.id not in self.consumed
            and text(node.child_by_field_name("attribute")) == "urls"
            and (router := text(node.child_by_field_name("object"))) in self.routers
        ):
            self.analysis.includes.append(IncludeDraft("", line(node), router=router))
        return scope

    def _class(self, node: Node, scope: _Scope) -> _Scope:
        analysis = self.analysis
        name = text(node.child_by_field_name("name"))
        bases = []
        superclasses = node.child_by_field_name("superclasses")
        if superclasses is not None:
            bases = [
                strip_generics(text(arg))
                for arg in superclasses.named_children
                if arg.type in {"identifier", "attribute", "subscript"}
            ]
        details: dict[str, object] = {}
        body = node.child_by_field_name("body")
        for statement in body.named_children if body is not None else []:
            target = statement.named_children[0] if statement.named_children else None
            if (
                target is not None
                and target.type == "assignment"
                and text(target.child_by_field_name("left")) == "__tablename__"
            ):
                details["tablename"] = True
        if (analysis.is_test_file and name.startswith("Test")) or any(
            base.endswith("TestCase") for base in bases
        ):
            details["test_class"] = True
        decorators = [self._decorator_name(d) for d in self.decorators.pop(node.id, [])]
        signature = f"class {name}({', '.join(bases)})" if bases else f"class {name}"
        index = analysis.add(
            SymbolDraft(
                "class",
                name,
                f"{analysis.symbols[scope.symbol].qualified_name}.{name}",
                line(node),
                end_line(node),
                signature=compact(signature),
                parent=scope.symbol,
                decorators=decorators,
                bases=bases,
                details=details,
            )
        )
        self.class_fields[index] = {}
        return _Scope(index, cls=index)

    def _function(self, node: Node, scope: _Scope) -> _Scope:
        analysis = self.analysis
        name = text(node.child_by_field_name("name"))
        parameters = node.child_by_field_name("parameters")
        returns = node.child_by_field_name("return_type")
        in_class = scope.cls is not None and scope.symbol == scope.cls
        kind = "method" if in_class else "function"
        parent = analysis.symbols[scope.symbol]
        if name.startswith("test") and (
            (analysis.is_test_file and scope.symbol == 0) or parent.details.get("test_class")
        ):
            kind = "test"
        prefix = "async def" if text(node).startswith("async") else "def"
        signature = f"{prefix} {name}{text(parameters)}" + (
            f" -> {text(returns)}" if returns else ""
        )
        decorator_nodes = self.decorators.pop(node.id, [])
        index = analysis.add(
            SymbolDraft(
                kind,
                name,
                f"{parent.qualified_name}.{name}",
                line(node),
                end_line(node),
                signature=compact(signature),
                parent=scope.symbol,
                decorators=[self._decorator_name(d) for d in decorator_nodes],
            )
        )
        for decorator in decorator_nodes:
            self._decorator(decorator, index)
        local_types: dict[str, str] = {}
        for parameter in parameters.named_children if parameters is not None else []:
            if parameter.type in {"typed_parameter", "typed_default_parameter"}:
                annotation = parameter.child_by_field_name("type")
                names = [c for c in parameter.named_children if c.type == "identifier"]
                if annotation is not None and names:
                    local_types[text(names[0])] = strip_generics(text(annotation))
        return _Scope(index, cls=scope.cls, locals=local_types, in_function=True)

    def _decorator_name(self, decorator: Node) -> str:
        expression = decorator.named_children[0] if decorator.named_children else None
        if expression is not None and expression.type == "call":
            expression = expression.child_by_field_name("function")
        return compact(text(expression), 120)

    def _decorator(self, decorator: Node, handler: int) -> None:
        expression = decorator.named_children[0] if decorator.named_children else None
        if expression is None or expression.type != "call":
            return
        function = expression.child_by_field_name("function")
        arguments = expression.child_by_field_name("arguments")
        positional = _positional(arguments)
        first = string_value(positional[0]) if positional else None
        symbol = self.analysis.symbols[handler]
        if function is not None and function.type == "attribute":
            attribute = text(function.child_by_field_name("attribute"))
            owner = text(function.child_by_field_name("object"))
            methods: list[str] = []
            if attribute in HTTP_METHODS:
                methods = [attribute.upper()]
            elif attribute in {"route", "api_route"}:
                methods = [m.upper() for m in _strings(_keyword(arguments, "methods"))] or ["GET"]
            elif attribute == "websocket":
                methods = ["WEBSOCKET"]
            if methods and first is not None:
                self.analysis.routes.append(
                    RouteDraft(
                        methods,
                        self.route_prefixes.get(owner, "") + first,
                        self._framework(),
                        line(decorator),
                        handler_symbol=handler,
                    )
                )
        elif function is not None and function.type == "identifier":
            name = text(function)
            if name == "action":
                symbol.details["action"] = {
                    "detail": text(_keyword(arguments, "detail")) == "True",
                    "methods": [m.upper() for m in _strings(_keyword(arguments, "methods"))]
                    or ["GET"],
                    "url_path": string_value(_keyword(arguments, "url_path")),
                }
            elif name == "api_view":
                methods = _strings(positional[0]) if positional else []
                symbol.details["api_view"] = [m.upper() for m in methods] or ["GET"]

    def _import(self, node: Node) -> None:
        imports = self.analysis.imports
        if node.type == "import_statement":
            for child in node.children_by_field_name("name"):
                if child.type == "aliased_import":
                    imports.append(
                        ImportDraft(
                            text(child.child_by_field_name("name")),
                            line(node),
                            alias=text(child.child_by_field_name("alias")),
                        )
                    )
                else:
                    imports.append(ImportDraft(text(child), line(node)))
            return
        module_node = node.child_by_field_name("module_name")
        level, module = 0, text(module_node)
        if module_node is not None and module_node.type == "relative_import":
            prefix = next((c for c in module_node.children if c.type == "import_prefix"), None)
            level = text(prefix).count(".")
            dotted = next((c for c in module_node.children if c.type == "dotted_name"), None)
            module = text(dotted)
        names: list[tuple[str, str]] = []
        for child in node.children_by_field_name("name"):
            if child.type == "aliased_import":
                names.append(
                    (
                        text(child.child_by_field_name("name")),
                        text(child.child_by_field_name("alias")),
                    )
                )
            else:
                names.append((text(child), text(child)))
        wildcard = any(child.type == "wildcard_import" for child in node.children)
        imports.append(ImportDraft(module, line(node), level=level, names=names, wildcard=wildcard))

    def _call(self, node: Node, scope: _Scope) -> None:
        function = node.child_by_field_name("function")
        arguments = node.child_by_field_name("arguments")
        if function is None:
            return
        if function.type == "identifier":
            name, receiver = text(function), None
        elif function.type == "attribute":
            name = text(function.child_by_field_name("attribute"))
            receiver = text(function.child_by_field_name("object"))
        else:
            return
        positional = _positional(arguments)
        first = string_value(positional[0]) if positional else None
        receiver_type = scope.locals.get(receiver) if receiver else None
        self.analysis.calls.append(
            CallDraft(
                scope.symbol or None,
                name,
                receiver,
                line(node),
                receiver_type=receiver_type,
                first_argument=first,
            )
        )
        if receiver is None and name in {"path", "re_path", "url"} and first is not None:
            if self._url_conf() and len(positional) >= 2:
                self._django_path(node, first, positional[1])
        elif name == "register" and receiver in self.routers and first is not None:
            handler = text(positional[1]) if len(positional) >= 2 else None
            self.analysis.routes.append(
                RouteDraft(["ANY"], first, "django-rest-framework", line(node), handler=handler,
                           viewset=True, router=receiver)
            )  # fmt: skip

    def _django_path(self, node: Node, route: str, target: Node) -> None:
        if target.type == "call" and text(target.child_by_field_name("function")) == "include":
            included = _positional(target.child_by_field_name("arguments"))
            module = string_value(included[0]) if included else None
            router = None
            if included and included[0].type == "attribute":
                self.consumed.add(included[0].id)
                if text(included[0].child_by_field_name("attribute")) == "urls":
                    router = text(included[0].child_by_field_name("object"))
            self.analysis.includes.append(
                IncludeDraft(route, line(node), module=module, router=router)
            )
            return
        handler = target
        if target.type == "call":
            function = target.child_by_field_name("function")
            if (
                function is not None
                and function.type == "attribute"
                and text(function.child_by_field_name("attribute")) == "as_view"
            ):
                handler = function.child_by_field_name("object") or target
        self.analysis.routes.append(
            RouteDraft(["ANY"], route, "django", line(node), handler=compact(text(handler), 200))
        )

    def _assignment(self, node: Node, scope: _Scope) -> None:
        left = node.child_by_field_name("left")
        right = node.child_by_field_name("right")
        if left is None or right is None:
            return
        target = text(left)
        if right.type != "call":
            return
        function_text = text(right.child_by_field_name("function"))
        last = function_text.rsplit(".", 1)[-1]
        arguments = right.child_by_field_name("arguments")
        if left.type == "identifier" and scope.symbol == 0:
            if last in {"DefaultRouter", "SimpleRouter"}:
                self.routers.add(target)
            elif last in {"Blueprint", "APIRouter"}:
                prefix = string_value(
                    _keyword(arguments, "url_prefix") or _keyword(arguments, "prefix")
                )
                if prefix:
                    self.route_prefixes[target] = prefix.rstrip("/")
            elif last in {"Flask", "FastAPI"}:
                self.analysis.entry_points.append(
                    EntryPointDraft("application", f"{last} application '{target}'", line(node))
                )
        if scope.cls is not None and scope.symbol == scope.cls and last in _RELATION_FIELDS:
            positional = _positional(arguments)
            related = None
            if positional:
                related = string_value(positional[0]) or text(positional[0])
            elif node.child_by_field_name("type") is not None:
                related = generic_argument(text(node.child_by_field_name("type")))
            if related:
                related = related.strip("'\"").rsplit(".", 1)[-1]
                if related == "self":
                    related = self.analysis.symbols[scope.cls].name
                self.analysis.references.append(
                    ReferenceDraft(scope.cls, related, line(node), last)
                )
        if last[:1].isupper():
            if scope.in_function and left.type == "identifier":
                scope.locals[target] = function_text
            elif target.startswith("self.") and target.count(".") == 1 and scope.cls is not None:
                self.class_fields.setdefault(scope.cls, {})[target[5:]] = function_text


def extract(path: str, root: Node) -> FileAnalysis:
    return PythonExtractor(path, is_test_file(path)).run(root)
