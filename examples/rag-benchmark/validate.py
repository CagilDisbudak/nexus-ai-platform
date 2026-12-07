"""Validate the NexusAI RAG evaluation benchmark in this directory.

The benchmark consists of a synthetic Markdown corpus (``corpus/``) and an evaluation dataset
(``dataset.jsonl``). This script checks that:

- every corpus document has a kebab-case ``.md`` file name, is 500-1200 words long, has a Markdown
  heading, and states on its first line that it is synthetic demonstration content;
- every dataset line is a JSON object with exactly the required fields and allowed metadata values;
- item ids are unique;
- every relevant document exists in ``corpus/``;
- every expected evidence string is 10-120 characters long and is a substring of at least one of the
  item's relevant documents after whitespace collapsing and case folding, and every relevant document is
  supported by at least one evidence string;
- multi-hop items name at least two relevant documents;
- unanswerable items have empty labels and the answer ``INSUFFICIENT_EVIDENCE``;
- the item type counts match the documented mix.

Usage (standard library only, Python 3.13)::

    python examples/rag-benchmark/validate.py

Exit status 0 means the benchmark is valid; exit status 1 lists every problem found.
"""

import json
import re
import sys
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BENCHMARK_DIR = Path(__file__).resolve().parent
CORPUS_DIR = BENCHMARK_DIR / "corpus"
DATASET_PATH = BENCHMARK_DIR / "dataset.jsonl"

REQUIRED_FIELDS = frozenset(
    {"id", "question", "expected_answer", "relevant_documents", "expected_evidence", "metadata"}
)
METADATA_FIELDS = frozenset({"type", "difficulty"})
ALLOWED_TYPES = ("factual", "paraphrase", "lexical", "multi_hop", "unanswerable")
ALLOWED_DIFFICULTIES = ("easy", "medium", "hard")
EXPECTED_TYPE_COUNTS = {
    "factual": 10,
    "paraphrase": 6,
    "lexical": 5,
    "multi_hop": 6,
    "unanswerable": 3,
}
UNANSWERABLE_ANSWER = "INSUFFICIENT_EVIDENCE"
EVIDENCE_LENGTH = (10, 120)
DOCUMENT_WORDS = (500, 1200)
SYNTHETIC_NOTICE = "synthetic demonstration content"

