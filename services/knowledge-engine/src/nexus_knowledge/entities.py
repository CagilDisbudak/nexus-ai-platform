"""Heuristic, model-free entity extraction for the document entity graph (RAG-002, RAG-006 GraphRAG, ADR-0034).

This is a deterministic heuristic, not a trained named-entity recognizer: it finds the kinds of names that policy,
process, and technical documents spell out explicitly, and it will miss entities written in plain lowercase and
occasionally take a capitalized sentence opening for a name. GraphRAG results built on it are labeled accordingly.

Rules, applied in this order (a span claimed by an earlier rule is not matched again):

1. Parenthesized definitions: "Change Advisory Board (CAB)". The words before the parenthesis whose initials spell
   the acronym become one entity and the acronym becomes its alias. A definition anywhere in a document applies
   to all of the document's chunks.
2. Backticked terms: `daily_limit`, `POST /accounts`.
3. Capitalized multi-word phrases: "Chief Risk Officer", "Data Retention and Deletion Policy" (the connectors
   of, for, and, the, & may join capitalized words; a phrase may continue on the next line of a wrapped
   paragraph). A stop word that merely opens a sentence is dropped ("The Chief Risk Officer" → "Chief Risk
   Officer"); single capitalized words are not entities.
4. Defined names written in any case ("suspicious activity report (SAR)" also finds a later "Suspicious
   Activity Report").
5. Code identifiers: dotted names (accounts.services), snake_case names containing an underscore
   (update_daily_limit), and CamelCase names (AccountViewSet).
6. Acronyms: 2 to 6 capitals, optionally followed by digits and hyphenated parts (AML, MFA, LCT-01, AES-256). An
   acronym the document defines counts as a mention of its definition.

Keys are case-folded with whitespace collapsed; the display name is the most frequent surface form. Each chunk
keeps at most `MAX_ENTITIES_PER_CHUNK` entities (most mentioned first). `query_entities` produces the lookup keys
for a question at search time.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

MAX_ENTITIES_PER_CHUNK = 20
MAX_QUERY_CANDIDATES = 300
_MAX_PHRASE_WORDS = 8
_MAX_NGRAM = 6
_MAX_NAME_CHARACTERS = 200

STOP_WORDS = frozenset(
    [
        "a",
        "about",
        "above",
        "after",
        "again",
        "against",
        "all",
        "also",
        "although",
        "always",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "doing",
        "during",
        "each",
        "either",
        "every",
        "few",
        "for",
        "from",
        "further",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "him",
        "his",
        "how",
        "however",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "itself",
        "just",
        "may",
        "me",
        "might",
        "more",
        "most",
        "must",
        "my",
        "never",
        "no",
        "nor",
        "not",
        "now",
        "of",
        "off",
        "on",
        "once",
        "only",
        "or",
        "other",
        "otherwise",
        "our",
        "ours",
        "out",
        "over",
        "own",
        "per",
        "please",
        "same",
        "shall",
        "she",
        "should",
        "since",
        "so",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "theirs",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "though",
        "through",
        "to",
        "too",
        "under",
        "unless",
        "until",
        "up",
        "upon",
        "very",
        "was",
        "we",
        "were",
        "what",
        "when",
        "whenever",
        "where",
        "whether",
        "which",
        "while",
        "who",
        "whom",
        "whose",
        "why",
        "will",
        "with",
        "within",
        "without",
        "would",
        "yet",
        "you",
        "your",
        "yours",
    ]
)
# Words that may join two capitalized words inside one name ("Bank of England", "Retention and Deletion Policy").
_CONNECTORS = frozenset({"of", "for", "and", "the", "&"})
# Words skipped when matching an acronym against the initials of a definition ("Bank of England (BoE)").
_MINOR_WORDS = frozenset({"of", "for", "and", "the", "&", "to", "in", "on", "a", "an"})
# All-caps tokens that are not names.
_ACRONYM_STOP = frozenset(
    {"ID", "IDS", "OK", "TODO", "NOTE", "NB", "AM", "PM", "FYI", "TBD", "NA", "ETA", "PS"}
)

_TITLE_WORD = r"[A-Z](?=[\w'\u2019-]*[a-z])[\w'\u2019-]*"
# Words are separated by spaces or by one line break of a wrapped paragraph (never by a blank line).
_GAP = r"(?:[ \t]*\n[ \t]*|[ \t]+)"
_PHRASE = re.compile(
    rf"(?<![\w'\u2019.-])(?:{_TITLE_WORD})(?:{_GAP}(?:(?:of|for|and|the|&){_GAP}){{0,2}}(?:{_TITLE_WORD}))+"
)
_DEFINITION = re.compile(r"\(\s*([A-Z]{2,6}[0-9]{0,2})s?\s*\)")
_DEFINITION_WORD = re.compile(r"[A-Za-z0-9][\w'\u2019-]*|&")
_BACKTICK = re.compile(r"`([^`\n]{2,80})`")
_DOTTED = re.compile(r"(?<![\w.])[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+(?![\w])")
_SNAKE = re.compile(r"(?<![\w.])_*[A-Za-z][A-Za-z0-9]*(?:_+[A-Za-z0-9]+)+(?![\w])")
_CAMEL = re.compile(r"(?<![\w.])(?=[A-Za-z0-9]*[a-z][A-Z])[A-Za-z][A-Za-z0-9]*(?![\w])")
_ACRONYM = re.compile(r"(?<![\w-])([A-Z]{2,6}[0-9]{0,3}(?:-[A-Z0-9]{1,6})*)s?(?![\w-])")
_ROMAN = re.compile(r"^[IVX]+$")
_SENTENCE_END = re.compile(r"[.!?:;]$")
_LINE_MARKER = re.compile(r"^(?:[-*+>#|]+|\d+[.)])$")
_POSSESSIVE = re.compile(r"['\u2019]s$")
_EDGE_PUNCTUATION = "\"'`()[]{}<>,;:!?*|\u201c\u201d\u2018\u2019"


def normalize(name: str) -> str:
    """The entity key: case-folded, whitespace collapsed, a trailing possessive removed."""
    return _POSSESSIVE.sub("", " ".join(name.casefold().split()))[:_MAX_NAME_CHARACTERS]


@dataclass(frozen=True, slots=True)
class Entity:
    key: str
    name: str
    aliases: tuple[str, ...]
    mentions: int


@dataclass(frozen=True, slots=True)
class Definition:
    key: str
    name: str
    acronym: str  # the alias key (case-folded acronym)


@dataclass(slots=True)
class _Tally:
    first: int
    mentions: int = 0
    forms: dict[str, int] = field(default_factory=dict)
    aliases: set[str] = field(default_factory=set)

    def add(self, form: str, position: int) -> None:
        self.mentions += 1
        self.first = min(self.first, position)
        self.forms[form] = self.forms.get(form, 0) + 1

    def display(self) -> str:
        # Most frequent surface form; ties go to the alphabetically first form (deterministic).
        return sorted(self.forms.items(), key=lambda item: (-item[1], item[0]))[0][0]


class _Spans:
    """Character ranges already claimed by a rule."""

    def __init__(self) -> None:
        self._ranges: list[tuple[int, int]] = []

    def free(self, start: int, end: int) -> bool:
        return all(end <= s or start >= e for s, e in self._ranges)

    def claim(self, start: int, end: int) -> None:
        self._ranges.append((start, end))


def _initials(words: Sequence[str]) -> set[str]:
    """Possible initial strings of `words`: minor words may count or not, hyphenated words may count per part."""
    options: list[set[str]] = []
    for word in words:
        lowered = word.casefold()
        parts = [part for part in re.split(r"[-'\u2019]", lowered) if part]
        choices = {lowered[0]}
        if len(parts) > 1:
            choices.add("".join(part[0] for part in parts))
        if lowered in _MINOR_WORDS:
            choices.add("")
        options.append(choices)
    return {"".join(combination) for combination in itertools.product(*options)}


def _clean_name(text: str) -> str:
    return _POSSESSIVE.sub("", " ".join(text.split()))


def find_definitions(text: str) -> list[tuple[Definition, int, int]]:
    """Parenthesized acronym definitions with the character span they cover (from the first word to ')')."""
    found: list[tuple[Definition, int, int]] = []
    for match in _DEFINITION.finditer(text):
        acronym = match.group(1)
        letters = re.sub(r"[0-9]", "", acronym).casefold()
        line_start = text.rfind("\n", 0, match.start()) + 1
        words = list(_DEFINITION_WORD.finditer(text, line_start, match.start()))
        words = words[-(len(letters) + 4) :]
        for count in range(1, len(words) + 1):
            chosen = words[-count:]
            if chosen[0].group(0).casefold() in _MINOR_WORDS:
                continue
            if letters in _initials([word.group(0) for word in chosen]):
                start, end = chosen[0].start(), chosen[-1].end()
                if text[end : match.start()].strip():
                    break  # something other than whitespace separates the name and the parenthesis
                name = _clean_name(text[start:end])
                key = normalize(name)
                if key and key != letters:
                    found.append((Definition(key, name, normalize(acronym)), start, match.end()))
                break
    return found


def document_definitions(texts: Iterable[str]) -> dict[str, Definition]:
    """Acronym → definition over all chunks of a document (the first definition of an acronym wins)."""
    definitions: dict[str, Definition] = {}
    for text in texts:
        for definition, _, _ in find_definitions(text):
            definitions.setdefault(definition.acronym, definition)
    return definitions


def _sentence_initial(text: str, position: int) -> bool:
    line_start = text.rfind("\n", 0, position) + 1
    before = text[line_start:position].strip()
    return not before or bool(_LINE_MARKER.match(before) or _SENTENCE_END.search(before))


def _phrase_words(text: str, match: re.Match[str]) -> tuple[int, str] | None:
    """The phrase without a sentence-opening stop word, or None when fewer than two capitalized words remain."""
    words = list(re.finditer(r"\S+", match.group(0)))
    first = 0
    if _sentence_initial(text, match.start()):
        while first < len(words) and words[first].group(0).casefold() in STOP_WORDS:
            first += 1
    while first < len(words) and words[first].group(0).casefold() in _CONNECTORS:
        first += 1
    remaining = words[first:]
    capitalized = [word for word in remaining if word.group(0).casefold() not in _CONNECTORS]
    if len(capitalized) < 2 or len(remaining) > _MAX_PHRASE_WORDS:
        return None
    start = match.start() + remaining[0].start()
    return start, _clean_name(text[start : match.start() + remaining[-1].end()])


def _plausible_dotted(name: str) -> bool:
    return any(len(segment) > 1 for segment in name.split("."))


def extract_entities(
    text: str,
    definitions: dict[str, Definition] | None = None,
    *,
    max_entities: int = MAX_ENTITIES_PER_CHUNK,
) -> list[Entity]:
    """Entities of one chunk, most mentioned first (ties by first position). `definitions` are the document's
    acronym definitions (`document_definitions`); the chunk's own definitions are always used."""
    known = dict(definitions or {})
    for definition, _, _ in find_definitions(text):
        known.setdefault(definition.acronym, definition)
    tallies: dict[str, _Tally] = {}
    spans = _Spans()

    def record(key: str, form: str, position: int, alias: str | None = None) -> None:
        if not key or len(key) < 2:
            return
        tally = tallies.setdefault(key, _Tally(first=position))
        tally.add(form[:_MAX_NAME_CHARACTERS], position)
        if alias:
            tally.aliases.add(alias)

    # 1. Definitions.
    for definition, start, end in find_definitions(text):
        if spans.free(start, end):
            spans.claim(start, end)
            record(definition.key, definition.name, start)
    # 2. Backticked terms.
    for match in _BACKTICK.finditer(text):
        term = match.group(1).strip()
        if term and spans.free(match.start(), match.end()):
            spans.claim(match.start(), match.end())
            record(normalize(term), term, match.start())
    # 3. Capitalized multi-word phrases.
    for match in _PHRASE.finditer(text):
        phrase = _phrase_words(text, match)
        if phrase is None:
            continue
        start, name = phrase
        end = match.end()
        if spans.free(start, end):
            spans.claim(start, end)
            record(normalize(name), name, start)
    # 4. Defined names written in any case.
    for definition in known.values():
        pattern = re.compile(
            r"(?<![\w-])"
            + r"\s+".join(re.escape(part) for part in definition.name.split())
            + r"(?![\w-])",
            re.IGNORECASE,
        )
        for match in pattern.finditer(text):
            if spans.free(match.start(), match.end()):
                spans.claim(match.start(), match.end())
                record(definition.key, match.group(0), match.start())
    # 5. Code identifiers.
    for pattern in (_DOTTED, _SNAKE, _CAMEL):
        for match in pattern.finditer(text):
            name = match.group(0)
            if pattern is _DOTTED and not _plausible_dotted(name):
                continue
            if spans.free(match.start(), match.end()):
                spans.claim(match.start(), match.end())
                record(normalize(name), name, match.start())
    # 6. Acronyms (mapped to their definition when the document defines them).
    for match in _ACRONYM.finditer(text):
        acronym = match.group(1)
        head = acronym.split("-")[0]
        if head in _ACRONYM_STOP or _ROMAN.match(head):
            continue
        if not spans.free(match.start(), match.end()):
            continue
        spans.claim(match.start(), match.end())
        defined = known.get(normalize(acronym))
        if defined is not None:
            record(defined.key, defined.name, match.start())
        else:
            record(normalize(acronym), acronym, match.start())
    # Every mention of a defined name carries the acronym as its alias.
    for definition in known.values():
        if definition.key in tallies:
            tallies[definition.key].aliases.add(definition.acronym)

    ranked = sorted(tallies.items(), key=lambda item: (-item[1].mentions, item[1].first, item[0]))
    return [
        Entity(key, tally.display(), tuple(sorted(tally.aliases)), tally.mentions)
        for key, tally in ranked[:max_entities]
    ]


