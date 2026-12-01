"""M35 creator-document variants: creator search vectors with 0 / 10 / 30 newest captions, and the
content-off content_fit (the profile similarity) they give.

Documents come from production's `SearchRepository.documents` (read at the CLI edge with the M34
live-status bypass and only the caption count changed by a session hook); each is encoded as
`search_vectors.encode_documents` does. The production count must reproduce the M34 full-coverage
creator vectors exactly (same text hashes, cosine >= the parity floor) or the run fails. With content
off, `content_fit` is the rescaled profile cosine (the prior, marked missing, when a vector is absent), so
a variant only changes that one feature and the rows are re-scored without rebuilding the cache.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from app.ml.training.matching_experiment import search_vectors as sv

FEATURE = "content_fit"


def read_hashed(out_dir: Path) -> dict[tuple[str, str], tuple[np.ndarray, str]]:
    """{(kind, key): (vector, source_hash)} of a written vector folder (the parity check compares text hashes)."""
    import pyarrow.parquet as pq

    matrix = np.load(Path(out_dir) / sv.VECTORS_FILE)
    index = pq.read_table(Path(out_dir) / sv.INDEX_FILE, schema=sv.INDEX_SCHEMA).to_pylist()
    return {(r["kind"], r["key"]): (matrix[r["row"]], r["source_hash"]) for r in index}


def creator_keys(vectors: Mapping[tuple[str, str], Any]) -> dict[tuple[str, str], Any]:
    """Only the creator rows of a vector index."""
    return {k: v for k, v in vectors.items() if k[0] == "creator"}


def profile_cosine(creator: Any, campaign: Any) -> float | None:
    """The engine's profile cosine of two stored vectors (None when either is absent or all zeros)."""
    from app.services.pair_engine import cosine

    if creator is None or campaign is None:
        return None
    return cosine([float(x) for x in creator], [float(x) for x in campaign])


def with_profile_fit(rows: Sequence[Mapping[str, Any]], vectors: Mapping[tuple[str, str], Any], low: float,
                     high: float, prior: float) -> list[dict[str, Any]]:
    """Rows with the content-off content_fit recomputed from these vectors and this rescale range."""
    from app.ml.inference.reciprocal import rescale_similarity

    def vec(kind: str, key: str) -> Any:
        found = vectors.get((kind, key))
        return None if found is None else found[0]

    out = []
    for r in rows:
        new = dict(r)
        if r["scored"]:
            raw = profile_cosine(vec("creator", r["creator_pid"]), vec("campaign", r["campaign_id"]))
            missing = raw is None
            new[f"{FEATURE}__value"] = prior if missing else rescale_similarity(raw, low, high)
            new[f"{FEATURE}__confidence"] = 0.0 if missing else 1.0
            new[f"{FEATURE}__missing"] = missing
        out.append(new)
    return out


def reproduction(cached: Sequence[Mapping[str, Any]], recomputed: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """How far the recomputed content_fit is from the cached one (scored rows, same order)."""
    pairs = [(a, b) for a, b in zip(cached, recomputed, strict=True) if a["scored"]]
    diffs = [abs(a[f"{FEATURE}__value"] - b[f"{FEATURE}__value"]) for a, b in pairs]
    flags = sum(a[f"{FEATURE}__missing"] != b[f"{FEATURE}__missing"] for a, b in pairs)
    return {"scored_rows": len(pairs), "max_abs_difference": max(diffs, default=0.0), "missing_flag_differs": flags}


def run_folder(fetch: Callable[[int], tuple[list[Any], dict[str, int]]], full_dir: Path, runs_root: Path,
               config: Any, salt: bytes, encoder_loader: Callable[[], Any]) -> Path:
    """Encode the creator documents of every caption count; the production count must reproduce M34."""
    import json

    from app.ml.training.matching_experiment.runs import start_run
    from app.ml.training.matching_experiment.timing import require_free_disk, stage

    p7, cfg = config.phase7, config.search_vectors
    reference = creator_keys(read_hashed(Path(full_dir)))
    with start_run(runs_root, "creator_documents", config, inputs=[Path(full_dir) / sv.INDEX_FILE]) as run:
        encoder = encoder_loader()
        report: dict[str, Any] = {}
        for n in p7.document_captions:
            require_free_disk(runs_root, config.disk.min_free_gb)
            with stage(f"documents_{n}", run.timings) as t:
                docs, hooks = fetch(n)
                t.items = len(docs)
            usable, near_empty = sv.split_near_empty(docs, cfg.min_text_chars)
            with stage(f"encode_{n}", run.timings) as t:
                matrix, rows = sv.encode_documents(usable, encoder, salt)
                t.items = len(rows)
            folder = run.folder / f"captions_{n}"
            folder.mkdir()
            sv.write_vectors(matrix, rows, folder, encoder)
            report[str(n)] = {"documents": len(docs), "encoded": len(rows), "near_empty_missing": len(near_empty),
                              "hooks": hooks, "length": sv.length_distribution([r["text_chars"] for r in rows]),
                              "kinds": dict(Counter(r["kind"] for r in rows))}
            if n == p7.production_captions:
                check = sv.parity(reference, sv.keyed(matrix, rows), cfg.parity_min_cosine)
                extra = len(set(sv.keyed(matrix, rows)) - set(reference))
                report["parity_with_m34"] = {**check, "extra_in_variant": extra,
                                             "passed": check["passed"] and extra == 0}
        run.metrics = report
        (run.folder / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        run.outputs = [run.folder / "report.json"]
        if not report.get("parity_with_m34", {}).get("passed"):
            raise RuntimeError("the production caption count does not reproduce the M34 creator vectors")
    return run.folder


def merged(full: Mapping[tuple[str, str], Any], variant: Mapping[tuple[str, str], Any]) -> dict[tuple[str, str], Any]:
    """The M34 campaign vectors with a variant's creator vectors (a creator absent from the variant is missing)."""
    return {**{k: v for k, v in full.items() if k[0] == "campaign"}, **creator_keys(variant)}


def cosine_percentiles(rows: Sequence[Mapping[str, Any]], vectors: Mapping[tuple[str, str], Any],
                       percentiles: Sequence[float]) -> dict[str, float | None]:
    """Percentiles of the profile cosine over the rows (scored, both vectors present)."""
    values = []
    for r in rows:
        if not r["scored"]:
            continue
        creator, campaign = vectors.get(("creator", r["creator_pid"])), vectors.get(("campaign", r["campaign_id"]))
        raw = profile_cosine(None if creator is None else creator[0], None if campaign is None else campaign[0])
        if raw is not None:
            values.append(raw)
    if not values:
        return {str(p): None for p in percentiles}
    q = np.percentile(np.asarray(values), list(percentiles))
    return {"n": len(values), **{str(p): round(float(v), 4) for p, v in zip(percentiles, q, strict=True)}}
