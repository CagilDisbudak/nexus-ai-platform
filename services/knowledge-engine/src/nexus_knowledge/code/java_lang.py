"""Java extractor: packages, imports (single-type, on-demand, static), classes, interfaces, enums, records,
methods and constructors, calls with declared receiver types (fields, parameters, locals), JUnit tests,
Spring MVC mappings, JPA entities and their relations, and ``main`` entry points.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tree_sitter import Node

from nexus_knowledge.code.drafts import (
    CallDraft,
    EntryPointDraft,
    FileAnalysis,
    ImportDraft,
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

_TYPE_NODES = {
    "class_declaration",
    "interface_declaration",
    "enum_declaration",
    "record_declaration",
    "annotation_type_declaration",
}
_TEST_ANNOTATIONS = {"Test", "ParameterizedTest", "RepeatedTest", "TestFactory", "TestTemplate"}
_MAPPINGS = {
    "GetMapping": "GET",
    "PostMapping": "POST",
    "PutMapping": "PUT",
    "DeleteMapping": "DELETE",
    "PatchMapping": "PATCH",
    "RequestMapping": "ANY",
}
_RELATIONS = {"ManyToOne", "OneToMany", "OneToOne", "ManyToMany"}
_TEST_CLASS = re.compile(r"(Test|Tests|IT)$")


def is_test_file(path: str) -> bool:
    stem = path.rsplit("/", 1)[-1].removesuffix(".java")
    return "src/test/" in path or bool(_TEST_CLASS.search(stem))


@dataclass(slots=True)
class _Annotation:
    name: str
    values: dict[str, list[str]]


@dataclass(slots=True)
class _Scope:
    symbol: int
    cls: int | None = None
    locals: dict[str, str] = field(default_factory=dict)


def _annotations(node: Node) -> list[_Annotation]:
    modifiers = next((c for c in node.children if c.type == "modifiers"), None)
    found: list[_Annotation] = []
    for child in modifiers.named_children if modifiers is not None else []:
        if child.type not in {"annotation", "marker_annotation"}:
            continue
        values: dict[str, list[str]] = {}
        arguments = child.child_by_field_name("arguments")
        for argument in arguments.named_children if arguments is not None else []:
            if argument.type == "element_value_pair":
                key = text(argument.child_by_field_name("key"))
                values[key] = _values(argument.child_by_field_name("value"))
            else:
                values.setdefault("value", []).extend(_values(argument))
        name = text(child.child_by_field_name("name")).rsplit(".", 1)[-1]
        found.append(_Annotation(name, values))
    return found


def _values(node: Node | None) -> list[str]:
    if node is None:
        return []
    if node.type == "element_value_array_initializer":
        return [value for child in node.named_children for value in _values(child)]
    literal = string_value(node)
    if literal is not None:
        return [literal]
    return [text(node).rsplit(".", 1)[-1]]


def _join(prefix: str, path: str) -> str:
    return "/" + "/".join(part.strip("/") for part in (prefix, path) if part.strip("/"))


class JavaExtractor:
    def __init__(self, path: str, is_test: bool) -> None:
        stem = path.rsplit("/", 1)[-1].removesuffix(".java")
        self.analysis = FileAnalysis(
            path=path, language="java", module_name=stem, is_test_file=is_test
        )
        self.fields: dict[int, dict[str, str]] = {}
        self.prefixes: dict[int, str] = {}

    def run(self, root: Node) -> FileAnalysis:
        analysis = self.analysis
        package = next((c for c in root.named_children if c.type == "package_declaration"), None)
        if package is not None:
            name = next((c for c in package.named_children if "identifier" in c.type), None)
            analysis.package = text(name)
            analysis.module_name = f"{analysis.package}.{analysis.module_name}"
        stem = analysis.module_name.rsplit(".", 1)[-1]
        analysis.add(SymbolDraft("module", stem, analysis.module_name, 1, end_line(root)))
        stack: list[tuple[Node, _Scope]] = [(root, _Scope(0))]
        while stack:
            node, scope = stack.pop()
            inner = self._handle(node, scope)
            if inner is not None:
                stack.extend((child, inner) for child in reversed(node.named_children))
        # Fields may be declared after the methods that use them: resolve field receivers afterwards.
        for call in analysis.calls:
            if call.receiver is None or call.receiver_type is not None:
                continue
            owner = call.caller
            while owner is not None and analysis.symbols[owner].kind not in {"class", "model"}:
                owner = analysis.symbols[owner].parent
            declared = self.fields.get(owner, {}) if owner is not None else {}
            attribute = call.receiver.removeprefix("this.")
            if attribute in declared:
                call.receiver_type, call.receiver_type_declared = declared[attribute], True
        return analysis

    def _handle(self, node: Node, scope: _Scope) -> _Scope | None:
        kind = node.type
        if kind == "type_identifier":
            self.analysis.type_names.add(text(node))
            return None
        if kind == "import_declaration":
            self._import(node)
            return None
        if kind in _TYPE_NODES:
            return self._type(node, scope)
        if kind in {"method_declaration", "constructor_declaration"} and scope.cls is not None:
            return self._method(node, scope)
        if kind == "field_declaration" and scope.cls is not None:
            self._field(node, scope)
        elif kind in {"local_variable_declaration", "formal_parameter"}:
            self._local(node, scope)
        elif kind == "method_invocation":
            self._invocation(node, scope)
        elif kind == "object_creation_expression":
            type_name = strip_generics(text(node.child_by_field_name("type")))
            self.analysis.calls.append(
                CallDraft(scope.symbol or None, type_name.rsplit(".", 1)[-1], None, line(node),
                          constructor=True)
            )  # fmt: skip
        return scope

    def _import(self, node: Node) -> None:
        target = next((c for c in node.named_children if "identifier" in c.type), None)
        static = any(child.type == "static" for child in node.children)
        wildcard = any(child.type == "asterisk" for child in node.children)
        module = text(target)
        if static and not wildcard and "." in module:
            owner, member = module.rsplit(".", 1)
            self.analysis.imports.append(
                ImportDraft(owner, line(node), names=[(member, member)], static=True)
            )
        else:
            self.analysis.imports.append(
                ImportDraft(module, line(node), wildcard=wildcard, static=static)
            )

    def _type(self, node: Node, scope: _Scope) -> _Scope:
        analysis = self.analysis
        name = text(node.child_by_field_name("name"))
        annotations = _annotations(node)
        names = [a.name for a in annotations]
        bases: list[str] = []
        implements: list[str] = []
        superclass = node.child_by_field_name("superclass")
        if superclass is not None:
            bases = [strip_generics(text(c)) for c in superclass.named_children]
        interfaces = node.child_by_field_name("interfaces")
        for type_list in interfaces.named_children if interfaces is not None else []:
            implements += [strip_generics(text(t)) for t in type_list.named_children]
        for clause in (c for c in node.named_children if c.type == "extends_interfaces"):
            for type_list in clause.named_children:
                bases += [strip_generics(text(t)) for t in type_list.named_children]
        kind = "class"
        details: dict[str, object] = {}
        if node.type != "class_declaration":
            details[node.type.removesuffix("_declaration")] = True
        if "Entity" in names:
            kind, details["framework"] = "model", "jpa"
        if "SpringBootApplication" in names:
            analysis.entry_points.append(
                EntryPointDraft("application", f"@SpringBootApplication {name}", line(node))
            )
        if scope.symbol:
            qualified = f"{analysis.symbols[scope.symbol].qualified_name}.{name}"
        else:
            qualified = f"{analysis.package}.{name}" if analysis.package else name
        index = analysis.add(
            SymbolDraft(
                kind,
                name,
                qualified,
                line(node),
                end_line(node),
                signature=compact(text(node).split("{", 1)[0]),
                parent=scope.symbol,
                decorators=names,
                bases=bases,
                implements=implements,
                details=details,
            )
        )
        mapping = next((a for a in annotations if a.name == "RequestMapping"), None)
        if mapping is not None:
            self.prefixes[index] = (
                mapping.values.get("value") or mapping.values.get("path") or [""]
            )[0]
        self.fields[index] = {}
        return _Scope(index, cls=index)

    def _method(self, node: Node, scope: _Scope) -> _Scope:
        analysis = self.analysis
        constructor = node.type == "constructor_declaration"
        name = text(node.child_by_field_name("name"))
        parameters = node.child_by_field_name("parameters")
        return_type = "" if constructor else text(node.child_by_field_name("type"))
        annotations = _annotations(node)
        names = [a.name for a in annotations]
        owner = scope.cls if scope.cls is not None else 0
        kind = "test" if _TEST_ANNOTATIONS & set(names) else "method"
        signature = compact(f"{return_type} {name}{text(parameters)}")
        index = analysis.add(
            SymbolDraft(
                kind,
                name,
                f"{analysis.symbols[owner].qualified_name}.{name}",
                line(node),
                end_line(node),
                signature=signature,
                parent=scope.symbol,
                decorators=names,
            )
        )
        modifiers = text(next((c for c in node.children if c.type == "modifiers"), None))
        if name == "main" and "static" in modifiers and "public" in modifiers:
            analysis.entry_points.append(EntryPointDraft("main", f"{name}(String[])", line(node)))
        for annotation in annotations:
            method = _MAPPINGS.get(annotation.name)
            if method is None:
                continue
            paths = annotation.values.get("value") or annotation.values.get("path") or [""]
            methods = annotation.values.get("method") or [method]
            for path in paths:
                analysis.routes.append(
                    RouteDraft(
                        [m.upper() for m in methods],
                        _join(self.prefixes.get(owner, ""), path),
                        "spring",
                        line(node),
                        handler_symbol=index,
                    )
                )
        return _Scope(index, cls=scope.cls)

    def _field(self, node: Node, scope: _Scope) -> None:
        if scope.cls is None:
            return
        type_text = text(node.child_by_field_name("type"))
        relation = next((a.name for a in _annotations(node) if a.name in _RELATIONS), None)
        for declarator in node.children_by_field_name("declarator"):
            name = text(declarator.child_by_field_name("name"))
            self.fields[scope.cls][name] = strip_generics(type_text)
            if relation is not None:
                target = generic_argument(type_text) or strip_generics(type_text)
                self.analysis.references.append(
                    ReferenceDraft(scope.cls, target, line(node), relation)
                )

    def _local(self, node: Node, scope: _Scope) -> None:
        type_text = strip_generics(text(node.child_by_field_name("type")))
        if node.type == "formal_parameter":
            scope.locals[text(node.child_by_field_name("name"))] = type_text
            return
        for declarator in node.children_by_field_name("declarator"):
            name = text(declarator.child_by_field_name("name"))
            value = declarator.child_by_field_name("value")
            if (
                type_text == "var"
                and value is not None
                and value.type == "object_creation_expression"
            ):
                scope.locals[name] = strip_generics(text(value.child_by_field_name("type")))
            elif type_text != "var":
                scope.locals[name] = type_text

    def _invocation(self, node: Node, scope: _Scope) -> None:
        name = text(node.child_by_field_name("name"))
        target = node.child_by_field_name("object")
        receiver = text(target) if target is not None else None
        receiver_type = scope.locals.get(receiver) if receiver is not None else None
        arguments = node.child_by_field_name("arguments")
        first = (
            string_value(arguments.named_children[0])
            if arguments and arguments.named_children
            else None
        )
        self.analysis.calls.append(
            CallDraft(
                scope.symbol or None,
                name,
                receiver,
                line(node),
                receiver_type=receiver_type,
                receiver_type_declared=receiver_type is not None,
                first_argument=first,
            )
        )


def extract(path: str, root: Node) -> FileAnalysis:
    return JavaExtractor(path, is_test_file(path)).run(root)
