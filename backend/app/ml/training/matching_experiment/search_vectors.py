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
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from app.ml.training.content_understanding.pseudonym import pseudonymise
from app.ml.training.matching_experiment.runs import sha256_file

INDEX_SCHEMA = pa.schema([("row", pa.int64()), ("kind", pa.string()), ("key", pa.string()),
                          ("representation_version", pa.string()), ("source_hash", pa.string()),
                          ("text_chars", pa.int64())])
COVERAGE_SCHEMA = pa.schema([("label_source", pa.string()), ("split", pa.string()), ("campaign_id", pa.string()),
                             ("creator_pid", pa.string()), ("in_production_index", pa.bool_()),
                             ("in_full_index", pa.bool_())])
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
                     "source_hash": source_hash(doc.text), "text_chars": len(doc.text.strip())})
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


def split_near_empty(docs: Sequence[Any], min_chars: int) -> tuple[list[Any], list[Any]]:
    """(usable documents, near-empty documents): a document under `min_chars` characters stays missing."""
    usable = [d for d in docs if len(d.text.strip()) >= min_chars]
    return usable, [d for d in docs if len(d.text.strip()) < min_chars]


def keyed(matrix: np.ndarray, rows: Sequence[Mapping[str, Any]]) -> dict[tuple[str, str], tuple[np.ndarray, str]]:
    """{(kind, key): (vector, source_hash)}."""
    return {(r["kind"], r["key"]): (matrix[r["row"]], r["source_hash"]) for r in rows}


def parity(production: Mapping[tuple[str, str], tuple[np.ndarray, str]],
           full: Mapping[tuple[str, str], tuple[np.ndarray, str]], min_cosine: float) -> dict[str, Any]:
    """Every production-index document must reappear in the full index with the same text hash and vector."""
    missing = sorted(set(production) - set(full))
    shared = sorted(set(production) & set(full))
    text_differs = [k for k in shared if production[k][1] != full[k][1]]
    cosines = np.array([float(np.dot(production[k][0], full[k][0])) for k in shared]) if shared else np.array([])
    below = int((cosines < min_cosine).sum())
    return {"production_documents": len(production), "missing_in_full": len(missing), "compared": len(shared),
            "text_hash_differs": len(text_differs), "min_cosine": float(cosines.min()) if len(cosines) else None,
            "below_min_cosine": below,
            "passed": not missing and not text_differs and below == 0 and len(shared) == len(production)}


def length_distribution(lengths: Sequence[int]) -> dict[str, Any]:
    """Count, mean and quantiles (min, p10, p50, p90, max) of document lengths in characters."""
    if not lengths:
        return {"n": 0}
    values = np.asarray(lengths, dtype=float)
    q = np.quantile(values, [0, 0.1, 0.5, 0.9, 1.0])
    return {"n": len(values), "mean": round(float(values.mean()), 1),
            **{k: int(v) for k, v in zip(("min", "p10", "p50", "p90", "max"), q, strict=True)}}


def pair_coverage(pairs: Sequence[Any], production_keys: set[tuple[str, str]], full_keys: set[tuple[str, str]],
                  salt: bytes) -> list[dict[str, Any]]:
    """Per labelled pair: whether both vectors exist in the production index and in the full index."""
    out = []
    for p in pairs:
        campaign, creator = ("campaign", str(p.campaign_id)), ("creator", pseudonymise(p.creator_id, salt))
        out.append({"label_source": p.label_source, "split": p.ml_split, "campaign_id": campaign[1],
                    "creator_pid": creator[1],
                    "in_production_index": campaign in production_keys and creator in production_keys,
                    "in_full_index": campaign in full_keys and creator in full_keys})
    return out


