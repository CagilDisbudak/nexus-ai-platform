"""Validation and text extraction for uploaded documents (RAG-001, RAG-002).

The media type is decided from the content, not trusted from the client: PDF signature, DOCX package layout,
and text that decodes without NUL bytes. Unsafe or unsupported inputs (macro-enabled or oversized DOCX
packages, encrypted PDFs, PDFs without a text layer) are rejected with a stable error code. Extraction
returns pages of plain text plus the headings found in them, so every chunk can be attributed to a page and
a section.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import PurePosixPath

from charset_normalizer import from_bytes

from nexus_knowledge.code_chunking import GRAMMAR_BY_MEDIA_TYPE, code_headings

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MARKDOWN = "text/markdown"
TEXT = "text/plain"
HTML = "text/html"
CSV = "text/csv"
# Source code (RAG-001 "local source code"): indentation is kept, and sections name the enclosing definitions.
PYTHON = "text/x-python"
JAVASCRIPT = "text/javascript"
TYPESCRIPT = "text/x-typescript"
TSX = "text/x-tsx"
JAVA = "text/x-java"
SOURCE_TYPES = {PYTHON, JAVASCRIPT, TYPESCRIPT, TSX, JAVA}

EXTENSIONS = {
    ".pdf": PDF,
    ".docx": DOCX,
    ".md": MARKDOWN,
    ".markdown": MARKDOWN,
    ".txt": TEXT,
    ".text": TEXT,
    ".html": HTML,
    ".htm": HTML,
    ".csv": CSV,
    ".py": PYTHON,
    ".js": JAVASCRIPT,
    ".mjs": JAVASCRIPT,
    ".cjs": JAVASCRIPT,
    ".jsx": JAVASCRIPT,
    ".ts": TYPESCRIPT,
    ".mts": TYPESCRIPT,
    ".cts": TYPESCRIPT,
    ".tsx": TSX,
    ".java": JAVA,
}
TEXT_TYPES = {MARKDOWN, TEXT, HTML, CSV, *SOURCE_TYPES}
_DOCX_MAX_UNCOMPRESSED = 200 * 1_048_576
_DOCX_MAX_RATIO = 200
_ATX_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t#]*$", re.MULTILINE)


class ExtractionError(Exception):
    """A document cannot be ingested; retrying does not help (the code is shown to users)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(slots=True)
class Page:
    """Text of one page (PDF) or of the whole document, with `(offset, heading path)` markers."""

    text: str
    number: int | None = None
    headings: list[tuple[int, str]] = field(default_factory=list)

    def section_at(self, offset: int) -> str:
        current = ""
        for start, path in self.headings:
            if start > offset:
                break
            current = path
        return current


@dataclass(slots=True)
class ExtractedDocument:
    pages: list[Page]
    page_count: int | None
    title: str | None = None

    @property
    def character_count(self) -> int:
        return sum(len(page.text) for page in self.pages)


def safe_filename(filename: str) -> str:
    """The base name without directories or control characters (stored for display only)."""
    name = PurePosixPath(filename.replace("\\", "/")).name
    name = "".join(ch for ch in name if ch.isprintable() and ch not in "\r\n\t")
    return name.strip()[:255] or "document"


def detect_media_type(filename: str, data: bytes) -> str:
    """Return the media type of an upload or raise `ExtractionError` when it is unsupported or unsafe."""
    extension = PurePosixPath(filename.lower()).suffix
    declared = EXTENSIONS.get(extension)
    if declared is None:
        supported = ", ".join(sorted(EXTENSIONS))
        raise ExtractionError("unsupported_type", f"Unsupported file type. Supported: {supported}.")
    if not data:
        raise ExtractionError("empty_file", "The file is empty.")
    if declared == PDF:
        if not data.startswith(b"%PDF-"):
            raise ExtractionError("content_mismatch", "The file does not contain a PDF document.")
        return PDF
    if declared == DOCX:
        _check_docx_package(data)
        return DOCX
    if data.startswith((b"%PDF-", b"PK\x03\x04")) or b"\x00" in data[:8192]:
        raise ExtractionError("content_mismatch", "The file is binary, not text.")
    return declared


