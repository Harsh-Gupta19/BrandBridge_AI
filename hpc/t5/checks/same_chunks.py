"""same_chunks: what product-sheet ingestion stores is unchanged (P13 gate).

    cd backend
    DATABASE_URL=<.../bb_t5_base_*> .venv/Scripts/python ../hpc/t5/checks/same_chunks.py dump \
        --out <ref.parquet>
    DATABASE_URL=<.../bb_t5_base_*> .venv/Scripts/python ../hpc/t5/checks/same_chunks.py compare \
        --ref <ref.parquet> [--tamper] [--report out.json]

Reads (READ ONLY) every PRODUCT_SHEET document and its chunks (the 200 that step g ingests and the
untouched rest), keyed by the document's file checksum and the chunk index:
  document rows   ingest_status, page_count, language, error, mime type, chunk count     exact
  chunk rows      the chunk text (as sha256), page_number / page_from / page_to, section title
                  (sha256), token_count, text_sha256, chunk_metadata, encoder_revision,
                  embedding_role, has an embedding                                      exact
  chunk vectors   through same_vectors.compare: cosine >= 0.9999, revision fd1525a9, same
                  text_sha256; with T5_CHECK_VEC_EXACT=1 every vector must be bit-identical
                  (when the encode path is unchanged)
The order and count of chunks per document follow from the keys (missing / extra rows fail).
--tamper changes one chunk's text hash (the deliberate-fail demo). The reference parquet is local
(checks/ref/.gitignore); texts and titles are stored only as sha256.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import Spec, guarded_url, read_only_url, run_cli, sha256_text  # noqa: E402

SPEC = Spec(name="same_chunks", keys=("doc_key", "chunk_index"), floats=(), tol=0.0,
            gates="P13 (ingestion: chunker, batched embedding, bulk writes)",
            meta={"ignore": ("vec",)})


def _sha(text) -> str | None:
    return None if text is None else sha256_text(text)


def rows(url: str) -> list[dict]:
    import psycopg

    plain = read_only_url(url).replace("postgresql+psycopg://", "postgresql://", 1)
    out = []
    with psycopg.connect(plain) as conn:
        docs = conn.execute("""
            SELECT d.id, d.checksum, d.ingest_status, d.page_count, d.language,
                   d.ingest_error, d.mime_type,
                   (SELECT count(*) FROM document_chunks c WHERE c.document_id = d.id)
            FROM documents d WHERE d.document_type = 'PRODUCT_SHEET'""").fetchall()
        key = {d[0]: d[1] for d in docs}
        for d in docs:
            out.append({"doc_key": d[1], "chunk_index": -1, "kind": "document",
                        "status": d[2], "page_count": d[3], "language": d[4],
                        "error_sha": _sha(d[5]), "mime": d[6], "chunk_count": int(d[7]),
                        "vec": None})
        for c in conn.execute("""
                SELECT c.document_id, c.chunk_index, c.chunk_text, c.page_number, c.page_from,
                       c.page_to, c.section_title, c.token_count, c.text_sha256,
                       c.metadata, c.encoder_revision, c.embedding_role,
                       c.embedding::text
                FROM document_chunks c JOIN documents d ON d.id = c.document_id
                WHERE d.document_type = 'PRODUCT_SHEET'"""):
            out.append({"doc_key": key[c[0]], "chunk_index": int(c[1]), "kind": "chunk",
                        "text_sha": _sha(c[2]), "page_number": c[3], "page_from": c[4],
                        "page_to": c[5], "section_sha": _sha(c[6]), "token_count": c[7],
                        "text_sha256": c[8],
                        "metadata": json.dumps(c[9] or {}, sort_keys=True),
                        "encoder_revision": c[10], "embedding_role": c[11],
                        "has_embedding": c[12] is not None, "vec": c[12]})
    return out


def build(args):
    """Read the stored product-sheet documents and chunks (READ ONLY)."""
    import pandas as pd

    url = guarded_url()
    df = pd.DataFrame(rows(url))
    for col in ("page_count", "chunk_count", "page_number", "page_from", "page_to",
                "token_count"):
        df[col] = df[col].astype("Int64")
    docs = int((df["kind"] == "document").sum())
    # chunks first and text_sha first after the keys: --tamper (common.tamper) then changes
    # one chunk's text hash
    first = ["doc_key", "chunk_index", "text_sha"]
    df = df[first + [c for c in df.columns if c not in first]]
    df = df.sort_values(["kind", "doc_key", "chunk_index"], key=lambda s: s.map(
        {"chunk": 0, "document": 1}) if s.name == "kind" else s).reset_index(drop=True)
    return df, {"documents": docs, "chunks": int(len(df) - docs)}


def vectors_post(old, new, result) -> None:
    """Chunk vectors through same_vectors.compare (cosine >= 0.9999, revision, text hash)."""
    import numpy as np
    from same_vectors import compare

    def as_map(df):
        out = {}
        for r in df[df["kind"] == "chunk"].itertuples():
            if isinstance(r.vec, str):
                out[("chunk", f"{r.doc_key}:{r.chunk_index}")] = (
                    np.array(json.loads(r.vec), dtype=np.float32), r.encoder_revision,
                    r.text_sha256)
        return out

    v = compare(as_map(old), as_map(new))
    v.pop("examples", None)
    exact = os.environ.get("T5_CHECK_VEC_EXACT") == "1"
    v["exact_required"] = exact
    if exact and v["bit_identical"] != v["compared"]:
        v["ok"] = False
    result["vectors"] = v
    if not v["ok"]:
        result["ok"] = False


if __name__ == "__main__":
    sys.exit(run_cli(SPEC, build, post=vectors_post))
