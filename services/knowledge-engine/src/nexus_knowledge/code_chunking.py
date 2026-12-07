"""Code-aware boundaries for source files (RAG-004 `code` chunking, ADR-0033).

Tree-sitter parses the file; top-level definitions and statements become pieces, a definition larger than the
chunk size is split at its body's children (for example the methods of a class), and anything still too large
falls back to the recursive character splitter. Comments directly above a definition stay with it, and Python
decorators are part of the definition they decorate. `code_headings` names the enclosing definitions of every
offset ("Account.withdraw"), which becomes the chunk's section and citation location.

Limitations: functions assigned to variables (`const handler = () => {}`) are not named, and a section path
after a nested definition ends still names that definition until the next one starts.
"""

from __future__ import annotations

import bisect
from collections.abc import Callable
from typing import Any

from nexus_knowledge.code.analysis import _parser

Span = tuple[int, int]

GRAMMAR_BY_MEDIA_TYPE = {
    "text/x-python": "python",
    "text/javascript": "javascript",
    "text/x-typescript": "typescript",
    "text/x-tsx": "tsx",
    "text/x-java": "java",
}
_DEFINITIONS = {
    "python": {"class_definition", "function_definition"},
    "javascript": {"class_declaration", "function_declaration", "generator_function_declaration",
                   "method_definition"},
    "typescript": {"class_declaration", "abstract_class_declaration", "function_declaration",
                   "generator_function_declaration", "method_definition", "interface_declaration",
                   "enum_declaration"},
    "java": {"class_declaration", "interface_declaration", "enum_declaration", "record_declaration",
             "method_declaration", "constructor_declaration"},
}  # fmt: skip
_DEFINITIONS["tsx"] = _DEFINITIONS["typescript"]


class _Offsets:
    """Tree-sitter reports byte offsets; chunks and headings use character offsets."""

    def __init__(self, text: str) -> None:
        self._starts: list[int] = []
        position = 0
        for character in text:
            self._starts.append(position)
            position += len(character.encode())
        self._length = len(text)
        self._bytes = position

    def char(self, byte: int) -> int:
        if byte >= self._bytes:
            return self._length
        return max(0, bisect.bisect_right(self._starts, byte) - 1)


def _unwrap(node: Any) -> Any:
    """The definition inside a Python decorator or a JavaScript/TypeScript export."""
    if node.type == "decorated_definition":
        return node.child_by_field_name("definition") or node
    if node.type == "export_statement":
        return node.child_by_field_name("declaration") or node
    return node


def _line_start(text: str, offset: int) -> int:
    return text.rfind("\n", 0, offset) + 1


def _tree(grammar: str, text: str) -> tuple[Any, _Offsets]:
    return _parser(grammar).parse(text.encode()), _Offsets(text)


def code_headings(grammar: str, text: str) -> list[tuple[int, str]]:
    """`(character offset, qualified name)` for every named definition, in order."""
    tree, offsets = _tree(grammar, text)
    definitions = _DEFINITIONS[grammar]
    headings: list[tuple[int, str]] = []

    def walk(container: Any, prefix: str) -> None:
        for child in container.named_children:
            target = _unwrap(child)
            if target.type not in definitions:
                continue
            name_node = target.child_by_field_name("name")
            if name_node is None or not name_node.text:
                continue
            name = name_node.text.decode(errors="replace")
            qualified = f"{prefix}.{name}" if prefix else name
            headings.append((offsets.char(child.start_byte), qualified[:500]))
            body = target.child_by_field_name("body")
            if body is not None:
                walk(body, qualified)

    walk(tree.root_node, "")
    return sorted(headings)


def _boundaries(
    text: str, offsets: _Offsets, nodes: list[Any], start: int, end: int
) -> list[tuple[int, Any]]:
    """Line-start boundaries before each node; comments directly above a node move its boundary up."""
    result: list[tuple[int, Any]] = [(start, None)]
    pending: int | None = None
    for node in nodes:
        line = _line_start(text, offsets.char(node.start_byte))
        if node.type in {"comment", "line_comment", "block_comment"}:
            pending = line if pending is None else pending
            continue
        boundary = pending if pending is not None else line
        pending = None
        if result[-1][0] < boundary < end:
            result.append((boundary, node))
        elif result[-1][0] == boundary and result[-1][1] is None and boundary == start:
            result[-1] = (boundary, node)
    return result


def code_spans(
    grammar: str, text: str, size: int, fallback: Callable[[int, int], list[Span]]
) -> list[Span]:
    """Pieces covering `text`, each at most `size` characters unless `fallback` cannot split further."""
    tree, offsets = _tree(grammar, text)

    def split(node: Any, start: int, end: int) -> list[Span]:
        if end - start <= size:
            return [(start, end)]
        body = _unwrap(node).child_by_field_name("body") if node is not None else None
        if body is None or not body.named_children:
            return fallback(start, end)
        parts = _boundaries(text, offsets, list(body.named_children), start, end)
        if len(parts) == 1:
            return fallback(start, end)
        pieces: list[Span] = []
        for index, (left, child) in enumerate(parts):
            right = parts[index + 1][0] if index + 1 < len(parts) else end
            if child is None:
                pieces.extend([(left, right)] if right - left <= size else fallback(left, right))
            else:
                pieces.extend(split(child, left, right))
        return pieces

    parts = _boundaries(text, offsets, list(tree.root_node.named_children), 0, len(text))
    spans: list[Span] = []
    for index, (left, node) in enumerate(parts):
        right = parts[index + 1][0] if index + 1 < len(parts) else len(text)
        if right > left:
            spans.extend(split(node, left, right))
    return spans
