"""The constrained workflow expression language (WF-003): what it evaluates and what it refuses."""

from __future__ import annotations

from typing import Any

import pytest

from nexus_common.expressions import ExpressionError, compile_expression, evaluate

VARIABLES: dict[str, Any] = {
    "amount": 1500,
    "rate": 0.25,
    "segment": "Business",
    "tags": ["urgent", "kyc"],
    "input": {"customer": {"segment": "personal", "limits": [100, 200]}, "note": None},
}


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("amount > 1000", True),
        ("amount > 1000 and segment == 'Business'", True),
        ("not (amount < 10 or rate > 1)", True),
        ("100 <= amount < 2000", True),
        ("amount * rate + 5", 380.0),
        ("amount // 7 % 10", 4),
        ("-amount", -1500),
        ("'urgent' in tags", True),
        ("'aml' not in tags", True),
        ("input.customer.segment", "personal"),
        ("input['customer']['limits'][1]", 200),
        ("input.customer.limits[-1]", 200),
        ("'high' if amount > 1000 else 'low'", "high"),
        ("len(tags) == 2 and upper(segment) == 'BUSINESS'", True),
        ("contains(lower(segment), 'bus')", True),
        ("startswith(segment, 'Bu') and endswith(segment, 'ss')", True),
        ("round(rate * 3, 2)", 0.75),
        ("max(tags == [] and 1 or 2, 3)", 3),
        ("min([4, 2, 9])", 2),
        ("abs(-3)", 3),
        ("int('42') + float('0.5')", 42.5),
        ("str(amount) + ' EUR'", "1500 EUR"),
        ("bool(tags)", True),
        ("coalesce(input.note, 'none')", "none"),
        ("tags + ['new']", ["urgent", "kyc", "new"]),
        ("{'segment': segment, 'big': amount > 1000}", {"segment": "Business", "big": True}),
        ("true and not false", True),
        ("null == None", True),
        ("trim('  x ')", "x"),
    ],
)
def test_expressions_evaluate(source: str, expected: Any) -> None:
    assert (
        evaluate(source, VARIABLES) == pytest.approx(expected)
        if isinstance(expected, float)
        else evaluate(source, VARIABLES) == expected
    )


def test_referenced_names_are_reported() -> None:
    expression = compile_expression("amount > limit and segment in allowed and true")
    assert expression.names == {"amount", "limit", "segment", "allowed"}


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        ("__import__('os').system('id')", "Only these functions"),
        ("_secret > 1", "underscore"),
        ("open('/etc/passwd')", "Only these functions"),
        ("eval('1')", "Only these functions"),
        ("segment.__class__", "underscore"),
        ("segment.upper()", "Only these functions"),  # no method calls on objects
        ("[x for x in tags]", "ListComp"),
        ("lambda: 1", "Lambda"),
        ("2 ** 100000", "Pow"),
        ("(amount := 1)", "NamedExpr"),
        ("tags[0:1]", "Slices"),
        ("f'{amount}'", "JoinedStr"),
        ("len(tags, key=1)", "positional"),
        ("b'bytes'", "Only text, numbers"),
        ("", "empty"),
        ("amount >", "Syntax error"),
        ("x" * 1001, "1000 characters"),
        ("[" + ",".join(["1"] * 250) + "]", "200 elements"),
        ("(" * 40 + "1" + ")" * 40 + " + " + "-" * 40 + "1", "nesting depth"),
    ],
)
def test_unsafe_or_invalid_expressions_are_rejected(source: str, reason: str) -> None:
    with pytest.raises(ExpressionError, match=reason):
        compile_expression(source)


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        ("missing > 1", "Unknown variable 'missing'"),
        ("input.unknown", "does not exist"),
        ("tags[5]", "out of range"),
        ("amount / 0", "Division by zero"),
        ("segment - 1", "numbers only"),
        ("segment < 3", "Cannot compare"),
        ("len(amount)", "len\\(\\) expects"),
        ("int('x')", "Cannot convert"),
        ("lower(5)", "expects text"),
        ("amount.value", "Cannot read"),
    ],
)
def test_evaluation_errors_are_explicit(source: str, reason: str) -> None:
    with pytest.raises(ExpressionError, match=reason):
        evaluate(source, VARIABLES)


def test_values_produced_are_bounded() -> None:
    big = {"text": "x" * 6000}
    with pytest.raises(ExpressionError, match="limited to 10000"):
        evaluate("text + text", big)
    assert compile_expression("amount > 1").evaluate({"amount": 2}) is True
