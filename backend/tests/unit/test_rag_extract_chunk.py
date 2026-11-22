"""RAG extraction and chunking (app/ai/rag), plus the encoder's passages()/count_tokens().

Fixture PDFs are generated in memory by ``_pdf()`` below (plain Helvetica text, no extra
dependency, nothing committed). Encoder tests are skipped when the pinned E5 snapshot isn't
downloaded (SEARCH_MODEL_PATH).
"""

from __future__ import annotations

import hashlib
import math

import numpy as np
import pytest

from app.ai.rag.chunk import HARD_LIMIT, PASSAGE_PREFIX, chunk
from app.ai.rag.extract import (
    ExtractedDoc,
    NoTextLayer,
    Page,
    extract_pdf,
    extract_text,
    is_heading,
)
from app.core.config import settings

# ---- fixtures ------------------------------------------------------------------------


def _pdf(pages: list[list[str]]) -> bytes:
    """A minimal valid PDF: one Helvetica text line per list item, one page per list."""

    def escape(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    objects: list[bytes] = [b"", b""]  # 1 catalog, 2 page tree (filled in below)
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")  # 3
    kids = []
    for lines in pages:
        body = "BT /F1 10 Tf 14 TL 50 800 Td " + " ".join(
            f"({escape(line)}) Tj T*" for line in lines) + " ET"
        stream = body.encode("latin-1")
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        content = len(objects)
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % content)
        kids.append(len(objects))
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = (b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids)
                  + b"] /Count %d >>" % len(kids))
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, xref)
    return bytes(out)


HEADER = "Aurum Foods - Product sheet"
DISCLAIMER = "Synthetic BrandBridge test data, not official information from the brand"
SHEET = [
    [HEADER, DISCLAIMER, "Page 1",
     "Overview",
     "Aurum Millet Bar is a light-",
     "weight snack made for long days, and it   keeps well in Indian heat and humidity.",
     "KEY FEATURES",
     "- Made with foxtail millet and jaggery",
     "- No added refined sugar in any pack",
     "Product ID",
     "dc2d8411-0828-5f8f-a3eb-a0b5aa9da3d9"],
    [HEADER, DISCLAIMER, "Page 2",
     "Storage:",
     "Keep the bars in a cool, dry place away from direct sunlight at all times.",
     "2. Usage",
     "Eat one bar before a workout or as an evening snack with tea or coffee.",
     "Who it is for",
     "People who want a filling snack that travels well on long commutes and trips."],
    [HEADER, DISCLAIMER, "Page 3",
     "Generated for BrandBridge test data; check the real label before publishing."],
]


def fake_tokens(text: str) -> int:
    """Roughly the E5 rate: 1.3 tokens per word."""
    return math.ceil(len(text.split()) * 1.3)


def _doc(*sections: tuple[str | None, list[str], int]) -> ExtractedDoc:
    """A doc from (heading, sentences, page) tuples; consecutive tuples may share a page."""
    pages: dict[int, Page] = {}
    for heading, sentences, number in sections:
        page = pages.setdefault(number, Page(number, "", []))
        lines = ([heading] if heading else []) + sentences
        page.text = "\n".join([*([page.text] if page.text else []), *lines])
        if heading:
            page.headings.append(heading)
    return ExtractedDoc("Millet Bar", [pages[n] for n in sorted(pages)], "pdf")


def _sentences(n: int, words: int = 12, start: int = 0) -> list[str]:
    return [" ".join(f"w{start + i}x{j}" for j in range(words - 1)) + f" end{start + i}."
            for i in range(n)]


# ---- extract -------------------------------------------------------------------------


def test_extract_fixes_whitespace_and_hyphenated_line_breaks():
    doc = extract_pdf(_pdf(SHEET), "Millet Bar")
    page1 = doc.pages[0].text
    assert "lightweight snack made for long days" in page1
    assert "  " not in page1 and "light-\n" not in page1
    assert doc.source == "pdf" and [p.number for p in doc.pages] == [1, 2, 3]


