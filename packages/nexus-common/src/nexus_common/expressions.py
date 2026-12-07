"""A constrained expression language for workflow conditions and transforms (WF-003, ADR-0036).

Expressions use a small, Python-like syntax. They are parsed with `ast.parse(mode="eval")` (parsing never executes
code) and accepted only if every node is on an allowlist; evaluation walks the tree itself. Python's `eval`, `exec`,
attribute access on objects, imports, comprehensions, lambdas, and arbitrary calls are impossible.

Supported:

- literals: strings, integers, decimals, `true`/`false`/`null` (also `True`/`False`/`None`), lists, and objects
  (`{"a": 1}`);
- variables and their fields: `amount`, `input.customer.segment`, `items[0]`, `row["key"]`;
- arithmetic on numbers (`+ - * / // %`, unary `-`), `+` also joins strings and lists;
- comparisons (`== != < <= > >=`, chained), membership (`in`, `not in`), `and`, `or`, `not`;
- conditional values: `"high" if amount > 1000 else "low"`;
- functions: `len lower upper trim contains startswith endswith round abs min max int float str bool coalesce`.

Limits bound the cost of any expression: at most 1,000 characters and 200 syntax nodes, nesting depth 30, strings
and lists produced up to 10,000 elements, and no exponentiation. Unknown variables evaluate to an error, never to a
silent default (use `coalesce(x, default)`).
"""

from __future__ import annotations

import ast
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

MAX_LENGTH = 1000
MAX_NODES = 200
MAX_DEPTH = 30
MAX_SIZE = 10_000
_CONSTANT_NAMES = {"true": True, "false": False, "null": None}


class ExpressionError(ValueError):
    """The expression is invalid or cannot be evaluated; `position` is the 1-based column when known."""

    def __init__(self, message: str, position: int | None = None) -> None:
        super().__init__(message if position is None else f"{message} (at column {position})")
        self.message = message
        self.position = position


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _check_size(value: Any) -> Any:
    if isinstance(value, str | list | dict) and len(value) > MAX_SIZE:
        raise ExpressionError(f"Values are limited to {MAX_SIZE} elements.")
    return value


def _round(value: Any, digits: Any = 0) -> Any:
    if not _number(value) or not isinstance(digits, int) or isinstance(digits, bool):
        raise ExpressionError("round() expects a number and an integer.")
    return round(value, digits)


def _text(function: Callable[[str], Any]) -> Callable[[Any], Any]:
    def apply(value: Any) -> Any:
        if not isinstance(value, str):
            raise ExpressionError("This function expects text.")
        return function(value)

    return apply


def _contains(container: Any, item: Any) -> bool:
    if isinstance(container, str) and isinstance(item, str):
        return item in container
    if isinstance(container, list | dict):
        return item in container
    raise ExpressionError("contains() expects text or a list.")


def _length(value: Any) -> int:
    if not isinstance(value, str | list | dict):
        raise ExpressionError("len() expects text, a list, or an object.")
    return len(value)


def _absolute(value: Any) -> Any:
    if not _number(value):
        raise ExpressionError("abs() expects a number.")
    return abs(value)


def _coalesce(*values: Any) -> Any:
    return next((value for value in values if value is not None), None)


def _convert(kind: type) -> Callable[[Any], Any]:
    def convert(value: Any) -> Any:
        try:
            return _check_size(kind(value))
        except (TypeError, ValueError, OverflowError) as exc:
            raise ExpressionError(f"Cannot convert {value!r} with {kind.__name__}().") from exc

    return convert


def _aggregate(function: Callable[..., Any]) -> Callable[..., Any]:
    def apply(*values: Any) -> Any:
        items = values[0] if len(values) == 1 and isinstance(values[0], list) else list(values)
        if not items or not all(_number(item) for item in items):
            raise ExpressionError(f"{function.__name__}() expects numbers.")
        return function(items)

    return apply


FUNCTIONS: dict[str, Callable[..., Any]] = {
    "len": _length,
    "lower": _text(str.lower),
    "upper": _text(str.upper),
    "trim": _text(str.strip),
    "contains": _contains,
    "startswith": lambda value, prefix: _text(lambda text: text.startswith(str(prefix)))(value),
    "endswith": lambda value, suffix: _text(lambda text: text.endswith(str(suffix)))(value),
    "round": _round,
    "abs": _absolute,
    "min": _aggregate(min),
    "max": _aggregate(max),
    "int": _convert(int),
    "float": _convert(float),
    "str": _convert(str),
    "bool": _convert(bool),
    "coalesce": _coalesce,
}

