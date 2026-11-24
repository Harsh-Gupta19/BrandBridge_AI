"""Inspect RAG extraction + chunking (+ embedding) on the synthetic product PDFs.

No database, no LLM. Reads ``<BB_DATA>/product_docs/manifest.json``.

    python -m scripts.rag_inspect                  # 20 PDFs (first 20 brand folders,
                                                   # first PDF in each), embedded
    python -m scripts.rag_inspect --all            # every PDF: extract + chunk only
    python -m scripts.rag_inspect --spec-headings  # Title Case / ALL CAPS rule only

Prints counts and the first 200 characters of each sample's first chunk; never the key.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

from app.ai.embeddings.search_encoder import E5SearchEncoder
from app.ai.rag.chunk import Chunk, chunk
from app.ai.rag.extract import ExtractedDoc, NoTextLayer, extract_pdf
from app.core.config import settings

SAMPLE_BRANDS = 20


def _manifest() -> tuple[Path, list[dict]]:
    root = Path(settings.bb_data) / "product_docs"
    with (root / "manifest.json").open(encoding="utf-8") as handle:
        files = json.load(handle)["files"]
    return root.parent, files


def _sample(files: list[dict]) -> list[dict]:
    """First PDF (by path) of each of the first 20 brand folders (by name): reproducible."""
    by_brand: dict[str, list[dict]] = defaultdict(list)
    for entry in files:
        by_brand[entry["brand_folder"]].append(entry)
    return [sorted(by_brand[b], key=lambda e: e["pdf_path"])[0]
            for b in sorted(by_brand)[:SAMPLE_BRANDS]]


def _stats(values: list[int]) -> str:
    if not values:
        return "-"
    return f"{min(values)}/{statistics.median(values):g}/{max(values)}"


def _process(root: Path, entry: dict, encoder: E5SearchEncoder,
             sentence_case: bool) -> tuple[ExtractedDoc | None, list[Chunk], float]:
    started = time.perf_counter()
    try:
        doc = extract_pdf(root / entry["pdf_path"], entry["product_name"],
                          sentence_case_headings=sentence_case)
    except NoTextLayer:
        return None, [], time.perf_counter() - started
    return doc, chunk(doc, encoder.count_tokens), time.perf_counter() - started


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--all", action="store_true",
                        help="all PDFs, extract + chunk only (no embedding)")
    parser.add_argument("--spec-headings", action="store_true",
                        help="turn sentence-case headings off (Title Case / ALL CAPS only)")
    args = parser.parse_args()

    sentence_case = not args.spec_headings
    encoder = E5SearchEncoder(settings.search_model_path)
    root, files = _manifest()
    entries = files if args.all else _sample(files)
    threads = "-"
    if not args.all:
        import torch

        encoder._load_model()  # load before timing, so the rate is encoding only
        threads = torch.get_num_threads()
    print(f"encoder revision={encoder.revision} pdfs={len(entries)} "
          f"headings={'sentence case' if sentence_case else 'spec rule'} "
          f"cpu_count={os.cpu_count()} torch_threads={threads}")

    chunk_counts: list[int] = []
    heading_counts: list[int] = []
    all_tokens: list[int] = []
    no_text: list[str] = []
    extract_s = 0.0
    embed_s = 0.0
    embedded = 0
    for entry in entries:
        doc, chunks, seconds = _process(root, entry, encoder, sentence_case)
        extract_s += seconds
        if doc is None:
            no_text.append(entry["pdf_path"])
            if not args.all:
                print(f"\n{entry['pdf_path']}: NO TEXT LAYER")
            continue
        chunk_counts.append(len(chunks))
        heading_counts.append(sum(len(page.headings) for page in doc.pages))
        tokens = [c.token_count for c in chunks]
        all_tokens.extend(tokens)
        if args.all:
            continue
        started = time.perf_counter()
        vectors = encoder.passages([c.text for c in chunks])
        embed_s += time.perf_counter() - started
        embedded += len(chunks)
        assert vectors.shape == (len(chunks), 384)
        headings = [h for page in doc.pages for h in page.headings]
        print(f"\n{entry['pdf_path'].removeprefix('product_docs/')}  (title: {doc.title})")
        print(f"  pages={len(doc.pages)} chunks={len(chunks)} "
              f"tokens min/median/max={_stats(tokens)}")
        print(f"  headings ({len(headings)}): {headings}")
        if chunks:
            first = chunks[0].text[:200].replace("\n", " / ")
            print(f"  first chunk: {first}")

    print("\n==== totals")
    print(f"PDFs={len(entries)} with text={len(chunk_counts)} no text layer={len(no_text)}")
    print(f"chunks={sum(chunk_counts)} per PDF min/median/max={_stats(chunk_counts)}")
    print(f"headings per PDF min/median/max={_stats(heading_counts)} "
          f"mean={statistics.mean(heading_counts) if heading_counts else 0:.1f}")
    print(f"tokens per chunk min/median/max={_stats(all_tokens)} "
          f"(limit 380, target 300)")
    print(f"extract+chunk time={extract_s:.1f}s ({extract_s / max(len(entries), 1):.2f}s/PDF)")
    if not args.all:
        rate = embedded / embed_s if embed_s else 0
        print(f"embedding time={embed_s:.1f}s chunks/second={rate:.1f}")
    for path in no_text:
        print(f"  no text: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
