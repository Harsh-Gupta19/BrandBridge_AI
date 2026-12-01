"""Matching v2 P2 (plan spec sections 4-6): coverage, creator profiles, clusters, best-post index, arm C texts.

Files only: reads the v1 files (each checked against its v1 SHA256SUMS), the post dates file written by the CLI's
read-only date step, the N01 campaign annotation run and the pinned encoder (injected); writes one private run
folder with a manifest, SHA256SUMS and per-stage timings. No labels are read.
"""

from __future__ import annotations

import json
import random
import shutil
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from app.ml.training.matching_experiment.runs import sha256_file, start_run
from app.ml.training.matching_experiment.search_vectors import check_vector
from app.ml.training.matching_experiment.timing import stage
from app.ml.training.matching_v2 import campaign_text as ct
from app.ml.training.matching_v2 import clusters as cl
from app.ml.training.matching_v2 import posts as po
from app.ml.training.matching_v2 import profiles as pr
from app.ml.training.matching_v2.config import P2Config


class InputError(RuntimeError):
    """An input differs from the file v1 recorded."""


def verify(path: Path) -> str:
    """SHA-256 of a v1 file, checked against the SHA256SUMS next to it."""
    sums = {}
    for line in (path.parent / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split(None, 1)
        sums[name.strip()] = digest
    digest = sha256_file(path)
    if sums.get(path.name) != digest:
        raise InputError(f"{path.name} differs from its SHA256SUMS")
    return digest


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]


def load_vectors(root: Path, config: P2Config) -> tuple[np.ndarray, dict[str, tuple[str, int, int]]]:
    """All base-e5 post vectors (v1 OLD run, then fallback) and post -> (source, source row, matrix row)."""
    old = np.load(root / config.vectors_file)
    fallback = np.load(root / config.fallback_vectors_file)
    where: dict[str, tuple[str, int, int]] = {}
    for r in pq.read_table(root / config.vector_index_file, columns=["row", "post_id"]).to_pylist():
        where[r["post_id"]] = ("old", int(r["row"]), int(r["row"]))
    for r in pq.read_table(root / config.fallback_index_file).to_pylist():
        where.setdefault(r["post_id"], ("fallback", int(r["row"]), old.shape[0] + int(r["row"])))
    return np.vstack([old, fallback]).astype(np.float32), where


def _group_k(rows: list[dict[str, Any]]) -> dict[tuple[str, str], list[int]]:
    """k per k-means cluster, grouped by (creator, category)."""
    out: dict[tuple[str, str], list[int]] = defaultdict(list)
    for r in rows:
        if r["kind"] == "kmeans":
            out[(r["creator_pid"], r["category"])].append(r["k"])
    return out


def _write_parquet(rows: list[dict[str, Any]], path: Path, schema: pa.Schema) -> None:
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), path, compression="zstd")


