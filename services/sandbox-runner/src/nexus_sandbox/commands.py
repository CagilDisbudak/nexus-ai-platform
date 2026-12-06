"""The allowlisted sandbox commands: fixed argument vectors and parsers for their (untrusted) reports.

Commands never go through a shell. Every run is wrapped in coreutils ``timeout`` inside the container (SIGTERM at
the limit, SIGKILL five seconds later); the runner also enforces its own deadline on the connection.
"""

from __future__ import annotations

import json
import re
from typing import Any

# Untrusted input is bounded and parsed safely, see parse_junit.
from xml.etree import ElementTree  # nosec B405

WORKSPACE = "/workspace"
KILL_AFTER_SECONDS = 5
TIMEOUT_EXIT_CODES = frozenset({124, 137})
MAX_CASES = 1000
MAX_FINDINGS = 500
MAX_MESSAGE = 1000
MAX_REPORT_BYTES = 8 * 1024 * 1024
# Test code is excluded from security scans (top-level and nested test packages, pytest file conventions).
BANDIT_EXCLUDES = "./tests/*,*/tests/*,./test/*,*/test/*,*/test_*.py,*_test.py,*/conftest.py"
# Hooks and fsmonitor commands are disabled even if code in the sandbox rewrote .git/config.
GIT = [
    "git",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "color.ui=false",
]
GIT_EXCLUDES = "__pycache__/\n*.py[cod]\n.pytest_cache/\n"
_STAT_SUMMARY = re.compile(
    r"(\d+) files? changed(?:, (\d+) insertions?\(\+\))?(?:, (\d+) deletions?\(-\))?"
)
_COMMIT = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")


def timed(argv: list[str], seconds: int) -> list[str]:
    return ["timeout", "-k", str(KILL_AFTER_SECONDS), str(seconds), *argv]


def pytest_argv(report_path: str) -> list[str]:
    return [
        "python",
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        f"--junitxml={report_path}",
    ]


def bandit_argv(report_path: str) -> list[str]:
    return ["bandit", "-r", ".", "-f", "json", "-o", report_path, "-q", "-x", BANDIT_EXCLUDES]


def git(*args: str) -> list[str]:
    return [*GIT, *args]


def clean(text: str, limit: int = MAX_MESSAGE) -> str:
    """Untrusted text made storable: no NUL characters (PostgreSQL rejects them), bounded length."""
    return text.replace("\x00", "\N{REPLACEMENT CHARACTER}")[:limit]


def _number(value: str | None) -> float:
    try:
        return round(float(value or 0), 3)
    except ValueError:
        return 0.0


def parse_junit(data: bytes) -> dict[str, Any]:
    """Summarize a pytest JUnit XML report into totals and test cases.

    The report is written by code under test, so it is untrusted: its size is bounded before parsing, and the
    expat parser bundled with Python 3.13 rejects entity-expansion attacks and never resolves external entities.
    """
    root = ElementTree.fromstring(data)  # noqa: S314  # nosec B314
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    counts = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    cases: list[dict[str, Any]] = []
    for case in root.iter("testcase"):
        status, message = "passed", ""
        for child, name in (("failure", "failed"), ("error", "error"), ("skipped", "skipped")):
            element = case.find(child)
            if element is not None:
                status = name
                message = element.get("message") or (element.text or "")
                break
        counts[{"error": "errors"}.get(status, status)] += 1
        if len(cases) < MAX_CASES:
            cases.append(
                {
                    "classname": clean(case.get("classname", ""), 300),
                    "name": clean(case.get("name", ""), 300),
                    "status": status,
                    "time": _number(case.get("time")),
                    "message": clean(message),
                }
            )
    duration = sum(_number(suite.get("time")) for suite in suites)
    total = sum(counts.values())
    return {
        **counts,
        "total": total,
        "duration": round(duration, 3),
        "cases": cases,
        "cases_truncated": total > len(cases),
    }


def parse_bandit(data: bytes) -> dict[str, Any]:
    """Summarize a Bandit JSON report into findings and counts by severity."""
    report = json.loads(data)
    if not isinstance(report, dict):
        raise ValueError("The Bandit report is not a JSON object.")
    counts = {"HIGH": 0, "MEDIUM": 0, "LOW": 0, "UNDEFINED": 0}
    findings: list[dict[str, Any]] = []
    for item in report.get("results") or []:
        if not isinstance(item, dict):
            continue
        severity = str(item.get("issue_severity", "UNDEFINED")).upper()
        counts[severity if severity in counts else "UNDEFINED"] += 1
        if len(findings) < MAX_FINDINGS:
            filename = str(item.get("filename", ""))
            findings.append(
                {
                    "test_id": clean(str(item.get("test_id", "")), 16),
                    "test_name": clean(str(item.get("test_name", "")), 100),
                    "severity": severity,
                    "confidence": str(item.get("issue_confidence", "UNDEFINED")).upper(),
                    "filename": clean(filename.removeprefix("./"), 1024),
                    "line": item.get("line_number")
                    if isinstance(item.get("line_number"), int)
                    else 0,
                    "text": clean(str(item.get("issue_text", ""))),
                }
            )
    errors = [
        {
            "filename": clean(str(e.get("filename", "")).removeprefix("./"), 1024),
            "reason": clean(str(e.get("reason", ""))),
        }
        for e in (report.get("errors") or [])[:100]
        if isinstance(e, dict)
    ]
    total = sum(counts.values())
    return {
        "findings": findings,
        "counts": counts,
        "total": total,
        "errors": errors,
        "findings_truncated": total > len(findings),
    }


def parse_stat(stat: str) -> dict[str, int]:
    match = _STAT_SUMMARY.search(stat)
    if match is None:
        return {"files_changed": 0, "insertions": 0, "deletions": 0}
    return {
        "files_changed": int(match.group(1)),
        "insertions": int(match.group(2) or 0),
        "deletions": int(match.group(3) or 0),
    }


def parse_commit(output: str) -> str | None:
    value = output.strip()
    return value if _COMMIT.match(value) else None