def test_extract_removes_repeated_header_footer_and_page_numbers():
    doc = extract_pdf(_pdf(SHEET), "Millet Bar")
    for page in doc.pages:
        assert HEADER not in page.text and DISCLAIMER not in page.text
        assert f"Page {page.number}" not in page.text
    assert "Generated for BrandBridge test data" in doc.pages[2].text  # unique line kept
    assert "- Made with foxtail millet" in doc.pages[0].text  # bullets survive


def test_extract_detects_headings():
    doc = extract_pdf(_pdf(SHEET), "Millet Bar")
    assert doc.pages[0].headings == ["Overview", "KEY FEATURES"]
    assert doc.pages[1].headings == ["Storage:", "2. Usage"]
    # "Product ID" is followed by a value, not body text; sentence case is opt-in.
    assert "Product ID" not in doc.pages[0].headings
    assert "Who it is for" not in doc.pages[1].headings
    sentence = extract_pdf(_pdf(SHEET), "Millet Bar", sentence_case_headings=True)
    assert "Who it is for" in sentence.pages[1].headings


def test_heading_rules():
    body = "This line is a full sentence of body text."
    assert is_heading("Key Features", body)
    assert is_heading("DISCLOSURE AND TAGS", "- Label every paid post")
    assert is_heading("2. Usage", body)
    assert is_heading("Storage:", body)
    assert not is_heading("Key features", body)  # sentence case, default off
    assert is_heading("Key features", body, sentence_case=True)
    assert not is_heading("Overview.", body)  # ends with '.'
    assert not is_heading("Overview", "100 ml")  # not followed by body text
    assert not is_heading("This Heading Has Far Too Many Words To Be A Heading", body)
    assert not is_heading("1 Cleanse and pat dry", body)  # a numbered step, not a section


def test_empty_pdf_has_no_text_layer():
    with pytest.raises(NoTextLayer):
        extract_pdf(_pdf([[], []]), "Scan")
    with pytest.raises(NoTextLayer):
        extract_pdf(_pdf([["ab"]]), "Nearly empty")


def test_extract_text_headings_from_markdown_and_numbered_lines():
    text = ("# Creator guidelines\n\nWe love honest reviews of the bars.\n\n"
            "## Disclosure\nAlways add #ad to paid posts.\n\n"
            "3. Hashtags\nUse #AurumMillet in every post.\n")
    doc = extract_text(text, "Aurum guidelines")
    assert doc.source == "text" and len(doc.pages) == 1 and doc.pages[0].number == 1
    assert doc.pages[0].headings == ["Creator guidelines", "Disclosure", "3. Hashtags"]
    assert "# " not in doc.pages[0].text


# ---- chunk ---------------------------------------------------------------------------


def test_chunks_fit_the_limit_and_overlap():
    doc = _doc(("Overview", _sentences(20), 1))
    chunks = chunk(doc, fake_tokens, max_tokens=60, overlap=20)
    assert len(chunks) > 3
    assert all(c.token_count <= 60 for c in chunks)
    assert all(c.token_count == fake_tokens(PASSAGE_PREFIX + c.text) for c in chunks)
    for first, second in zip(chunks, chunks[1:], strict=False):
        last_sentence = first.text.rsplit(". ", 1)[-1].split("\n")[-1]
        assert last_sentence.rstrip(".") in second.text  # trailing sentence repeated


def test_page_range_spans_a_page_break():
    doc = _doc(("Overview", _sentences(3), 1), (None, _sentences(3, start=10), 2))
    chunks = chunk(doc, fake_tokens, max_tokens=300)
    assert len(chunks) == 1
    assert (chunks[0].page_from, chunks[0].page_to) == (1, 2)
    assert chunks[0].section_title == "Overview"


def test_prefix_format_with_and_without_a_section():
    doc = _doc((None, _sentences(4), 1), ("Storage", _sentences(4, start=10), 1))
    chunks = chunk(doc, fake_tokens)
    assert chunks[0].text.startswith("Millet Bar: ") and chunks[0].section_title is None
    assert chunks[1].text.startswith("Millet Bar — Storage: ")


