"""Language-neutral results of parsing one file, plus small Tree-sitter helpers shared by the extractors.

Extractors only report what the syntax says (definitions, imports as written, calls with their receiver
text, decorators, route registrations). Resolving names across files happens later in `graph`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from tree_sitter import Node

HTTP_METHODS = ("get", "post", "put", "patch", "delete", "head", "options")
_SPACE = re.compile(r"\s+")


@dataclass(slots=True)
class SymbolDraft:
    kind: str
    name: str
    qualified_name: str
    start_line: int
    end_line: int
    signature: str = ""
    parent: int | None = None
    decorators: list[str] = field(default_factory=list)
    bases: list[str] = field(default_factory=list)
    implements: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)
    exported: bool = False


@dataclass(slots=True)
class ImportDraft:
    module: str
    line: int
    level: int = 0
    names: list[tuple[str, str]] = field(default_factory=list)
    alias: str | None = None
    wildcard: bool = False
    static: bool = False


@dataclass(slots=True)
class CallDraft:
    caller: int | None
    name: str
    receiver: str | None
    line: int
    receiver_type: str | None = None
    receiver_type_declared: bool = False
    first_argument: str | None = None
    constructor: bool = False


@dataclass(slots=True)
class RouteDraft:
    methods: list[str]
    route: str
    framework: str
    line: int
    handler: str | None = None
    handler_symbol: int | None = None
    viewset: bool = False
    router: str | None = None


@dataclass(slots=True)
class IncludeDraft:
    prefix: str
    line: int
    module: str | None = None
    router: str | None = None


@dataclass(slots=True)
class ReferenceDraft:
    source: int
    target: str
    line: int
    relation: str


@dataclass(slots=True)
class EntryPointDraft:
    kind: str
    detail: str
    line: int


@dataclass(slots=True)
class FileAnalysis:
    path: str
    language: str
    module_name: str
    is_test_file: bool
    package: str = ""
    symbols: list[SymbolDraft] = field(default_factory=list)
    imports: list[ImportDraft] = field(default_factory=list)
    calls: list[CallDraft] = field(default_factory=list)
    routes: list[RouteDraft] = field(default_factory=list)
    includes: list[IncludeDraft] = field(default_factory=list)
    references: list[ReferenceDraft] = field(default_factory=list)
    entry_points: list[EntryPointDraft] = field(default_factory=list)
    type_names: set[str] = field(default_factory=set)
    default_export: str | None = None
    error_count: int = 0

    def add(self, symbol: SymbolDraft) -> int:
        self.symbols.append(symbol)
        return len(self.symbols) - 1

    def top_level(self, name: str) -> int | None:
        """A definition directly inside the module (the module symbol is index 0)."""
        for index, symbol in enumerate(self.symbols):
            if symbol.parent == 0 and symbol.name == name and symbol.kind != "endpoint":
                return index
        return None

    def children(self, parent: int, name: str | None = None) -> list[int]:
        return [
            index
            for index, symbol in enumerate(self.symbols)
            if symbol.parent == parent and (name is None or symbol.name == name)
        ]


def text(node: Node | None) -> str:
    if node is None or node.text is None:
        return ""
    return node.text.decode("utf-8", errors="replace")


def line(node: Node) -> int:
    return node.start_point[0] + 1


def end_line(node: Node) -> int:
    return node.end_point[0] + 1


def compact(value: str, limit: int = 300) -> str:
    return _SPACE.sub(" ", value).strip()[:limit]


def string_value(node: Node | None) -> str | None:
    """The value of a plain string literal (None for interpolated or non-string expressions)."""
    if node is None:
        return None
    if node.type == "concatenated_string":
        parts = [string_value(child) for child in node.named_children]
        return None if any(part is None for part in parts) else "".join(p or "" for p in parts)
    if node.type not in {"string", "string_literal", "template_string"}:
        return None
    pieces: list[str] = []
    for child in node.named_children:
        if child.type in {"string_content", "string_fragment", "escape_sequence"}:
            pieces.append(text(child))
        elif child.type not in {"string_start", "string_end"}:
            return None  # interpolation
    return "".join(pieces)


def count_errors(root: Node) -> int:
    if not root.has_error:
        return 0
    errors = 0
    stack = [root]
    while stack:
        node = stack.pop()
        if node.is_error or node.is_missing:
            errors += 1
        if node.has_error:
            stack.extend(node.children)
    return max(errors, 1)


def strip_generics(type_text: str) -> str:
    """`List<Account>` → `List`, `Base[T]` → `Base`, `pkg.Type` stays as written."""
    for opener in ("<", "["):
        if opener in type_text:
            type_text = type_text.split(opener, 1)[0]
    return type_text.strip()


def generic_argument(type_text: str) -> str | None:
    """The last type argument (`List<Account>` → `Account`), used for collection relations."""
    for opener, closer in (("<", ">"), ("[", "]")):
        if opener in type_text and type_text.endswith(closer):
            inner = type_text[type_text.index(opener) + 1 : -1].split(",")[-1].strip()
            return generic_argument(inner) or strip_generics(inner).strip("'\"") or None
    return None
