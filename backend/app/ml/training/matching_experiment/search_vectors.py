"""Creator and campaign search vectors for the local pool, as SearchIndexService makes them, to files.

Documents come from the production `SearchRepository.documents` (read at the CLI edge) (creators and campaigns; the same
discoverability filters), each is encoded alone with `encoder.documents([doc])` (the
`e5-search-400token-normalized-mean-v1` recipe, role passage) and checked as `SearchIndexService.index`
checks it (384-d, finite, unit norm). Each row records `representation_version` and `source_hash`.
Creator ids are pseudonymised; the document text is never stored. Nothing is written to the database.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from app.ml.training.content_understanding.pseudonym import pseudonymise
from app.ml.training.matching_experiment.runs import sha256_file

INDEX_SCHEMA = pa.schema([("row", pa.int64()), ("kind", pa.string()), ("key", pa.string()),
                          ("representation_version", pa.string()), ("source_hash", pa.string())])
VECTORS_FILE = "search_vectors.npy"
INDEX_FILE = "search_index.parquet"
NORM_TOLERANCE = 1e-4
DIM = 384


class InvalidVectorError(ValueError):
    """A search vector is not a finite unit-norm 384-d vector."""


def check_vector(vector: np.ndarray) -> np.ndarray:
    """The vector as float32 if it is finite, 384-d and unit-norm; InvalidVectorError otherwise."""
    vector = np.asarray(vector, dtype=np.float32)
    if vector.shape != (DIM,) or not np.isfinite(vector).all():
        raise InvalidVectorError("expected a finite 384-dimensional embedding")
    if not np.isclose(float(np.linalg.norm(vector)), 1.0, atol=NORM_TOLERANCE):
        raise InvalidVectorError("expected a unit-normalised embedding")
    return vector


def doc_key(doc: Any, salt: bytes) -> str:
    """The row key: the pseudonymised creator id, or the campaign id."""
    return pseudonymise(doc.id, salt) if doc.kind.value == "creator" else str(doc.id)


def encode_documents(docs: Sequence[Any], encoder: Any, salt: bytes,
                     on_doc: Callable[[], None] | None = None) -> tuple[np.ndarray, list[dict[str, Any]]]:
    """(vectors, index rows) for the documents, one encode per document as SearchIndexService does."""
    from app.services.search import representation_version, source_hash

    vectors, rows = [], []
    for doc in docs:
        vectors.append(check_vector(encoder.documents([doc])[0]))
        rows.append({"row": len(rows), "kind": doc.kind.value, "key": doc_key(doc, salt),
                     "representation_version": representation_version(doc, encoder),
                     "source_hash": source_hash(doc.text)})
        if on_doc is not None:
            on_doc()
    matrix = np.stack(vectors).astype(np.float32) if vectors else np.zeros((0, DIM), np.float32)
    return matrix, rows


def write_vectors(matrix: np.ndarray, rows: Sequence[dict[str, Any]], out_dir: Path, encoder: Any) -> dict[str, Any]:
    """search_vectors.npy, search_index.parquet, a manifest and SHA256SUMS; returns the manifest."""
    out_dir = Path(out_dir)
    np.save(out_dir / VECTORS_FILE, matrix, allow_pickle=False)
    pq.write_table(pa.Table.from_pylist(list(rows), schema=INDEX_SCHEMA), out_dir / INDEX_FILE, compression="zstd")
    files = {n: {"sha256": sha256_file(out_dir / n), "bytes": (out_dir / n).stat().st_size}
             for n in (VECTORS_FILE, INDEX_FILE)}
    manifest = {"kind": "matching_experiment_search_vectors", "encoder": encoder.name,
                "encoder_revision": encoder.revision, "recipe": encoder.recipe, "role": "passage",
                "counts": dict(sorted(Counter(r["kind"] for r in rows).items())), "files": files}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    sums = {n: f["sha256"] for n, f in files.items()} | {"manifest.json": sha256_file(out_dir / "manifest.json")}
    (out_dir / "SHA256SUMS").write_text("".join(f"{d}  {n}\n" for n, d in sorted(sums.items())))
    return manifest


def read_vectors(out_dir: Path) -> dict[tuple[str, str], tuple[np.ndarray, str]]:
    """{(kind, key): (vector, representation_version)} from a written folder."""
    matrix = np.load(Path(out_dir) / VECTORS_FILE)
    index = pq.read_table(Path(out_dir) / INDEX_FILE, schema=INDEX_SCHEMA).to_pylist()
    return {(r["kind"], r["key"]): (matrix[r["row"]], r["representation_version"]) for r in index}


def run_folder(fetch_documents: Callable[[], list[Any]], runs_root: Path, config: Any, salt: bytes,
               encoder_loader: Callable[[], Any], limit: int | None = None) -> Path:
    """Search vectors for the local pool (or its first `limit` documents) in a run folder; returns it.
    `fetch_documents` returns `SearchRepository.documents` for creators and campaigns (read-only, CLI edge)."""
    from app.ml.training.matching_experiment.runs import start_run
    from app.ml.training.matching_experiment.timing import require_free_disk, stage

    with start_run(runs_root, "search_vectors", config) as run:
        with stage("documents", run.timings) as t:
            docs = fetch_documents()[:limit]
            t.items = len(docs)
        with stage("load_encoder", run.timings):
            encoder = encoder_loader()
        with stage("encode", run.timings) as t:
            def count() -> None:
                t.items += 1
            matrix, rows = encode_documents(docs, encoder, salt, on_doc=count)
        require_free_disk(runs_root, config.disk.min_free_gb, needed_bytes=matrix.nbytes)
        manifest = write_vectors(matrix, rows, run.folder, encoder)
        run.metrics = {"counts": manifest["counts"], "limit": limit, "recipe": manifest["recipe"],
                       "encoder_revision": manifest["encoder_revision"]}
        run.outputs = [run.folder / VECTORS_FILE, run.folder / INDEX_FILE]
    return run.folder