def coverage_table(pairs: Sequence[Mapping[str, Any]], production_keys: set[tuple[str, str]],
                   full_keys: set[tuple[str, str]]) -> list[dict[str, Any]]:
    """Per split and label source: pairs, pairs with both vectors, campaigns with a vector (both indexes)."""
    groups: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for p in pairs:
        groups.setdefault((p["split"], p["label_source"]), []).append(p)
    rows = []
    for (split, source), items in sorted(groups.items()):
        campaigns = {p["campaign_id"] for p in items}
        rows.append({"split": split, "label_source": source, "pairs": len(items),
                     "pairs_both_full": sum(p["in_full_index"] for p in items),
                     "pairs_both_production": sum(p["in_production_index"] for p in items),
                     "campaigns": len(campaigns),
                     "campaigns_full": sum(("campaign", c) in full_keys for c in campaigns),
                     "campaigns_production": sum(("campaign", c) in production_keys for c in campaigns)})
    return rows


def labelled_entities(pairs: Sequence[Any], production_docs: Sequence[Any]) -> set[tuple[Any, Any]]:
    """(SearchKind, id) of every labelled campaign and creator, plus every production-index entity."""
    from app.schemas.search import SearchKind

    out = {(SearchKind.CAMPAIGN, p.campaign_id) for p in pairs} | {(SearchKind.CREATOR, p.creator_id) for p in pairs}
    return out | {(d.kind, d.id) for d in production_docs}


def run_full_folder(fetch_production: Callable[[], list[Any]],
                    fetch_full: Callable[[set[tuple[Any, Any]]], tuple[list[Any], dict[str, int]]],
                    fetch_pairs: Callable[[], list[Any]], runs_root: Path, config: Any, salt: bytes,
                    encoder_loader: Callable[[], Any]) -> Path:
    """Production-index and full-coverage search vectors, parity, coverage flags; returns the run folder.

    Raises (the run is kept and marked failed) when the parity check fails."""
    from app.ml.training.matching_experiment.runs import start_run
    from app.ml.training.matching_experiment.timing import require_free_disk, stage

    cfg = config.search_vectors
    with start_run(runs_root, "search_vectors_full", config) as run:
        with stage("documents", run.timings) as t:
            production_docs = fetch_production()
            pairs = fetch_pairs()
            full_docs, removed = fetch_full(labelled_entities(pairs, production_docs))
            t.items = len(full_docs)
        usable, near_empty = split_near_empty(full_docs, cfg.min_text_chars)
        encoder = encoder_loader()
        require_free_disk(runs_root, config.disk.min_free_gb)
        with stage("encode_production", run.timings) as t:
            p_matrix, p_rows = encode_documents(production_docs, encoder, salt)
            t.items = len(p_rows)
        with stage("encode_full", run.timings) as t:
            f_matrix, f_rows = encode_documents(usable, encoder, salt)
            t.items = len(f_rows)
        for name, matrix, rows in (("production", p_matrix, p_rows), ("full", f_matrix, f_rows)):
            (run.folder / name).mkdir()
            write_vectors(matrix, rows, run.folder / name, encoder)
        production, full = keyed(p_matrix, p_rows), keyed(f_matrix, f_rows)
        check = parity(production, full, cfg.parity_min_cosine)
        new_keys = set(full) - set(production)
        coverage = pair_coverage(pairs, set(production), set(full), salt)
        pq.write_table(pa.Table.from_pylist(coverage, schema=COVERAGE_SCHEMA), run.folder / "pair_coverage.parquet",
                       compression="zstd")
        run.metrics = {"parity": check, "removed_filters": removed,
                       "documents": {"production": len(p_rows), "full_requested": len(full_docs),
                                     "full_encoded": len(f_rows), "near_empty_missing": len(near_empty),
                                     "near_empty_by_kind": dict(Counter(d.kind.value for d in near_empty))},
                       "new_items_length": {kind: length_distribution([r["text_chars"] for r in f_rows
                                                                       if (r["kind"], r["key"]) in new_keys
                                                                       and r["kind"] == kind])
                                            for kind in ("campaign", "creator")},
                       "coverage": coverage_table(coverage, set(production), set(full))}
        (run.folder / "report.json").write_text(json.dumps(run.metrics, indent=2, sort_keys=True) + "\n")
        run.outputs = [run.folder / "pair_coverage.parquet", run.folder / "report.json"]
        if not check["passed"]:
            raise RuntimeError("parity with the production search index failed")
    return run.folder