ID_PATTERN = re.compile(r"q\d{2,}")
FILENAME_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\.md")
HEADING_PATTERN = re.compile(r"^#{1,6} \S", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class Document:
    """A corpus document: its word count and its whitespace-collapsed, case-folded text."""

    words: int
    normalized: str


def normalize(text: str) -> str:
    """Collapse whitespace runs to single spaces and case-fold, as evidence matching requires."""
    return " ".join(text.split()).casefold()


def load_corpus(problems: list[str]) -> dict[str, Document]:
    """Check every Markdown document in ``corpus/`` and return it keyed by file name."""
    if not CORPUS_DIR.is_dir():
        problems.append(f"Corpus directory {CORPUS_DIR} does not exist.")
        return {}
    documents: dict[str, Document] = {}
    low, high = DOCUMENT_WORDS
    for path in sorted(CORPUS_DIR.glob("*.md")):
        name = path.name
        text = path.read_text(encoding="utf-8")
        words = len(text.split())
        if not FILENAME_PATTERN.fullmatch(name):
            problems.append(f"corpus/{name}: the file name is not kebab-case Markdown.")
        if not low <= words <= high:
            problems.append(f"corpus/{name}: {words} words, expected {low}-{high}.")
        first_line = text.splitlines()[0] if text else ""
        if SYNTHETIC_NOTICE not in first_line.casefold():
            problems.append(
                f"corpus/{name}: the first line must state that this is {SYNTHETIC_NOTICE}."
            )
        if not HEADING_PATTERN.search(text):
            problems.append(f"corpus/{name}: no Markdown heading found.")
        documents[name] = Document(words=words, normalized=normalize(text))
    if not documents:
        problems.append("The corpus contains no Markdown documents.")
    return documents


def check_string_list(
    value: object, field: str, where: str, problems: list[str]
) -> list[str] | None:
    """Return ``value`` when it is a list of unique non-empty strings; otherwise record a problem."""
    if not isinstance(value, list) or not all(
        isinstance(entry, str) and entry.strip() for entry in value
    ):
        problems.append(f"{where}: {field} must be a list of non-empty strings.")
        return None
    if len(set(value)) != len(value):
        problems.append(f"{where}: {field} contains duplicates.")
    return value


def check_metadata(value: object, where: str, problems: list[str]) -> str | None:
    """Return the item type when the metadata object is valid; otherwise record problems."""
    if not isinstance(value, dict):
        problems.append(f"{where}: metadata must be an object.")
        return None
    if set(value) != METADATA_FIELDS:
        problems.append(
            f"{where}: metadata must have exactly the fields {sorted(METADATA_FIELDS)}."
        )
    difficulty = value.get("difficulty")
    if difficulty not in ALLOWED_DIFFICULTIES:
        problems.append(
            f"{where}: metadata.difficulty {difficulty!r} is not one of {ALLOWED_DIFFICULTIES}."
        )
    item_type = value.get("type")
    if not isinstance(item_type, str) or item_type not in ALLOWED_TYPES:
        problems.append(f"{where}: metadata.type {item_type!r} is not one of {ALLOWED_TYPES}.")
        return None
    return item_type


def check_unanswerable(
    item: Mapping[str, Any],
    relevant: list[str],
    evidence: list[str],
    where: str,
    problems: list[str],
) -> None:
    """Unanswerable items carry no relevance or evidence labels and the fixed abstention answer."""
    if relevant:
        problems.append(f"{where}: unanswerable items must have no relevant_documents.")
    if evidence:
        problems.append(f"{where}: unanswerable items must have no expected_evidence.")
    if item["expected_answer"] != UNANSWERABLE_ANSWER:
        problems.append(
            f"{where}: unanswerable items must have expected_answer {UNANSWERABLE_ANSWER!r}."
        )


def check_answerable(
    item: Mapping[str, Any],
    item_type: str,
    relevant: list[str],
    evidence: list[str],
    documents: Mapping[str, Document],
    where: str,
    problems: list[str],
) -> None:
    """Answerable items name existing documents and evidence that is verbatim in those documents."""
    if item["expected_answer"] == UNANSWERABLE_ANSWER:
        problems.append(f"{where}: only unanswerable items may answer {UNANSWERABLE_ANSWER!r}.")
    if not relevant:
        problems.append(f"{where}: answerable items need at least one relevant document.")
    if not evidence:
        problems.append(f"{where}: answerable items need at least one evidence string.")
    if item_type == "multi_hop" and len(relevant) < 2:
        problems.append(f"{where}: multi_hop items need at least two relevant documents.")
    for name in relevant:
        if name not in documents:
            problems.append(f"{where}: relevant document {name!r} does not exist in corpus/.")
    known = [name for name in relevant if name in documents]
    supported: set[str] = set()
    low, high = EVIDENCE_LENGTH
    for text in evidence:
        needle = normalize(text)
        if not low <= len(needle) <= high:
            problems.append(
                f"{where}: evidence {text!r} has {len(needle)} characters, expected {low}-{high}."
            )
        matches = {name for name in known if needle in documents[name].normalized}
        if not matches:
            problems.append(f"{where}: evidence {text!r} is not found in any relevant document.")
        supported |= matches
    for name in known:
        if name not in supported:
            problems.append(
                f"{where}: relevant document {name!r} is not supported by any evidence string."
            )


def check_item(
    item: Mapping[str, Any], where: str, documents: Mapping[str, Document], problems: list[str]
) -> str | None:
    """Check one dataset item and return its type when its metadata is valid."""
    missing = sorted(REQUIRED_FIELDS - set(item))
    unexpected = sorted(set(item) - REQUIRED_FIELDS)
    if unexpected:
        problems.append(f"{where}: unexpected fields {unexpected}.")
    if missing:
        problems.append(f"{where}: missing fields {missing}.")
        return None
    item_id = item["id"]
    if not isinstance(item_id, str) or not ID_PATTERN.fullmatch(item_id):
        problems.append(f"{where}: id must be a string such as 'q01'.")
    for field in ("question", "expected_answer"):
        value = item[field]
        if not isinstance(value, str) or not value.strip():
            problems.append(f"{where}: {field} must be a non-empty string.")
    item_type = check_metadata(item["metadata"], where, problems)
    relevant = check_string_list(item["relevant_documents"], "relevant_documents", where, problems)
    evidence = check_string_list(item["expected_evidence"], "expected_evidence", where, problems)
    if item_type is None or relevant is None or evidence is None:
        return item_type
    if item_type == "unanswerable":
        check_unanswerable(item, relevant, evidence, where, problems)
    else:
        check_answerable(item, item_type, relevant, evidence, documents, where, problems)
    return item_type


def check_dataset(documents: Mapping[str, Document], problems: list[str]) -> Counter[str]:
    """Check every line of ``dataset.jsonl`` and return the number of items per type."""
    types: Counter[str] = Counter()
    if not DATASET_PATH.is_file():
        problems.append(f"Dataset file {DATASET_PATH} does not exist.")
        return types
    seen_ids: set[str] = set()
    lines = DATASET_PATH.read_text(encoding="utf-8").splitlines()
    for number, line in enumerate(lines, start=1):
        where = f"dataset.jsonl line {number}"
        if not line.strip():
            problems.append(f"{where}: blank line.")
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as error:
            problems.append(f"{where}: invalid JSON ({error.msg}).")
            continue
        if not isinstance(item, dict):
            problems.append(f"{where}: each line must be a JSON object.")
            continue
        item_id = item.get("id")
        if isinstance(item_id, str):
            where = f"{where} ({item_id})"
            if item_id in seen_ids:
                problems.append(f"{where}: duplicate id.")
            seen_ids.add(item_id)
        item_type = check_item(item, where, documents, problems)
        if item_type is not None:
            types[item_type] += 1
    if dict(types) != EXPECTED_TYPE_COUNTS:
        problems.append(
            f"Item type counts {dict(sorted(types.items()))} do not match the expected mix "
            f"{EXPECTED_TYPE_COUNTS}."
        )
    return types


def main() -> int:
    """Validate the benchmark, print a summary or the problems, and return the exit status."""
    problems: list[str] = []
    documents = load_corpus(problems)
    types = check_dataset(documents, problems)
    if problems:
        sys.stderr.write(f"Benchmark is invalid: {len(problems)} problem(s) found.\n")
        for problem in problems:
            sys.stderr.write(f"- {problem}\n")
        return 1
    width = max(len(name) for name in documents)
    summary = [f"Corpus: {len(documents)} documents"]
    summary += [f"  {name:<{width}}  {doc.words:>5} words" for name, doc in documents.items()]
    summary.append(f"Dataset: {sum(types.values())} items")
    summary += [f"  {item_type:<12} {types[item_type]:>3}" for item_type in ALLOWED_TYPES]
    summary.append("Benchmark is valid.")
    sys.stdout.write("\n".join(summary) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
