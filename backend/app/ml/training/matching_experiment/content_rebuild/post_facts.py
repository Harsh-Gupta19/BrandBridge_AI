"""Per-post facts the cluster builder needs, written to files (the database reads are injected).

* Engagement inputs, exactly as `ContentClusterService._engagement` assembles them: the platform of
  the post's account, its typed view / like / comment / share counts and the account's followers
  from the latest snapshot (`SocialRepository.latest_snapshots`). No text is kept.
* Fallback vectors for posts a generation completed but the OLD run has no base-e5 vector for:
  `encoder.query(post_text(item))`, the production fallback of `ContentClusterService._vectors`
  for the `query` role. The text is encoded in memory and never stored.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from app.ml.content.engagement import PostCounts
from app.ml.training.content_understanding.pseudonym import pseudonymise

FACTS_SCHEMA = pa.schema([("post_id", pa.string()), ("creator_pid", pa.string()), ("platform", pa.string()),
                          ("views", pa.int64()), ("likes", pa.int64()), ("comments", pa.int64()),
                          ("shares", pa.int64()), ("followers", pa.int64())])
FALLBACK_INDEX_SCHEMA = pa.schema([("row", pa.int64()), ("post_id", pa.string())])


def fact_rows(items: Iterable[Any], followers: Mapping[Any, int | None], platforms: Mapping[Any, str | None],
              salt: bytes) -> list[dict[str, Any]]:
    """One row per post from (id, creator_id, social_account_id, view/like/comment/share counts) records,
    the latest followers and the platform per account (as `ContentClusterService._engagement`)."""
    return [{"post_id": str(r.id), "creator_pid": pseudonymise(r.creator_id, salt),
             "platform": platforms.get(r.social_account_id), "views": r.view_count, "likes": r.like_count,
             "comments": r.comment_count, "shares": r.share_count, "followers": followers.get(r.social_account_id)}
            for r in items]


def write_facts(rows: Sequence[Mapping[str, Any]], path: Path) -> Path:
    """Facts as a sorted zstd parquet file."""
    rows = sorted(rows, key=lambda r: r["post_id"])
    pq.write_table(pa.Table.from_pylist(list(rows), schema=FACTS_SCHEMA), Path(path), compression="zstd")
    return Path(path)


def read_post_counts(path: Path) -> dict[str, PostCounts]:
    """{post_id: PostCounts} from a facts file."""
    table = pq.read_table(Path(path), schema=FACTS_SCHEMA).to_pydict()
    return {pid: PostCounts(table["platform"][i], table["views"][i], table["likes"][i], table["comments"][i],
                            table["shares"][i], table["followers"][i])
            for i, pid in enumerate(table["post_id"])}


def fallback_candidates(completed: Iterable[str], has_vector: Callable[[str], bool]) -> list[str]:
    """Completed posts (in any generation) without an OLD base-e5 vector, sorted."""
    return sorted({pid for pid in completed if not has_vector(pid)})


def fallback_vectors(items: Iterable[Any], encoder: Any) -> dict[str, np.ndarray]:
    """{post_id: encoder.query(post_text(item))} for the given post rows (the production query-role fallback)."""
    from app.services.content_clusters import post_text

    texts = {str(item.id): post_text(item) for item in items}
    return {pid: np.asarray(encoder.query(texts[pid]), dtype=np.float32) for pid in sorted(texts)}


def write_fallback(vectors: Mapping[str, np.ndarray], out_dir: Path, vectors_file: str, index_file: str) -> None:
    """Fallback vectors (float32, sorted by post id) and their index."""
    ids = sorted(vectors)
    matrix = np.stack([vectors[p] for p in ids]).astype(np.float32) if ids else np.zeros((0, 384), np.float32)
    np.save(Path(out_dir) / vectors_file, matrix, allow_pickle=False)
    pq.write_table(pa.Table.from_pylist([{"row": i, "post_id": p} for i, p in enumerate(ids)],
                                        schema=FALLBACK_INDEX_SCHEMA), Path(out_dir) / index_file, compression="zstd")


FACTS_FILE = "post_facts.parquet"
FALLBACK_VECTORS_FILE = "fallback_vectors.npy"
FALLBACK_INDEX_FILE = "fallback_index.parquet"


def completed_posts(prediction_files: Sequence[Path]) -> set[str]:
    """Posts with a COMPLETED OUTPUT01 row in any of the prediction files."""
    out: set[str] = set()
    for path in prediction_files:
        table = pq.read_table(Path(path), columns=["post_id", "output_type", "status"]).to_pydict()
        out.update(p for p, t, s in zip(table["post_id"], table["output_type"], table["status"], strict=True)
                   if t == "OUTPUT01" and s == "COMPLETED")
    return out


def run_folder(fetch_facts: Callable[[], tuple[list[Any], dict[Any, Any], dict[Any, Any]]],
               fetch_items: Callable[[Sequence[str]], list[Any]], vector_run_dir: Path,
               prediction_files: Sequence[Path], runs_root: Path, config: Any, salt: bytes,
               encoder_loader: Callable[[], Any]) -> Path:
    """Post facts and fallback vectors (the reads are injected: they run read-only at the CLI edge)."""
    import json

    from app.ml.training.matching_experiment.content_rebuild.old_aux import VectorLookup
    from app.ml.training.matching_experiment.runs import sha256_file, start_run
    from app.ml.training.matching_experiment.timing import require_free_disk, stage

    o1 = config.output01
    with start_run(runs_root, "db_inputs", config, inputs=list(prediction_files)) as run:
        require_free_disk(runs_root, config.disk.min_free_gb)
        with stage("post_facts", run.timings) as t:
            items, followers, platforms = fetch_facts()
            facts = fact_rows(items, followers, platforms, salt)
            t.items = len(facts)
        write_facts(facts, run.folder / FACTS_FILE)
        lookup = VectorLookup.from_run(vector_run_dir, o1.vectors_file, o1.vector_index_file)
        candidates = fallback_candidates(completed_posts(prediction_files), lambda pid: pid in lookup)
        with stage("fallback_encode", run.timings) as t:
            vectors = fallback_vectors(fetch_items(candidates), encoder_loader()) if candidates else {}
            t.items = len(vectors)
        write_fallback(vectors, run.folder, FALLBACK_VECTORS_FILE, FALLBACK_INDEX_FILE)
        names = (FACTS_FILE, FALLBACK_VECTORS_FILE, FALLBACK_INDEX_FILE)
        (run.folder / "SHA256SUMS").write_text("".join(f"{sha256_file(run.folder / n)}  {n}\n" for n in sorted(names)))
        run.metrics = {"posts": len(facts), "posts_with_followers": sum(f["followers"] is not None for f in facts),
                       "posts_with_views": sum(f["views"] is not None for f in facts),
                       "fallback_candidates": len(candidates), "fallback_encoded": len(vectors),
                       "fallback_missing_in_db": len(set(candidates) - set(vectors))}
        (run.folder / "manifest.json").write_text(json.dumps(run.metrics, indent=2, sort_keys=True) + "\n")
        run.outputs = [run.folder / n for n in names]
    return run.folder


def read_fallback(folder: Path) -> dict[str, np.ndarray]:
    """{post_id: fallback vector} of a db_inputs run folder."""
    matrix = np.load(Path(folder) / FALLBACK_VECTORS_FILE)
    index = pq.read_table(Path(folder) / FALLBACK_INDEX_FILE, schema=FALLBACK_INDEX_SCHEMA).to_pylist()
    return {r["post_id"]: matrix[r["row"]] for r in index}