def extract_document_entities(texts: Sequence[str]) -> list[list[Entity]]:
    """Entities per chunk of one document, with acronym definitions shared across the document's chunks."""
    definitions = document_definitions(texts)
    return [extract_entities(text, definitions) for text in texts]


def _query_tokens(text: str) -> list[str]:
    tokens: list[str] = []
    for raw in text.split():
        token = raw.strip(_EDGE_PUNCTUATION).rstrip(".").strip(_EDGE_PUNCTUATION)
        token = _POSSESSIVE.sub("", token.casefold())
        if token:
            tokens.append(token)
    return tokens


def query_entities(text: str) -> list[str]:
    """Candidate entity keys for a question: the extractor's entities and their aliases, plus case-insensitive word
    n-grams (1 to 6 words, not starting or ending with a stop word), because questions are often typed in lowercase.
    Only candidates that exist in the graph count as matches."""
    candidates: dict[str, None] = {}
    for entity in extract_entities(text, max_entities=MAX_QUERY_CANDIDATES):
        candidates[entity.key] = None
        for alias in entity.aliases:
            candidates[alias] = None
    tokens = _query_tokens(text)
    for size in range(min(_MAX_NGRAM, len(tokens)), 0, -1):
        for start in range(len(tokens) - size + 1):
            gram = tokens[start : start + size]
            if gram[0] in STOP_WORDS or gram[-1] in STOP_WORDS:
                continue
            if size == 1 and len(gram[0]) < 2:
                continue
            candidates[" ".join(gram)[:_MAX_NAME_CHARACTERS]] = None
    return list(candidates)[:MAX_QUERY_CANDIDATES]
