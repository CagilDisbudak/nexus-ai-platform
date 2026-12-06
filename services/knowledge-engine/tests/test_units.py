"""Unit tests: type detection, extraction, chunking strategies, embeddings, storage keys, job settings."""

from __future__ import annotations

import io
import itertools
import uuid
import zipfile
from pathlib import Path

import pytest

from nexus_knowledge.chunking import ChunkingConfig, RegexTokenizer, chunk_document
from nexus_knowledge.config import Settings
from nexus_knowledge.embeddings import DeterministicEmbedder, collection_name
from nexus_knowledge.extraction import (
    CSV,
    DOCX,
    HTML,
    MARKDOWN,
    PDF,
    TEXT,
    ExtractedDocument,
    ExtractionError,
    Page,
    detect_media_type,
    extract,
    safe_filename,
)
from nexus_knowledge.jobs import DEAD_LETTER_QUEUE, INGEST_QUEUE, create_celery, retry_delay
from nexus_knowledge.storage import FileObjectStore, version_key

LIMITS = {"max_pages": 50, "max_characters": 1_000_000}


def make_pdf(pages: list[str]) -> bytes:
    """A minimal valid PDF with one text line per page (offsets computed, as real writers do)."""
    objects: list[bytes] = []
    page_ids = [3 + 2 * i for i in range(len(pages))]
    font_id = 3 + 2 * len(pages)
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{pid} 0 R" for pid in page_ids).encode()
    objects.append(
        b"<< /Type /Pages /Kids [" + kids + b"] /Count " + str(len(pages)).encode() + b" >>"
    )
    for index, text in enumerate(pages):
        content_id = page_ids[index] + 1
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content_id} 0 R "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>".encode()
        )
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
        objects.append(
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"
        )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    output = io.BytesIO()
    output.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(output.tell())
        output.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = output.tell()
    output.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        output.write(f"{offset:010d} 00000 n \n".encode())
    output.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return output.getvalue()


def make_docx(tmp_path: Path, *, macro: bool = False) -> bytes:
    import docx

    document = docx.Document()
    document.add_heading("Travel policy", level=1)
    document.add_paragraph("Economy class is booked for flights under six hours.")
    document.add_heading("Hotels", level=2)
    document.add_paragraph("Hotel stays are reimbursed up to 180 EUR per night.")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "City", "Limit"
    table.cell(1, 0).text, table.cell(1, 1).text = "Paris", "220 EUR"
    path = tmp_path / "policy.docx"
    document.save(str(path))
    data = path.read_bytes()
    if macro:
        buffer = io.BytesIO(data)
        with zipfile.ZipFile(buffer, "a") as package:
            package.writestr("word/vbaProject.bin", b"\x00" * 16)
        data = buffer.getvalue()
    return data


class TestDetection:
    def test_supported_types_by_content(self, tmp_path: Path) -> None:
        assert detect_media_type("a.pdf", make_pdf(["x"])) == PDF
        assert detect_media_type("a.docx", make_docx(tmp_path)) == DOCX
        assert detect_media_type("a.md", b"# Title") == MARKDOWN
        assert detect_media_type("a.TXT", b"plain") == TEXT
        assert detect_media_type("a.htm", b"<p>x</p>") == HTML
        assert detect_media_type("a.csv", b"a,b\n1,2") == CSV

    @pytest.mark.parametrize(
        ("filename", "data", "code"),
        [
            ("a.exe", b"MZ", "unsupported_type"),
            ("a.pdf", b"", "empty_file"),
            ("a.pdf", b"<html>", "content_mismatch"),
            ("a.docx", b"plain text", "content_mismatch"),
            ("a.docx", b"PK\x03\x04garbage", "corrupt_file"),
            ("a.txt", b"%PDF-1.7 disguised", "content_mismatch"),
            ("a.md", b"text\x00binary", "content_mismatch"),
        ],
    )
    def test_rejections(self, filename: str, data: bytes, code: str) -> None:
        with pytest.raises(ExtractionError) as error:
            detect_media_type(filename, data)
        assert error.value.code == code

    def test_unsafe_docx_packages(self, tmp_path: Path) -> None:
        with pytest.raises(ExtractionError) as error:
            detect_media_type("m.docx", make_docx(tmp_path, macro=True))
        assert error.value.code == "unsafe_content"
        bomb = io.BytesIO()
        with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as package:
            package.writestr("word/document.xml", b"0" * 50_000_000)
        with pytest.raises(ExtractionError) as error:
            detect_media_type("bomb.docx", bomb.getvalue())
        assert error.value.code == "unsafe_content"

    def test_safe_filename(self) -> None:
        assert safe_filename("../../etc/passwd") == "passwd"
        assert safe_filename("C:\\Users\\me\\report.pdf") == "report.pdf"
        assert safe_filename("line\nbreak.txt") == "linebreak.txt"
        assert safe_filename("") == "document"


