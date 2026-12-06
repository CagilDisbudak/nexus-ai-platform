"""JavaScript and TypeScript (including JSX/TSX) extractor: ES module and CommonJS imports, classes and
interfaces, functions (declarations and functions assigned to variables), methods, calls, Jest/Mocha
``describe``/``it``/``test`` blocks, Express-style routes, TypeORM entities, and entry points.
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
    RouteDraft,
    SymbolDraft,
    compact,
    end_line,
    line,
    string_value,
    strip_generics,
    text,
)

_TEST_FILE = re.compile(r"(\.|_)(test|spec)\.[cm]?[jt]sx?$")
_TEST_BLOCKS = {"describe", "context", "suite", "it", "test", "specify"}
_SUITES = {"describe", "context", "suite"}
_SERVER_FACTORIES = {"express", "express.Router", "Router", "fastify", "Fastify", "Hono", "Koa"}
_SERVER_PACKAGES = ("express", "fastify", "koa-router", "@koa/router", "hono", "restify")
_FUNCTION_VALUES = {"arrow_function", "function_expression", "function", "generator_function"}
_CLASS_NODES = {"class_declaration", "abstract_class_declaration", "class"}


def is_test_file(path: str) -> bool:
    return bool(_TEST_FILE.search(path)) or "__tests__" in path.split("/")


def module_name(path: str) -> str:
    return re.sub(r"\.[cm]?[jt]sx?$", "", path)


@dataclass(slots=True)
class _Scope:
    symbol: int
    cls: int | None = None
    locals: dict[str, str] = field(default_factory=dict)
    test: int | None = None


class JavaScriptExtractor:
    def __init__(self, path: str, language: str, is_test: bool) -> None:
        self.analysis = FileAnalysis(
            path=path, language=language, module_name=module_name(path), is_test_file=is_test
        )
        self.servers: set[str] = set()
        self.names: dict[int, str] = {}

    def _imports_server(self) -> bool:
        return any(item.module.startswith(_SERVER_PACKAGES) for item in self.analysis.imports)

    def run(self, root: Node) -> FileAnalysis:
        analysis = self.analysis
        stem = analysis.module_name.rsplit("/", 1)[-1]
        analysis.add(SymbolDraft("module", stem, analysis.module_name, 1, end_line(root)))
        stack: list[tuple[Node, _Scope]] = [(root, _Scope(0))]
        while stack:
            node, scope = stack.pop()
            inner = self._handle(node, scope)
            if inner is not None:
                stack.extend((child, inner) for child in reversed(node.named_children))
        return analysis

    def _handle(self, node: Node, scope: _Scope) -> _Scope | None:
        kind = node.type
        if kind == "import_statement":
            self._import(node)
            return None
        if kind == "export_statement":
            return self._export(node, scope)
        if kind in _CLASS_NODES:
            return self._class(node, scope)
        if kind == "interface_declaration":
            return self._interface(node, scope)
        if kind in {"function_declaration", "generator_function_declaration"}:
            return self._function(node, scope, text(node.child_by_field_name("name")), "function")
        if kind == "method_definition" and scope.cls is not None:
            return self._function(node, scope, text(node.child_by_field_name("name")), "method")
        if kind == "variable_declarator":
            return self._declarator(node, scope)
        if kind == "public_field_definition" and scope.cls is not None:
            value = node.child_by_field_name("value")
            if value is not None and value.type in _FUNCTION_VALUES:
                return self._function(
                    value, scope, text(node.child_by_field_name("name")), "method"
                )
        if kind == "call_expression":
            return self._call(node, scope)
        if kind == "new_expression":
            constructor = node.child_by_field_name("constructor")
            if constructor is not None and constructor.type in {"identifier", "member_expression"}:
                name = text(constructor).rsplit(".", 1)[-1]
                receiver = text(constructor).rsplit(".", 1)[0] if "." in text(constructor) else None
                self.analysis.calls.append(
                    CallDraft(scope.symbol or None, name, receiver, line(node), constructor=True)
                )
        elif kind == "assignment_expression":
            self._commonjs_export(node)
        return scope

    def _import(self, node: Node) -> None:
        source = string_value(node.child_by_field_name("source"))
        if source is None:
            return
        draft = ImportDraft(source, line(node))
        clause = next((c for c in node.named_children if c.type == "import_clause"), None)
        for child in clause.named_children if clause is not None else []:
            if child.type == "identifier":
                draft.names.append(("default", text(child)))
            elif child.type == "namespace_import":
                draft.alias = text(next((c for c in child.named_children), None))
            elif child.type == "named_imports":
                for specifier in child.named_children:
                    if specifier.type == "import_specifier":
                        name = text(specifier.child_by_field_name("name"))
                        alias = specifier.child_by_field_name("alias")
                        draft.names.append((name, text(alias) if alias else name))
        self.analysis.imports.append(draft)

    def _export(self, node: Node, scope: _Scope) -> _Scope | None:
        source = string_value(node.child_by_field_name("source"))
        if source is not None:  # re-export: export { a } from './x' / export * from './x'
            draft = ImportDraft(
                source, line(node), wildcard=any(c.type == "*" for c in node.children)
            )
            for clause in node.named_children:
                if clause.type == "export_clause":
                    for specifier in clause.named_children:
                        name = text(specifier.child_by_field_name("name"))
                        alias = specifier.child_by_field_name("alias")
                        draft.names.append((name, text(alias) if alias else name))
            self.analysis.imports.append(draft)
            return None
        declaration = node.child_by_field_name("declaration")
        default = any(child.type == "default" for child in node.children)
        if declaration is not None:
            self.names[declaration.id] = "export-default" if default else "export"
        elif default:
            value = node.child_by_field_name("value")
            if value is not None and value.type == "identifier":
                self.analysis.default_export = text(value)
        return scope

    def _mark_export(self, node: Node, index: int) -> None:
        marker = self.names.pop(node.id, None)
        if marker is None and node.parent is not None:
            marker = self.names.pop(node.parent.id, None)
        if marker is not None:
            self.analysis.symbols[index].exported = True
            if marker == "export-default":
                self.analysis.default_export = self.analysis.symbols[index].name

    def _decorators(self, node: Node) -> list[str]:
        names = []
        for child in node.children:
            if child.type == "decorator" and child.named_children:
                expression = child.named_children[0]
                if expression.type == "call_expression":
                    expression = expression.child_by_field_name("function") or expression
                names.append(compact(text(expression), 120))
        return names

    def _class(self, node: Node, scope: _Scope) -> _Scope:
        analysis = self.analysis
        name_node = node.child_by_field_name("name")
        name = text(name_node) or self._declared_name(node) or "<anonymous>"
        bases: list[str] = []
        implements: list[str] = []
        for heritage in (c for c in node.children if c.type == "class_heritage"):
            for clause in heritage.named_children:
                if clause.type == "extends_clause":
                    bases += [
                        strip_generics(text(v)) for v in clause.children_by_field_name("value")
                    ]
                elif clause.type == "implements_clause":
                    implements += [strip_generics(text(t)) for t in clause.named_children]
                else:
                    bases.append(strip_generics(text(clause)))
        decorators = self._decorators(node)
        if node.parent is not None and node.parent.type == "export_statement":
            decorators += self._decorators(
                node.parent
            )  # `@Entity() export class X` decorates the export
        details: dict[str, object] = {}
        kind = "class"
        if "Entity" in decorators:
            kind, details["framework"] = "model", "typeorm"
        index = analysis.add(
            SymbolDraft(
                kind,
                name,
                f"{analysis.symbols[scope.symbol].qualified_name}.{name}",
                line(node),
                end_line(node),
                signature=compact(text(node).split("{", 1)[0]),
                parent=scope.symbol,
                decorators=decorators,
                bases=bases,
                implements=implements,
                details=details,
            )
        )
        self._mark_export(node, index)
        return _Scope(index, cls=index, test=scope.test)

    def _interface(self, node: Node, scope: _Scope) -> _Scope:
        analysis = self.analysis
        name = text(node.child_by_field_name("name"))
        bases = [
            strip_generics(text(t))
            for clause in node.named_children
            if clause.type == "extends_type_clause"
            for t in clause.named_children
        ]
        index = analysis.add(
            SymbolDraft(
                "class",
                name,
                f"{analysis.symbols[scope.symbol].qualified_name}.{name}",
                line(node),
                end_line(node),
                signature=compact(text(node).split("{", 1)[0]),
                parent=scope.symbol,
                bases=bases,
                details={"interface": True},
            )
        )
        self._mark_export(node, index)
        return _Scope(index, cls=index)

    def _declared_name(self, node: Node) -> str | None:
        parent = node.parent
        if parent is not None and parent.type == "variable_declarator":
            return text(parent.child_by_field_name("name")) or None
        return None

    def _function(self, node: Node, scope: _Scope, name: str, kind: str) -> _Scope:
        analysis = self.analysis
        parameters = node.child_by_field_name("parameters")
        returns = node.child_by_field_name("return_type")
        signature = f"{name}{text(parameters)}{text(returns)}"
        if node.type in {"function_declaration", "generator_function_declaration"}:
            signature = f"function {signature}"
        index = analysis.add(
            SymbolDraft(
                kind,
                name or "<anonymous>",
                f"{analysis.symbols[scope.symbol].qualified_name}.{name}",
                line(node),
                end_line(node),
                signature=compact(signature),
                parent=scope.symbol,
                decorators=self._decorators(node),
            )
        )
        self._mark_export(node, index)
        local_types: dict[str, str] = {}
        for parameter in parameters.named_children if parameters is not None else []:
            pattern = parameter.child_by_field_name("pattern")
            annotation = parameter.child_by_field_name("type")
            if pattern is not None and annotation is not None and pattern.type == "identifier":
                declared = text(annotation).lstrip(":").strip()
                local_types[text(pattern)] = strip_generics(declared)
        return _Scope(index, cls=scope.cls, locals=local_types, test=scope.test)

    def _declarator(self, node: Node, scope: _Scope) -> _Scope | None:
        name_node = node.child_by_field_name("name")
        value = node.child_by_field_name("value")
        if name_node is None or value is None:
            return scope
        name = text(name_node)
        if value.type == "call_expression":
            function = text(value.child_by_field_name("function"))
            arguments = value.child_by_field_name("arguments")
            first = arguments.named_children[0] if arguments and arguments.named_children else None
            if function == "require" and (module := string_value(first)) is not None:
                draft = ImportDraft(module, line(node))
                if name_node.type == "identifier":
                    draft.alias = name
                elif name_node.type == "object_pattern":
                    for item in name_node.named_children:
                        if item.type == "shorthand_property_identifier_pattern":
                            draft.names.append((text(item), text(item)))
                        elif item.type == "pair_pattern":
                            draft.names.append(
                                (text(item.child_by_field_name("key")),
                                 text(item.child_by_field_name("value")))
                            )  # fmt: skip
                self.analysis.imports.append(draft)
                return None
            if function in _SERVER_FACTORIES:
                self.servers.add(name)
        elif value.type == "new_expression":
            constructor = text(value.child_by_field_name("constructor"))
            if constructor in _SERVER_FACTORIES:
                self.servers.add(name)
            elif constructor[:1].isupper():
                scope.locals[name] = constructor
        if value.type in _FUNCTION_VALUES:
            kind = "method" if scope.cls is not None and scope.symbol == scope.cls else "function"
            inner = self._function(value, scope, name, kind)
            if node.parent is not None:
                self._mark_export(node.parent, len(self.analysis.symbols) - 1)
            return inner
        return scope

    def _commonjs_export(self, node: Node) -> None:
        left = text(node.child_by_field_name("left"))
        right = node.child_by_field_name("right")
        if left != "module.exports" or right is None:
            return
        if right.type == "identifier":
            self.analysis.default_export = text(right)
        elif right.type == "object":
            exported = {
                text(c) for c in right.named_children if c.type == "shorthand_property_identifier"
            }
            for symbol in self.analysis.symbols:
                if symbol.parent == 0 and symbol.name in exported:
                    symbol.exported = True

    def _call(self, node: Node, scope: _Scope) -> _Scope:
        analysis = self.analysis
        function = node.child_by_field_name("function")
        arguments = node.child_by_field_name("arguments")
        args = [c for c in arguments.named_children if c.type != "comment"] if arguments else []
        first = string_value(args[0]) if args else None
        if function is None:
            return scope
        if function.type == "import" and first is not None:  # dynamic import('x') with a literal
            analysis.imports.append(ImportDraft(first, line(node)))
            return scope
        if function.type == "identifier":
            name, receiver = text(function), None
        elif function.type == "member_expression":
            name = text(function.child_by_field_name("property"))
            receiver = text(function.child_by_field_name("object"))
        else:
            return scope
        receiver_type = scope.locals.get(receiver) if receiver else None
        analysis.calls.append(
            CallDraft(scope.symbol or None, name, receiver, line(node),
                      receiver_type=receiver_type, first_argument=first)
        )  # fmt: skip
        block = name if receiver is None else receiver.split(".", 1)[0]
        if analysis.is_test_file and block in _TEST_BLOCKS:
            parent = analysis.symbols[scope.symbol]
            title = first if first is not None else "<dynamic>"
            index = analysis.add(
                SymbolDraft(
                    "test",
                    compact(title, 300),
                    compact(f"{parent.qualified_name} > {title}", 1000),
                    line(node),
                    end_line(node),
                    signature=compact(f"{block}({first!r})" if first else block),
                    parent=scope.symbol,
                    details={"suite": True} if block in _SUITES else {},
                )
            )
            return _Scope(index, cls=scope.cls, locals=scope.locals, test=index)
        self._route(node, name, receiver, function, args)
        if name == "listen" and receiver in self.servers:
            analysis.entry_points.append(
                EntryPointDraft("server", f"{receiver}.listen()", line(node))
            )
        return scope

    def _route(
        self, node: Node, name: str, receiver: str | None, function: Node, args: list[Node]
    ) -> None:
        if receiver is None or (name not in HTTP_METHODS and name != "all"):
            return
        owner = function.child_by_field_name("object")
        route: str | None = None
        server = receiver
        if owner is not None and owner.type == "call_expression":  # app.route('/x').get(handler)
            inner = owner.child_by_field_name("function")
            inner_args = owner.child_by_field_name("arguments")
            if (
                inner is not None
                and inner.type == "member_expression"
                and text(inner.child_by_field_name("property")) == "route"
                and inner_args
            ):
                server = text(inner.child_by_field_name("object"))
                route = string_value(next(iter(inner_args.named_children), None))
        elif args:
            route = string_value(args[0])
        known = server in self.servers or (server in {"app", "router"} and self._imports_server())
        if route is None or not route.startswith("/") or not known:
            return
        handler = args[-1] if args else None
        handler_text = (
            text(handler)
            if handler is not None and handler.type in {"identifier", "member_expression"}
            else None
        )
        self.analysis.routes.append(
            RouteDraft(
                ["ANY" if name == "all" else name.upper()],
                route,
                "express",
                line(node),
                handler=handler_text,
            )
        )


def extract(path: str, language: str, root: Node) -> FileAnalysis:
    return JavaScriptExtractor(path, language, is_test_file(path)).run(root)