_ARITHMETIC: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
}
_COMPARE: dict[type[ast.cmpop], Callable[[Any, Any], bool]] = {
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}
_ALLOWED = (
    ast.Expression,
    ast.Constant,
    ast.Name,
    ast.Load,
    ast.Attribute,
    ast.Subscript,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.UnaryOp,
    ast.Not,
    ast.USub,
    ast.UAdd,
    ast.BinOp,
    ast.Compare,
    ast.IfExp,
    ast.List,
    ast.Tuple,
    ast.Dict,
    ast.Call,
    *_ARITHMETIC,
    *_COMPARE,
)


@dataclass(frozen=True, slots=True)
class Expression:
    """A validated expression; evaluate it with `evaluate(variables)`."""

    source: str
    tree: ast.Expression = field(repr=False)
    names: frozenset[str]

    def evaluate(self, variables: Mapping[str, Any]) -> Any:
        return _check_size(_Evaluator(variables).visit(self.tree.body))


def _validate(node: ast.AST, depth: int, names: set[str], count: list[int]) -> None:
    count[0] += 1
    column = getattr(node, "col_offset", None)
    position = column + 1 if column is not None else None
    if count[0] > MAX_NODES:
        raise ExpressionError(f"Expressions are limited to {MAX_NODES} elements.")
    if depth > MAX_DEPTH:
        raise ExpressionError(
            f"Expressions are limited to a nesting depth of {MAX_DEPTH}.", position
        )
    if not isinstance(node, _ALLOWED):
        raise ExpressionError(f"{type(node).__name__} is not allowed in expressions.", position)
    if isinstance(node, ast.Constant) and not (
        node.value is None or isinstance(node.value, str | int | float | bool)
    ):
        raise ExpressionError(
            "Only text, numbers, booleans, and null are allowed as values.", position
        )
    if isinstance(node, ast.Name):
        if node.id.startswith("_"):
            raise ExpressionError("Names may not start with an underscore.", position)
        if node.id not in _CONSTANT_NAMES and node.id not in {"True", "False", "None"}:
            names.add(node.id)
    if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
        raise ExpressionError("Fields may not start with an underscore.", position)
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
            allowed = ", ".join(sorted(FUNCTIONS))
            raise ExpressionError(f"Only these functions can be called: {allowed}.", position)
        if node.keywords:
            raise ExpressionError("Functions take positional arguments only.", position)
        for argument in node.args:
            _validate(argument, depth + 1, names, count)
        return
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
        raise ExpressionError("Slices are not allowed.", position)
    for child in ast.iter_child_nodes(node):
        _validate(child, depth + 1, names, count)


def compile_expression(source: str) -> Expression:
    """Parse and validate an expression; raises `ExpressionError` with the reason and position."""
    if not isinstance(source, str) or not source.strip():
        raise ExpressionError("The expression is empty.")
    if len(source) > MAX_LENGTH:
        raise ExpressionError(f"Expressions are limited to {MAX_LENGTH} characters.")
    try:
        tree = ast.parse(source.strip(), mode="eval")
    except SyntaxError as exc:
        raise ExpressionError(f"Syntax error: {exc.msg}", exc.offset) from exc
    names: set[str] = set()
    _validate(tree, 0, names, [0])
    return Expression(source.strip(), tree, frozenset(names))