class TestExtraction:
    def test_pdf_pages(self) -> None:
        document = extract(PDF, make_pdf(["First page text", "Second page text"]), **LIMITS)
        assert [(p.number, p.text) for p in document.pages] == [
            (1, "First page text"),
            (2, "Second page text"),
        ]
        assert document.page_count == 2
        with pytest.raises(ExtractionError) as error:
            extract(PDF, make_pdf(["a"] * 3), max_pages=2, max_characters=1000)
        assert error.value.code == "too_many_pages"

    def test_markdown_headings_and_paths(self) -> None:
        document = extract(MARKDOWN, b"# A\nintro\n## B\nbody\n### C\ndeep\n## D\nlast", **LIMITS)
        page = document.pages[0]
        assert [path for _, path in page.headings] == ["A", "A > B", "A > B > C", "A > D"]
        assert page.section_at(page.text.index("deep")) == "A > B > C"

    def test_html_strips_scripts_and_keeps_headings(self) -> None:
        html = (
            b"<html><head><title>Guide</title><style>p{}</style></head><body><h1>Setup</h1>"
            b"<p>Install the agent.</p><script>alert(1)</script><h2>Keys</h2><p>Rotate &amp; store.</p></body></html>"
        )
        document = extract(HTML, html, **LIMITS)
        text = document.pages[0].text
        assert "alert" not in text
        assert "p{}" not in text
        assert "Rotate & store." in text
        assert [path for _, path in document.pages[0].headings] == ["Setup", "Setup > Keys"]
        assert document.title == "Guide"

    def test_docx_paragraphs_headings_and_tables(self, tmp_path: Path) -> None:
        document = extract(DOCX, make_docx(tmp_path), **LIMITS)
        page = document.pages[0]
        assert "180 EUR per night" in page.text
        assert "Paris | 220 EUR" in page.text
        assert [path for _, path in page.headings] == ["Travel policy", "Travel policy > Hotels"]

    def test_csv_rows_become_labeled_lines(self) -> None:
        document = extract(CSV, b"city;limit\nParis;220\n\nRome;180\n", **LIMITS)
        assert document.pages[0].text == "city: Paris; limit: 220\ncity: Rome; limit: 180"

    def test_encodings_and_limits(self) -> None:
        latin = "Caf\u00e9 cr\u00e8me br\u00fbl\u00e9e et d\u00e9j\u00e0 vu".encode("latin-1")
        assert "Caf\u00e9" in extract(TEXT, latin, **LIMITS).pages[0].text
        with pytest.raises(ExtractionError) as error:
            extract(TEXT, b"x" * 2000, max_pages=1, max_characters=1000)
        assert error.value.code == "too_much_text"
        with pytest.raises(ExtractionError) as error:
            extract(TEXT, b" \n ", **LIMITS)
        assert error.value.code == "no_text"


LONG = " ".join(f"Sentence number {i} explains a separate rule of the policy." for i in range(120))


def _check_offsets(document: ExtractedDocument, strategy: str, size: int, overlap: int) -> list:
    drafts = chunk_document(document, ChunkingConfig(strategy, size, overlap), RegexTokenizer())
    full = "\n\n".join(page.text for page in document.pages)
    for draft in drafts:
        assert full[draft.start : draft.end] == draft.text  # offsets are exact
    return drafts