def _check_docx_package(data: bytes) -> None:
    if not data.startswith(b"PK\x03\x04"):
        raise ExtractionError("content_mismatch", "The file is not a DOCX document.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            entries = package.infolist()
    except zipfile.BadZipFile as exc:
        raise ExtractionError("corrupt_file", "The DOCX package is damaged.") from exc
    names = {entry.filename for entry in entries}
    if "word/document.xml" not in names:
        raise ExtractionError("content_mismatch", "The file is not a DOCX document.")
    if any(name.lower().endswith("vbaproject.bin") for name in names):
        raise ExtractionError("unsafe_content", "Macro-enabled documents are not accepted.")
    total = sum(entry.file_size for entry in entries)
    compressed = max(1, sum(entry.compress_size for entry in entries))
    if total > _DOCX_MAX_UNCOMPRESSED or total / compressed > _DOCX_MAX_RATIO:
        raise ExtractionError("unsafe_content", "The DOCX package expands to an unsafe size.")


def decode_text(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        best = from_bytes(data).best()
        if best is None:
            raise ExtractionError(
                "undecodable_text", "The text encoding is not recognized."
            ) from None
        return str(best)


def normalize(text: str) -> str:
    """Normalize newlines and whitespace runs while keeping paragraph breaks."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _source_page(text: str, media_type: str) -> Page:
    """Source code keeps its indentation; only line endings, NUL bytes, and trailing blank space change."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = "\n".join(line.rstrip() for line in text.split("\n")).strip("\n")
    return Page(text=text, headings=code_headings(GRAMMAR_BY_MEDIA_TYPE[media_type], text))


def _markdown_page(text: str) -> Page:
    text = normalize(text)
    headings: list[tuple[int, str]] = []
    stack: list[tuple[int, str]] = []
    for match in _ATX_HEADING.finditer(text):
        level, title = len(match.group(1)), match.group(2).strip()
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        headings.append((match.start(), " > ".join(item[1] for item in stack)))
    return Page(text=text, headings=headings)


class _HtmlText(HTMLParser):
    _SKIP = {"script", "style", "noscript", "template", "svg", "head"}
    _BLOCK = {
        "p", "div", "br", "li", "ul", "ol", "table", "tr", "section", "article", "header", "footer",
        "blockquote", "pre", "h1", "h2", "h3", "h4", "h5", "h6", "title",
    }  # fmt: skip

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip_depth = 0
        self._heading: tuple[int, list[str]] | None = None
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP and tag != "head":
            self._skip_depth += 1
        if tag == "title":
            self._in_title = True
        if tag in self._BLOCK:
            self.parts.append("\n\n" if tag != "br" else "\n")
        if re.fullmatch(r"h[1-6]", tag):
            self._heading = (int(tag[1]), [])

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP and tag != "head" and self._skip_depth:
            self._skip_depth -= 1
        if tag == "title":
            self._in_title = False
        if self._heading is not None and re.fullmatch(r"h[1-6]", tag):
            level, words = self._heading
            text = " ".join(" ".join(words).split())
            if text:
                # Emitted as a Markdown heading so offsets and section paths share one code path.
                self.parts.append(f"\n\n{'#' * level} {text}\n\n")
            self._heading = None
        if tag in self._BLOCK:
            self.parts.append("\n\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
            return
        if self._skip_depth:
            return
        if self._heading is not None:
            self._heading[1].append(data)
            return
        self.parts.append(data)


def _html_page(text: str) -> tuple[Page, str | None]:
    parser = _HtmlText()
    parser.feed(text)
    parser.close()
    title = " ".join(parser.title.split()) or None
    return _markdown_page("".join(parser.parts)), title


def _docx_page(data: bytes) -> tuple[Page, str | None]:
    import docx  # imported lazily: python-docx pulls in lxml

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise ExtractionError("corrupt_file", "The DOCX document cannot be read.") from exc
    lines: list[str] = []
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style = (paragraph.style.name if paragraph.style is not None else "") or ""
        match = re.fullmatch(r"Heading ([1-6])", style)
        if match:
            lines.append(f"{'#' * int(match.group(1))} {text}")
        elif style == "Title":
            lines.append(f"# {text}")
        else:
            lines.append(text)
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                lines.append(" | ".join(cells))
    title = (document.core_properties.title or "").strip() or None
    return _markdown_page("\n\n".join(lines)), title


def _csv_page(text: str) -> Page:
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    if not rows:
        return Page(text="")
    header = [cell.strip() for cell in rows[0]]
    lines = []
    for row in rows[1:]:
        if not any(cell.strip() for cell in row):
            continue
        pairs = [
            f"{header[i] if i < len(header) and header[i] else f'column {i + 1}'}: {cell.strip()}"
            for i, cell in enumerate(row)
            if cell.strip()
        ]
        lines.append("; ".join(pairs))
    return Page(text="\n".join(lines) if lines else " | ".join(header))


def _pdf_pages(data: bytes, max_pages: int) -> tuple[list[Page], int, str | None]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ExtractionError("encrypted_pdf", "Password-protected PDFs are not supported.")
        count = len(reader.pages)
        if count > max_pages:
            raise ExtractionError("too_many_pages", f"PDFs are limited to {max_pages} pages.")
        pages = [
            Page(text=normalize(page.extract_text() or ""), number=index + 1)
            for index, page in enumerate(reader.pages)
        ]
        metadata_title = reader.metadata.title if reader.metadata else None
    except ExtractionError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError) as exc:
        raise ExtractionError("corrupt_file", "The PDF document cannot be read.") from exc
    title = (str(metadata_title).strip() or None) if metadata_title else None
    return [page for page in pages if page.text], count, title


def extract(
    media_type: str, data: bytes, *, max_pages: int, max_characters: int
) -> ExtractedDocument:
    """Extract text pages from a validated upload."""
    title: str | None = None
    if media_type == PDF:
        pages, page_count, title = _pdf_pages(data, max_pages)
        document = ExtractedDocument(pages=pages, page_count=page_count, title=title)
    else:
        if media_type == DOCX:
            page, title = _docx_page(data)
        elif media_type == HTML:
            page, title = _html_page(decode_text(data))
        elif media_type == CSV:
            page = _csv_page(normalize(decode_text(data)))
        elif media_type == MARKDOWN:
            page = _markdown_page(decode_text(data))
        elif media_type == TEXT:
            page = Page(text=normalize(decode_text(data)))
        elif media_type in SOURCE_TYPES:
            page = _source_page(decode_text(data), media_type)
        else:
            raise ExtractionError("unsupported_type", f"Unsupported media type {media_type}.")
        document = ExtractedDocument(
            pages=[page] if page.text else [], page_count=None, title=title
        )
    if document.character_count == 0:
        raise ExtractionError(
            "no_text",
            "No text could be extracted (scanned documents without a text layer are not supported).",
        )
    if document.character_count > max_characters:
        raise ExtractionError(
            "too_much_text", f"Documents are limited to {max_characters:,} characters of text."
        )
    return document
