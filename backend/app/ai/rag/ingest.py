"""RAG ingestion (Build Manual F11): PDF -> pages -> chunks, page numbers kept.

    pages = extract_pages(pdf_bytes)            # [(page_number, text)], empty text skipped
    chunks = split_pages(pages)                 # [Chunk(index, page, text, token_estimate)]

Chunks are about CHUNK_CHARS characters with CHUNK_OVERLAP characters of overlap, split on
paragraph, then sentence, then word boundaries (the recursive splitter from the manual,
800 / 120, written here without the LangChain import so the unit tests run on any machine;
``langchain_text_splitters.RecursiveCharacterTextSplitter`` with the same sizes gives the
same cuts on plain text). Embedding happens in the service with the shared encoder.

Layer rule: returns plain data; persistence happens in services/knowledge.py.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass

CHUNK_CHARS = 800
CHUNK_OVERLAP = 120
_SEPARATORS = ("\n\n", "\n", ". ", "! ", "? ", "; ", ", ", " ")
_SPACES = re.compile(r"[ \t]+")


@dataclass(frozen=True)
class Chunk:
    index: int
    page: int | None
    text: str

    @property
    def token_estimate(self) -> int:
        return max(1, len(self.text) // 4)


def extract_pages(data: bytes) -> list[tuple[int, str]]:
    """(page number from 1, cleaned text) for every page that has text."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages: list[tuple[int, str]] = []
    for number, page in enumerate(reader.pages, start=1):
        text = clean(page.extract_text() or "")
        if text:
            pages.append((number, text))
    return pages


def clean(text: str) -> str:
    text = text.replace("\r", "\n")
    text = _SPACES.sub(" ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return "\n".join(line.strip() for line in text.split("\n")).strip()


def _split(text: str, size: int, separators: tuple[str, ...]) -> list[str]:
    """Recursive split: cut on the coarsest separator that keeps pieces under ``size``."""
    if len(text) <= size:
        return [text]
    if not separators:
        return [text[i : i + size] for i in range(0, len(text), size)]
    sep, rest = separators[0], separators[1:]
    parts = [p for p in text.split(sep) if p.strip()]
    if len(parts) <= 1:
        return _split(text, size, rest)
    out: list[str] = []
    buffer = ""
    for part in parts:
        candidate = f"{buffer}{sep}{part}" if buffer else part
        if len(candidate) <= size:
            buffer = candidate
            continue
        if buffer:
            out.append(buffer)
        buffer = part if len(part) <= size else ""
        if len(part) > size:
            out.extend(_split(part, size, rest))
    if buffer:
        out.append(buffer)
    return out


def _with_overlap(pieces: list[str], overlap: int) -> list[str]:
    if overlap <= 0 or len(pieces) < 2:
        return pieces
    out = [pieces[0]]
    for prev, cur in zip(pieces, pieces[1:], strict=False):
        tail = prev[-overlap:]
        cut = tail.find(" ")
        tail = tail[cut + 1 :] if cut >= 0 else tail
        out.append(f"{tail} {cur}".strip() if tail else cur)
    return out


def split_pages(
    pages: list[tuple[int, str]], *, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP
) -> list[Chunk]:
    """Chunks across the document, each tagged with the page it starts on."""
    chunks: list[Chunk] = []
    for page, text in pages:
        pieces = _with_overlap(_split(text, size, _SEPARATORS), overlap)
        for piece in pieces:
            piece = piece.strip()
            if piece:
                chunks.append(Chunk(index=len(chunks), page=page, text=piece))
    return chunks


def split_text(text: str, *, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP) -> list[Chunk]:
    return split_pages([(1, clean(text))], size=size, overlap=overlap) if text.strip() else []