class _Evaluator:
    def __init__(self, variables: Mapping[str, Any]) -> None:
        self._variables = variables

    def visit(self, node: ast.AST) -> Any:
        handler = getattr(self, f"_{type(node).__name__}", None)
        if handler is None:  # validated trees never get here
            raise ExpressionError(f"{type(node).__name__} is not allowed in expressions.")
        return handler(node)

    def _Constant(self, node: ast.Constant) -> Any:  # noqa: N802 - dispatch on AST class names
        return node.value

    def _Name(self, node: ast.Name) -> Any:  # noqa: N802
        if node.id in _CONSTANT_NAMES:
            return _CONSTANT_NAMES[node.id]
        if node.id in {"True", "False", "None"}:
            return {"True": True, "False": False, "None": None}[node.id]
        if node.id not in self._variables:
            raise ExpressionError(f"Unknown variable {node.id!r}.", node.col_offset + 1)
        return self._variables[node.id]

    def _field(self, container: Any, key: Any, column: int) -> Any:
        if isinstance(container, Mapping):
            if key not in container:
                raise ExpressionError(f"Field {key!r} does not exist.", column)
            return container[key]
        if isinstance(container, list | str) and isinstance(key, int) and not isinstance(key, bool):
            if not -len(container) <= key < len(container):
                raise ExpressionError(f"Index {key} is out of range.", column)
            return container[key]
        raise ExpressionError(f"Cannot read {key!r} from a {type(container).__name__}.", column)

    def _Attribute(self, node: ast.Attribute) -> Any:  # noqa: N802
        return self._field(self.visit(node.value), node.attr, node.col_offset + 1)

    def _Subscript(self, node: ast.Subscript) -> Any:  # noqa: N802
        return self._field(self.visit(node.value), self.visit(node.slice), node.col_offset + 1)

    def _BoolOp(self, node: ast.BoolOp) -> Any:  # noqa: N802
        if isinstance(node.op, ast.And):
            result: Any = True
            for value in node.values:
                result = self.visit(value)
                if not result:
                    return result
            return result
        result = False
        for value in node.values:
            result = self.visit(value)
            if result:
                return result
        return result

    def _UnaryOp(self, node: ast.UnaryOp) -> Any:  # noqa: N802
        operand = self.visit(node.operand)
        if isinstance(node.op, ast.Not):
            return not operand
        if not _number(operand):
            raise ExpressionError("Signs apply to numbers only.", node.col_offset + 1)
        return -operand if isinstance(node.op, ast.USub) else +operand

    def _BinOp(self, node: ast.BinOp) -> Any:  # noqa: N802
        left, right = self.visit(node.left), self.visit(node.right)
        column = node.col_offset + 1
        if isinstance(node.op, ast.Add):
            if isinstance(left, str) and isinstance(right, str):
                return _check_size(left + right)
            if isinstance(left, list) and isinstance(right, list):
                return _check_size(left + right)
        if not (_number(left) and _number(right)):
            raise ExpressionError(
                "Arithmetic applies to numbers only (+ also joins text and lists).", column
            )
        try:
            result = _ARITHMETIC[type(node.op)](left, right)
        except ZeroDivisionError as exc:
            raise ExpressionError("Division by zero.", column) from exc
        if isinstance(result, float) and not math.isfinite(result):
            raise ExpressionError("The result is not a finite number.", column)
        return result

    def _Compare(self, node: ast.Compare) -> bool:  # noqa: N802
        left = self.visit(node.left)
        for operator, comparator in zip(node.ops, node.comparators, strict=True):
            right = self.visit(comparator)
            try:
                if not _COMPARE[type(operator)](left, right):
                    return False
            except TypeError as exc:
                raise ExpressionError(
                    f"Cannot compare {type(left).__name__} with {type(right).__name__}.",
                    node.col_offset + 1,
                ) from exc
            left = right
        return True

    def _IfExp(self, node: ast.IfExp) -> Any:  # noqa: N802
        return self.visit(node.body) if self.visit(node.test) else self.visit(node.orelse)

    def _List(self, node: ast.List) -> list[Any]:  # noqa: N802
        return [self.visit(item) for item in node.elts]

    def _Tuple(self, node: ast.Tuple) -> list[Any]:  # noqa: N802
        return [self.visit(item) for item in node.elts]

    def _Dict(self, node: ast.Dict) -> dict[Any, Any]:  # noqa: N802
        result: dict[Any, Any] = {}
        for key, value in zip(node.keys, node.values, strict=True):
            if key is None:
                raise ExpressionError("Object spreading is not allowed.", node.col_offset + 1)
            name = self.visit(key)
            if not isinstance(name, str):
                raise ExpressionError("Object keys must be text.", node.col_offset + 1)
            result[name] = self.visit(value)
        return result

    def _Call(self, node: ast.Call) -> Any:  # noqa: N802
        if not isinstance(node.func, ast.Name):  # validation allows named functions only
            raise ExpressionError("Only named functions can be called.", node.col_offset + 1)
        arguments = [self.visit(argument) for argument in node.args]
        try:
            return _check_size(FUNCTIONS[node.func.id](*arguments))
        except ExpressionError:
            raise
        except (TypeError, ValueError) as exc:
            raise ExpressionError(f"{node.func.id}(): {exc}", node.col_offset + 1) from exc


def evaluate(source: str, variables: Mapping[str, Any]) -> Any:
    """Compile and evaluate in one step."""
    return compile_expression(source).evaluate(variables)
