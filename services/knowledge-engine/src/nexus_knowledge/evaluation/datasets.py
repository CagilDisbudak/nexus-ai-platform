"""Evaluation dataset files: JSON arrays, JSON Lines, and CSV (EVAL-002).

Every format carries the same fields per item: `question` (required), `expected_answer`, `relevant_documents`
(filenames, titles, or document IDs), `expected_evidence`, and `metadata` (a JSON object). An optional `id` is
kept as `metadata.id`, so labels such as `q07` survive the import. In CSV files the list fields are separated by
`|` and `metadata` is a JSON object in its column.

A file is imported completely or not at all: every invalid row is reported with its row number (the line for
JSON Lines, the record after the header for CSV, the position from 1 for JSON arrays), and nothing is stored.
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Literal

from pydantic import ValidationError

from nexus_knowledge.evaluation.schemas import EvaluationItemIn

Format = Literal["json", "jsonl", "csv"]
FIELDS = ("question", "expected_answer", "relevant_documents", "expected_evidence", "metadata")
_LIST_FIELDS = ("relevant_documents", "expected_evidence")
_EXTENSIONS: dict[str, Format] = {
    ".json": "json",
    ".jsonl": "jsonl",
    ".ndjson": "jsonl",
    ".csv": "csv",
}
_MAX_REPORTED_ERRORS = 100


@dataclass(frozen=True, slots=True)
class RowError:
    row: int
    field: str
    code: str
    message: str

    def as_problem(self) -> dict[str, str]:
        entry = {"row": str(self.row), "code": self.code, "message": self.message}
        if self.field:
            entry["field"] = self.field
        return entry


class DatasetFileError(ValueError):
    """The file cannot be imported; `errors` lists every problem found (row by row where possible)."""

    def __init__(self, code: str, detail: str, errors: list[RowError] | None = None) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.errors = errors or []


def detect_format(filename: str, data: bytes, declared: str | None = None) -> Format:
    if declared:
        if declared not in ("json", "jsonl", "csv"):
            raise DatasetFileError(
                "unsupported_format", "The format must be one of json, jsonl, or csv."
            )
        return declared  # type: ignore[return-value]
    by_extension = _EXTENSIONS.get(PurePosixPath(filename.lower()).suffix)
    if by_extension is not None:
        return by_extension
    stripped = data.lstrip()
    if stripped.startswith(b"["):
        return "json"
    if stripped.startswith(b"{"):
        return "jsonl"
    raise DatasetFileError(
        "unsupported_format",
        "Cannot tell the file format: use a .json, .jsonl, or .csv file name, or name the format.",
    )


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DatasetFileError("invalid_encoding", "Dataset files must be UTF-8 encoded.") from exc


Rows = list[tuple[int, Any]]


def _json_rows(text: str, errors: list[RowError]) -> Rows:
    del errors  # a JSON array parses completely or not at all
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DatasetFileError(
            "invalid_json", f"The file is not valid JSON (line {exc.lineno}: {exc.msg})."
        ) from exc
    if not isinstance(value, list):
        raise DatasetFileError("invalid_json", "A JSON dataset must be an array of items.")
    return list(enumerate(value, start=1))


def _jsonl_rows(text: str, errors: list[RowError]) -> Rows:
    rows: Rows = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            rows.append((line_number, json.loads(line)))
        except json.JSONDecodeError as exc:
            errors.append(RowError(line_number, "", "invalid_json", f"Invalid JSON: {exc.msg}."))
    return rows


def _split(value: str) -> list[str]:
    return [part.strip() for part in value.split("|") if part.strip()]


def _csv_rows(text: str, errors: list[RowError]) -> Rows:
    reader = csv.DictReader(io.StringIO(text, newline=""))
    header = [name.strip() for name in reader.fieldnames or []]
    if "question" not in header:
        raise DatasetFileError("invalid_csv", "The CSV header must contain a question column.")
    unknown = [name for name in header if name not in (*FIELDS, "id")]
    if unknown:
        raise DatasetFileError(
            "invalid_csv",
            f"Unknown CSV columns: {', '.join(unknown)}. Allowed: id, {', '.join(FIELDS)}.",
        )
    reader.fieldnames = header
    rows: Rows = []
    for number, record in enumerate(reader, start=1):
        if None in record:
            errors.append(
                RowError(number, "", "invalid_csv", "The row has more cells than the header.")
            )
            continue
        if not any((value or "").strip() for value in record.values()):
            continue
        item: dict[str, Any] = {}
        valid = True
        for name, raw in record.items():
            value = (raw or "").strip()
            if name in _LIST_FIELDS:
                item[name] = _split(value)
            elif name == "metadata":
                if not value:
                    item[name] = {}
                    continue
                try:
                    item[name] = json.loads(value)
                except json.JSONDecodeError:
                    valid = False
                    errors.append(
                        RowError(
                            number, "metadata", "invalid_json", "Metadata must be a JSON object."
                        )
                    )
            elif value or name == "question":
                item[name] = value
        if valid:
            rows.append((number, item))
    return rows


def _item(row: int, raw: Any, errors: list[RowError]) -> EvaluationItemIn | None:
    if not isinstance(raw, dict):
        errors.append(RowError(row, "", "invalid_item", "Each item must be a JSON object."))
        return None
    values = dict(raw)
    identifier = values.pop("id", None)
    if identifier is not None:
        if not isinstance(identifier, str | int) or isinstance(identifier, bool):
            errors.append(RowError(row, "id", "invalid_id", "The id must be a string or a number."))
            return None
        metadata = values.get("metadata")
        if isinstance(metadata, dict) and "id" not in metadata:
            values["metadata"] = {"id": str(identifier), **metadata}
        elif "metadata" not in values:
            values["metadata"] = {"id": str(identifier)}
    try:
        return EvaluationItemIn.model_validate(values)
    except ValidationError as exc:
        for error in exc.errors():
            location = ".".join(str(part) for part in error.get("loc", ()))
            errors.append(
                RowError(row, location, str(error.get("type", "invalid")), str(error.get("msg")))
            )
        return None


def parse_items(
    filename: str, data: bytes, declared: str | None = None
) -> tuple[Format, list[EvaluationItemIn]]:
    """Validate a dataset file completely; raises `DatasetFileError` listing every invalid row."""
    file_format = detect_format(filename, data, declared)
    text = _decode(data)
    loaders = {"json": _json_rows, "jsonl": _jsonl_rows, "csv": _csv_rows}
    errors: list[RowError] = []
    rows = loaders[file_format](text, errors)
    items = [item for row, raw in rows if (item := _item(row, raw, errors)) is not None]
    if errors:
        errors.sort(key=lambda error: error.row)
        reported = errors[:_MAX_REPORTED_ERRORS]
        more = len(errors) - len(reported)
        raise DatasetFileError(
            "invalid_rows",
            f"{len(errors)} problem(s) found in the file"
            + (f"; the first {len(reported)} are listed" if more else "")
            + ". Nothing was imported.",
            reported,
        )
    if not items:
        raise DatasetFileError("empty_dataset", "The file contains no items.")
    return file_format, items