def run(root: Path, dates_file: Path, encoder_factory: Callable[[], Any], config: P2Config | None = None) -> Path:
    """Run P2 into `<root>/<evidence_dir>/runs/p2_<time>_<hash>`; returns the folder."""
    config = config or P2Config()
    root = Path(root)
    snapshot = datetime.fromisoformat(config.snapshot_date)
    inputs = [root / f for f in (config.predictions_file, config.posts_file, config.vectors_file,
                                 config.vector_index_file, config.fallback_vectors_file, config.fallback_index_file)]
    inputs += [root / config.v1_clusters_dir / n for n in ("clusters.jsonl", "centroids.npy", "summaries.jsonl")]
    with start_run(root / config.evidence_dir / "runs", "p2", config, inputs=[*inputs, Path(dates_file)]) as run_:
        folder, timings, metrics = run_.folder, run_.timings, {}
        with stage("verify_inputs", timings) as t:
            hashes = {p.name: verify(p) for p in inputs}
            t.items = len(hashes)
        with stage("1_coverage", timings, disk_path=folder) as t:
            table = pq.read_table(root / config.predictions_file).to_pylist()
            posts = {pid: po.post_values(rows) for pid, rows in po.group_rows(table).items()}
            del table
            coverage = po.coverage(posts)
            no_prediction = [d for d, v in coverage["dimensions"].items() if v["posts_with_prediction"] == 0]
            coverage["dimensions_without_prediction"] = no_prediction
            (folder / "coverage.json").write_text(json.dumps(coverage, indent=2) + "\n")
            metrics["coverage"] = coverage
            t.items = len(posts)
        with stage("2_profiles", timings, disk_path=folder) as t:
            creator_of = {r["post_id"]: r["creator_pid"]
                          for r in pq.read_table(root / config.posts_file, columns=["post_id", "creator_pid"]).to_pylist()}
            by_creator: dict[str, list[str]] = defaultdict(list)
            for pid in sorted(posts):
                by_creator[creator_of[pid]].append(pid)
            dates = {r["post_id"]: r["published_at"] for r in pq.read_table(dates_file).to_pylist()}
            missing_dates = sum(1 for p in posts if dates.get(p) is None)
            window = f"last_{config.window_days}d"
            rows, extra = pr.build(by_creator, posts, dates, config.profile_dimensions, snapshot, config.window_days)
            _write_parquet(rows, folder / "creator_profiles.parquet", pa.schema([
                ("creator_pid", pa.string()), ("window", pa.string()), ("dimension", pa.string()),
                ("value", pa.string()), ("share", pa.float64()), ("n", pa.int64()), ("mean_confidence", pa.float64())]))
            known = [d for d in dates.values() if d is not None]
            metrics["profiles"] = {**pr.summary(rows, len(by_creator), extra["window_completed_posts"],
                                                config.window_min_posts, window),
                                   "snapshot_date": config.snapshot_date, "posts_without_date": missing_dates,
                                   "published_min": min(known).isoformat() if known else None,
                                   "published_max": max(known).isoformat() if known else None,
                                   "posts_after_snapshot": sum(d > snapshot for d in known)}
            t.items = len(rows)
        with stage("3_clusters", timings, disk_path=folder) as t:
            vectors, where = load_vectors(root, config)
            v1_dir = folder / "v1_category_clusters"
            v1_dir.mkdir()
            for n in ("clusters.jsonl", "centroids.npy"):
                shutil.copyfile(root / config.v1_clusters_dir / n, v1_dir / n)
            v1_clusters = read_jsonl(v1_dir / "clusters.jsonl")
            v1_centroids = np.load(v1_dir / "centroids.npy")
            v1_by_creator: dict[str, dict[str, int]] = defaultdict(dict)
            for c in v1_clusters:
                v1_by_creator[c["creator_pid"]][c["category_id"]] = int(c["row"])
            excluded = set(config.excluded_categories)
            a_rows, a_centres, b_rows, b_centres = [], [], [], []
            for creator in sorted(by_creator):
                members = []
                for pid in by_creator[creator]:
                    p = posts[pid]
                    if p["status"] != "COMPLETED" or pid not in where or not p["values"]["category"]:
                        continue
                    category = p["values"]["category"][0][0]
                    if category in excluded:
                        continue
                    sub = p["values"]["subcategory"][0] if p["values"]["subcategory"] else (None, None)
                    members.append({"post_id": pid, "category": category, "subcategory": sub[0],
                                    "confidence": float(sub[1] or 0.0), "row": where[pid][2],
                                    "recency": cl.recency_weight(dates.get(pid), snapshot, config.half_life_days)})
                with_sub = [m for m in members if m["subcategory"] and m["confidence"] > 0]
                plan = cl.v2a(with_sub, config.v2a_min_posts, set(v1_by_creator.get(creator, {})))
                for c in plan["clusters"]:
                    a_rows.append({"creator_pid": creator, "kind": "subcategory", "category": c["category"],
                                   "subcategory": c["subcategory"], "n": c["n"], "row": len(a_centres)})
                    a_centres.append(cl.weighted_centre(vectors[c["rows"]], c["weights"]))
                for category in plan["fallback_categories"]:
                    a_rows.append({"creator_pid": creator, "kind": "category_fallback", "category": category,
                                   "subcategory": None, "n": None, "row": len(a_centres)})
                    a_centres.append(v1_centroids[v1_by_creator[creator][category]].astype(np.float32))
                plan_b = cl.v2b(members, vectors, min_posts=config.v2b_min_posts, max_k=config.v2b_max_k,
                                posts_per_k=config.v2b_posts_per_k, seed=config.v2b_seed, n_init=config.v2b_n_init,
                                min_cluster=config.v2b_min_cluster, v1_categories=set(v1_by_creator.get(creator, {})))
                for c in plan_b["clusters"]:
                    b_rows.append({"creator_pid": creator, "kind": "kmeans", "category": c["category"], "k": c["k"],
                                   "n": c["n"], "row": len(b_centres)})
                    b_centres.append(cl.weighted_centre(vectors[c["rows"]], c["weights"]))
                for category in plan_b["fallback_categories"]:
                    b_rows.append({"creator_pid": creator, "kind": "category_fallback", "category": category, "k": None,
                                   "n": None, "row": len(b_centres)})
                    b_centres.append(v1_centroids[v1_by_creator[creator][category]].astype(np.float32))
            for name, rows_, centres in (("v2a", a_rows, a_centres), ("v2b", b_rows, b_centres)):
                (folder / f"clusters_{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows_))
                np.save(folder / f"centroids_{name}.npy", np.vstack(centres).astype(np.float32))
            metrics["clusters"] = {
                "v1_category": {"clusters": len(v1_clusters), "creators": len(v1_by_creator)},
                "v2a": {"clusters": len(a_rows), "creators": len({r["creator_pid"] for r in a_rows}),
                        "subcategory_clusters": sum(r["kind"] == "subcategory" for r in a_rows),
                        "category_fallbacks": sum(r["kind"] == "category_fallback" for r in a_rows)},
                "v2b": {"clusters": len(b_rows), "creators": len({r["creator_pid"] for r in b_rows}),
                        "kmeans_clusters": sum(r["kind"] == "kmeans" for r in b_rows),
                        "category_fallbacks": sum(r["kind"] == "category_fallback" for r in b_rows),
                        "creators_fallback_only": len({r["creator_pid"] for r in b_rows} -
                                                      {r["creator_pid"] for r in b_rows if r["kind"] == "kmeans"}),
                        "kmeans_categories_by_k_and_after_merge": {
                            f"k{k}->{m}": n for (k, m), n in sorted(Counter(
                                (ks[0], len(ks)) for ks in _group_k(b_rows).values()).items())}}}
            t.items = len(a_rows) + len(b_rows)
        with stage("4_best_post_index", timings, disk_path=folder) as t:
            index = [{"creator_pid": creator, "post_id": pid, "source": where[pid][0], "source_row": where[pid][1]}
                     for creator in sorted(by_creator) for pid in by_creator[creator]
                     if posts[pid]["status"] == "COMPLETED" and pid in where]
            _write_parquet(index, folder / "best_post_index.parquet", pa.schema([
                ("creator_pid", pa.string()), ("post_id", pa.string()), ("source", pa.string()),
                ("source_row", pa.int64())]))
            per = Counter(r["creator_pid"] for r in index)
            metrics["best_post_index"] = {"posts": len(index), "creators": len(per),
                                          "creators_ge_3_posts": sum(v >= 3 for v in per.values()),
                                          "vector_sources": dict(Counter(r["source"] for r in index)),
                                          "vector_files": {"old": hashes[Path(config.vectors_file).name],
                                                           "fallback": hashes[Path(config.fallback_vectors_file).name]}}
            t.items = len(index)
        with stage("5_campaign_texts", timings, disk_path=folder) as t:
            from app.ml.training.content_understanding.taxonomy import load_taxonomy
            from app.schemas.search import SearchDocument

            names = {x["id"]: x["name"] for x in load_taxonomy()["terms"]}
            ann = root / config.annotation_run
            inputs_by_id = {c["campaign_id"]: c for f in sorted(ann.glob("batch_*_input.jsonl")) for c in read_jsonl(f)}
            records = {r["campaign_id"]: r for f in sorted(ann.glob("batch_*_annotations.jsonl")) for r in read_jsonl(f)}
            if set(records) != set(inputs_by_id):
                raise InputError("the annotation run's records and inputs differ")
            encoder = encoder_factory()
            texts, vecs = [], []
            for cid in sorted(records):
                fields = ct.campaign_fields(records[cid], config.min_campaign_confidence)
                text = ct.structured_text(inputs_by_id[cid], fields, names)
                texts.append({"campaign_id": cid, "row": len(vecs), "text": text, **fields})
                doc = SearchDocument(kind="campaign", id=UUID(cid), title="", text=text)
                vecs.append(check_vector(np.asarray(encoder.documents([doc])[0], dtype=np.float32)))
            (folder / "campaign_texts.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in texts))
            np.save(folder / "campaign_text_vectors.npy", np.vstack(vecs).astype(np.float32))
            metrics["campaign_texts"] = {
                "campaigns": len(texts), "encoder": getattr(encoder, "name", None),
                "encoder_revision": getattr(encoder, "revision", None), "recipe": getattr(encoder, "recipe", None),
                "role": "passage", "missing": {d: sum(not x[d] for x in texts) for d in ct.FIELDS},
                "chars_median": sorted(len(x["text"]) for x in texts)[len(texts) // 2]}
            t.items = len(texts)
        with stage("6_spot_check", timings) as t:
            rng = random.Random(config.spot_check_seed)
            chosen = rng.sample(sorted(by_creator), config.spot_check_creators)
            check = []
            for creator in chosen:
                own = [posts[p] for p in by_creator[creator]]
                sub = pr.profile(own, "subcategory")
                fmt: dict[str, float] = defaultdict(float)
                done = [p for p in own if p["status"] == "COMPLETED" and p["values"]["editorial_formats"]]
                for p in done:
                    value, score = p["values"]["editorial_formats"][0]
                    fmt[value] += float(score or 0.0)
                total = sum(fmt.values()) or 1.0
                check.append({
                    "posts": len(own), "completed": sum(p["status"] == "COMPLETED" for p in own),
                    "top_subcategories": [[v, round(s, 3)] for v, s in list((sub or {"shares": {}})["shares"].items())[:3]],
                    "top_formats": [[v, round(w / total, 3)] for v, w in sorted(fmt.items(), key=lambda kv: -kv[1])[:3]],
                    "v1_category_clusters": [[c["category_id"], c["share"]] for c in v1_clusters
                                             if c["creator_pid"] == creator]})
            (folder / "spot_check.json").write_text(json.dumps(check, indent=2) + "\n")
            t.items = len(check)
        files = sorted(p for p in folder.rglob("*") if p.is_file() and p.name not in
                       ("status.json", "timings.json", "metrics.json", "outputs.json", "SHA256SUMS", "manifest.json"))
        (folder / "manifest.json").write_text(json.dumps({
            "kind": "matching_v2_p2", "inputs": hashes, "dates_file_sha256": sha256_file(dates_file),
            "snapshot_date": config.snapshot_date, "files": [str(p.relative_to(folder)) for p in files]}, indent=2) + "\n")
        files.append(folder / "manifest.json")
        (folder / "SHA256SUMS").write_text("".join(f"{sha256_file(p)}  {p.relative_to(folder)}\n" for p in files))
        run_.metrics = metrics
        run_.outputs = files
    return folder