def test_short_section_merges_into_the_next_and_keeps_its_title():
    doc = _doc(("Care", ["Keep it dry."], 1), ("Usage", _sentences(5), 1))
    chunks = chunk(doc, fake_tokens)
    assert len(chunks) == 1
    assert chunks[0].section_title == "Care"
    assert chunks[0].text.startswith("Millet Bar — Care: Keep it dry.\nUsage\n")


def test_sha_is_the_text_hash_and_stable():
    doc = _doc(("Overview", _sentences(12), 1))
    first = chunk(doc, fake_tokens, max_tokens=80)
    second = chunk(doc, fake_tokens, max_tokens=80)
    assert [c.text_sha256 for c in first] == [c.text_sha256 for c in second]
    assert all(c.text_sha256 == hashlib.sha256(c.text.encode()).hexdigest() for c in first)
    assert [c.index for c in first] == list(range(len(first)))


def test_a_single_over_long_sentence_is_hard_split_at_word_boundaries():
    words = [f"word{i}" for i in range(200)]
    doc = _doc(("Overview", [" ".join(words) + "."], 1))
    chunks = chunk(doc, fake_tokens, max_tokens=60, overlap=10)
    assert len(chunks) > 3
    assert all(c.token_count <= 60 for c in chunks)
    seen = [w for c in chunks for w in c.text.split(": ", 1)[1].split()]
    assert all(w.rstrip(".") in words for w in seen)  # no word was cut
    assert {w.rstrip(".") for w in seen} == set(words)  # and none was lost


def test_limit_is_capped_at_one_encoder_window():
    doc = _doc(("Overview", _sentences(60), 1))
    assert all(c.token_count <= HARD_LIMIT for c in chunk(doc, fake_tokens, max_tokens=1000))


# ---- encoder (needs the pinned E5 snapshot) ------------------------------------------

encoder_available = (settings.search_model_path / "config.json").is_file()
needs_encoder = pytest.mark.skipif(not encoder_available,
                                   reason="pinned E5 snapshot not downloaded (SEARCH_MODEL_PATH)")


@pytest.fixture(scope="module")
def encoder():
    from app.ai.embeddings.search_encoder import E5SearchEncoder

    return E5SearchEncoder(settings.search_model_path)


@needs_encoder
def test_count_tokens_matches_the_tokenizer(encoder):
    text = "Aurum Millet Bar costs ₹249 for a box of 6."
    tokenizer = encoder._load_tokenizer()
    assert encoder.count_tokens(text) == len(tokenizer.encode(text, add_special_tokens=False))
    assert encoder.count_tokens("") == 0
    assert encoder.count_tokens("passage: hello") > encoder.count_tokens("hello")


@needs_encoder
def test_passages_are_normalised_384_vectors(encoder):
    vectors = encoder.passages(["Keep the bars dry.", "Use #AurumMillet in every post."])
    assert vectors.shape == (2, 384) and vectors.dtype == np.float32
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-5)
    assert encoder.passages([]).shape == (0, 384)
    with pytest.raises(ValueError):
        encoder.passages(["word " * 600])


@needs_encoder
def test_real_tokenizer_chunks_of_a_fixture_pdf_fit_one_window(encoder):
    long_page = [HEADER, "Overview", *(
        f"Sentence {i} explains how the millet bar keeps its texture in humid weather "
        f"and why creators should show the pack front clearly in the first seconds."
        for i in range(40))]
    doc = extract_pdf(_pdf([long_page, SHEET[1]]), "Aurum Millet Bar")
    chunks = chunk(doc, encoder.count_tokens)
    assert len(chunks) > 2
    assert all(c.token_count <= HARD_LIMIT for c in chunks)
    assert all(encoder.count_tokens(PASSAGE_PREFIX + c.text) == c.token_count for c in chunks)