class TestChunking:
    def test_fixed_and_recursive_respect_size_and_overlap(self) -> None:
        document = ExtractedDocument(pages=[Page(text=LONG)], page_count=None)
        for strategy in ("fixed", "recursive"):
            drafts = _check_offsets(document, strategy, 400, 80)
            assert len(drafts) > 10
            assert all(len(d.text) <= 400 for d in drafts)
            # Consecutive chunks overlap (the next one starts before the previous one ends).
            assert all(b.start < a.end for a, b in itertools.pairwise(drafts))

    def test_recursive_prefers_paragraph_and_sentence_boundaries(self) -> None:
        first = "First paragraph sentence one is reasonably long. Sentence two continues it."
        second = "Second paragraph is here and it is also fairly long."
        text = f"{first}\n\n{second}"
        document = ExtractedDocument(pages=[Page(text=text)], page_count=None)
        assert [d.text for d in _check_offsets(document, "recursive", 200, 0)] == [text]
        assert [d.text for d in _check_offsets(document, "recursive", 100, 0)] == [first, second]

    def test_token_strategy_counts_tokens(self) -> None:
        document = ExtractedDocument(pages=[Page(text=LONG)], page_count=None)
        drafts = _check_offsets(document, "token", 50, 10)
        assert all(d.token_count <= 50 for d in drafts)
        assert drafts[0].token_count == 50

    def test_markdown_strategy_splits_at_headings_and_keeps_pages(self) -> None:
        markdown = extract(MARKDOWN, b"# Intro\nshort\n## Details\n" + LONG.encode(), **LIMITS)
        drafts = _check_offsets(markdown, "markdown", 600, 0)
        assert drafts[0].section == "Intro"
        assert drafts[0].text.startswith("# Intro")
        assert all(d.section == "Intro > Details" for d in drafts[1:])
        pdf = extract(PDF, make_pdf(["Alpha page", "Beta page"]), **LIMITS)
        assert [(d.page, d.text) for d in _check_offsets(pdf, "recursive", 100, 0)] == [
            (1, "Alpha page"),
            (2, "Beta page"),
        ]

    @pytest.mark.parametrize(
        ("strategy", "size", "overlap"),
        [("fixed", 50, 0), ("token", 4000, 0), ("recursive", 400, 300), ("x", 400, 0)],
    )
    def test_invalid_configurations(self, strategy: str, size: int, overlap: int) -> None:
        with pytest.raises(ValueError, match=r"(Chunk|Unknown)"):
            ChunkingConfig(strategy, size, overlap).validate()


def test_deterministic_embedder_is_normalized_and_overlap_sensitive() -> None:
    embedder = DeterministicEmbedder()
    a, b, c = embedder.embed_documents(
        ["refund policy days", "refund policy days", "cafeteria lunch menu"]
    )
    assert a == b
    assert abs(sum(v * v for v in a) - 1.0) < 1e-9
    similar = sum(x * y for x, y in zip(a, embedder.embed_query("refund policy"), strict=True))
    unrelated = sum(x * y for x, y in zip(a, c, strict=True))
    assert similar > 0.5 > unrelated
    assert embedder.simulated is True
    assert collection_name("fastembed", "sentence-transformers/all-MiniLM-L6-v2", 384) == (
        "nexus_chunks_fastembed_sentence_transformers_all_minilm_l6_v2_384"
    )


def test_storage_keys_and_traversal(tmp_path: Path) -> None:
    ids = [uuid.uuid4() for _ in range(4)]
    key = version_key(*ids, 3, "ab" * 32)
    assert key == f"org/{ids[0]}/ws/{ids[1]}/kb/{ids[2]}/doc/{ids[3]}/v3/{'ab' * 32}"
    store = FileObjectStore(str(tmp_path))
    store.put(key, b"data", "text/plain")
    assert store.get(key) == b"data"
    with pytest.raises(ValueError, match="Invalid object key"):
        store.put("../outside", b"x", "text/plain")
    with pytest.raises(ValueError, match="Invalid object key"):
        store.get("org/../../etc/passwd")
    assert store.delete_prefix(f"org/{ids[0]}/") == 1


def test_queue_settings_for_at_least_once_delivery() -> None:
    app = create_celery(Settings(environment="test"))
    queues = {queue.name: queue for queue in app.conf.task_queues}
    assert queues[INGEST_QUEUE].queue_arguments == {
        "x-dead-letter-exchange": "knowledge.dlx",
        "x-dead-letter-routing-key": DEAD_LETTER_QUEUE,
    }
    assert app.conf.task_acks_late is True
    assert app.conf.task_reject_on_worker_lost is True
    assert app.conf.worker_prefetch_multiplier == 1
    delays = [retry_delay(n) for n in range(10)]
    assert all(0 < d <= 300 for d in delays)
    assert retry_delay(0) <= 10
