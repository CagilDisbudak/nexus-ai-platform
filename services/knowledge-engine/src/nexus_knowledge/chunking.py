"""Chunking strategies (RAG-004): fixed-size, recursive character, token-based, and Markdown heading.

Strategies work on character spans, never on copies, so every chunk keeps its exact offsets in the
extracted text, its page, and the heading path of the section it starts in. Chunks never cross a page.
Sizes are characters, except for the token strategy, which counts tokens of the embedding model's tokenizer
(or a word/punctuation approximation for embedders without one).
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass
from typing import Protocol

from nexus_knowledge.extraction import ExtractedDocument, Page

PAGE_SEPARATOR = "\n\n"
SIZE_LIMITS = {
    "fixed": (100, 8000),
    "recursive": (100, 8000),
    "markdown": (100, 8000),
    "token": (16, 2048),
}
DEFAULTS = {
    "fixed": (800, 100),
    "recursive": (800, 120),
    "markdown": (1200, 0),
    "token": (200, 30),
}
_SEPARATORS = ("\n\n", "\n", ". ", "? ", "! ", "; ", ", ", " ", "")
_WORD = re.compile(r"\w+|[^\w\s]")

Span = tuple[int, int]


class Tokenizer(Protocol):
    def offsets(self, text: str) -> list[Span]: ...


class RegexTokenizer:
    """Words and punctuation marks; approximates subword tokenizers (documented, used as a fallback)."""

    def offsets(self, text: str) -> list[Span]:
        return [match.span() for match in _WORD.finditer(text)]


@dataclass(frozen=True, slots=True)
class ChunkingConfig:
    strategy: str
    size: int
    overlap: int

    def validate(self) -> None:
        if self.strategy not in SIZE_LIMITS:
            raise ValueError(f"Unknown chunking strategy {self.strategy!r}.")
        low, high = SIZE_LIMITS[self.strategy]
        unit = "tokens" if self.strategy == "token" else "characters"
        if not low <= self.size <= high:
            raise ValueError(f"Chunk size must be between {low} and {high} {unit}.")
        if not 0 <= self.overlap < self.size // 2 + 1:
            raise ValueError("Chunk overlap must be at least 0 and at most half the chunk size.")


@dataclass(frozen=True, slots=True)
class ChunkDraft:
    text: str
    page: int | None
    section: str
    start: int
    end: int
    token_count: int


def _trim(text: str, span: Span) -> Span | None:
    start, end = span
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return (start, end) if end > start else None


def _fixed_spans(text: str, start: int, end: int, size: int, overlap: int) -> list[Span]:
    spans: list[Span] = []
    position = start
    while position < end:
        stop = min(position + size, end)
        if stop < end:
            # Prefer to end at whitespace in the last fifth of the window instead of mid-word.
            boundary = text.rfind(" ", position + size * 4 // 5, stop)
            newline = text.rfind("\n", position + size * 4 // 5, stop)
            cut = max(boundary, newline)
            if cut > position:
                stop = cut
        spans.append((position, stop))
        if stop >= end:
            break
        position = max(stop - overlap, position + 1)
    return spans


def _split_by(text: str, start: int, end: int, separator: str) -> list[Span]:
    pieces: list[Span] = []
    cursor = start
    while True:
        found = text.find(separator, cursor, end)
        if found == -1:
            break
        pieces.append((cursor, found + len(separator)))
        cursor = found + len(separator)
    if cursor < end:
        pieces.append((cursor, end))
    return pieces


def _recursive_pieces(text: str, start: int, end: int, size: int, level: int = 0) -> list[Span]:
    if end - start <= size:
        return [(start, end)]
    for index in range(level, len(_SEPARATORS)):
        separator = _SEPARATORS[index]
        if separator == "":
            return _fixed_spans(text, start, end, size, 0)
        pieces = _split_by(text, start, end, separator)
        if len(pieces) > 1:
            result: list[Span] = []
            for piece_start, piece_end in pieces:
                if piece_end - piece_start > size:
                    result.extend(_recursive_pieces(text, piece_start, piece_end, size, index + 1))
                else:
                    result.append((piece_start, piece_end))
            return result
    return [(start, end)]


def _merge(pieces: list[Span], size: int, overlap: int) -> list[Span]:
    """Merge adjacent pieces up to `size`; a new chunk repeats trailing pieces up to `overlap` characters."""
    chunks: list[Span] = []
    current: list[Span] = []
    for piece in pieces:
        length = current[-1][1] - current[0][0] if current else 0
        if current and length + (piece[1] - piece[0]) > size:
            chunks.append((current[0][0], current[-1][1]))
            carried: list[Span] = []
            for previous in reversed(current):
                carried_length = (carried[0][1] if carried else previous[1]) - previous[0]
                if carried_length > overlap:
                    break
                carried.insert(0, previous)
            # Never carry so much that the next chunk cannot grow.
            while carried and carried[-1][1] - carried[0][0] + (piece[1] - piece[0]) > size:
                carried.pop(0)
            current = carried
        current.append(piece)
    if current:
        chunks.append((current[0][0], current[-1][1]))
    return chunks


def _recursive_spans(text: str, start: int, end: int, size: int, overlap: int) -> list[Span]:
    return _merge(_recursive_pieces(text, start, end, size), size, overlap)


def _token_spans(page: Page, size: int, overlap: int, tokenizer: Tokenizer) -> list[Span]:
    offsets = tokenizer.offsets(page.text)
    spans: list[Span] = []
    step = max(1, size - overlap)
    for first in range(0, len(offsets), step):
        window = offsets[first : first + size]
        spans.append((window[0][0], window[-1][1]))
        if first + size >= len(offsets):
            break
    return spans


def _markdown_spans(page: Page, size: int, overlap: int) -> list[Span]:
    boundaries = sorted({0, *(offset for offset, _ in page.headings), len(page.text)})
    spans: list[Span] = []
    for start, end in itertools.pairwise(boundaries):
        spans.extend(_recursive_spans(page.text, start, end, size, overlap))
    return spans


def chunk_document(
    document: ExtractedDocument, config: ChunkingConfig, tokenizer: Tokenizer
) -> list[ChunkDraft]:
    config.validate()
    drafts: list[ChunkDraft] = []
    base = 0
    for page in document.pages:
        text = page.text
        if config.strategy == "fixed":
            spans = _fixed_spans(text, 0, len(text), config.size, config.overlap)
        elif config.strategy == "recursive":
            spans = _recursive_spans(text, 0, len(text), config.size, config.overlap)
        elif config.strategy == "token":
            spans = _token_spans(page, config.size, config.overlap, tokenizer)
        else:
            spans = _markdown_spans(page, config.size, config.overlap)
        for span in spans:
            trimmed = _trim(text, span)
            if trimmed is None:
                continue
            start, end = trimmed
            chunk_text = text[start:end]
            drafts.append(
                ChunkDraft(
                    text=chunk_text,
                    page=page.number,
                    section=page.section_at(start)[:500],
                    start=base + start,
                    end=base + end,
                    token_count=len(tokenizer.offsets(chunk_text)),
                )
            )
        base += len(text) + len(PAGE_SEPARATOR)
    return drafts


def embedding_input(draft_text: str, section: str) -> str:
    """Text sent to the embedder: the section path gives short chunks their context."""
    return f"{section}\n\n{draft_text}" if section else draft_text
