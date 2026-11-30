"""same_predictions: what the content worker stores for flow B's new creators is unchanged (P14).

    cd backend
    DATABASE_URL=<flow clone> .venv/Scripts/python ../hpc/t5/checks/same_predictions.py dump \
        --out <run.parquet>
    .venv/Scripts/python ../hpc/t5/checks/same_predictions.py compare --ref <a.parquet> \
        --new <b.parquet> [--tamper] [--report out.json]

dump reads (READ ONLY) the flow's new creators (display name "T5 Creator ..."; each run gives
them new ids, so rows are keyed by display name and the post's index, the last 4 characters of
its external id):
  POST/<output>   every current prediction: status, label, sublabel, label_score, result (canonical
                  JSON sha256), error_code, decided_by, rule_name, taxonomy and model version,
                  input_hash                                                           exact
  SUMMARY         creator_profiles.content_analysis, content_topics, content_formats (canonical
                  JSON, timestamps and run ids removed): the summary and the run request's outcome
  CLUSTER/<label> current content clusters: share, item count, category ids, label source, model
                  version, encoder revision, mean confidence, top tags, engagement, exemplar posts
                  (as post indexes), and the centroid vector
  SEARCH          the creator's current search representation: version, revision, and the vector
compare checks every DISCRETE field exactly: statuses, labels, sublabels, errors, rules, model
and taxonomy versions, input hashes, the summary and results with every float replaced (their
structure, labels and order; the summary's topic lists in a canonical order, its input_digest of
post ids left out), cluster labels and member posts. The creator's SEARCH VECTOR must be
bit-identical. FLOAT values (prediction scores, the floats inside results and the summary,
cluster shares) are GATED at max(1e-6, 2 x the baseline's own old-vs-old max abs diff), read from
--noise-report (decision 2026-11-30, hpc/t5/WORKING_RULES.md): the baseline path itself is not
bit-reproducible for a newly created creator, because the content worker reads a creator's posts
ordered by their random row ids (content_worker_repo.py items_with_platform), so batch
composition, and with it the last float bits, change from run to run (P14_worker.md section 2).
Cluster centroids are reported (cosine). --tamper changes one prediction label; --tamper-float
DELTA moves one prediction float (the deliberate-fail demos). Texts never leave the database:
JSON is stored as sha256.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (  # noqa: E402
    Spec,
    compare_frames,
    git_sha,
    guarded_url,
    read_only_url,
    sha256_text,
)

SPEC = Spec(name="same_predictions", keys=("creator", "item", "kind"), floats=(), tol=0.0,
            gates="P14 (worker freshness: warm worker, lazy imports)",
            meta={"ignore": ("vec", "revision", "version", "floats", "skeleton")})
# The SEARCH row's label is its representation_version (a hash of the search text, which holds
# the tie-ordered topics and the caption sample): reported with the vector, not gated.


# Keys that hash or name the new rows' random ids (not results): input_digest is a sha256 over
# the creator's post ids (app/ml/content/signals.py summary input).
ROW_ID_KEYS = {"run_id", "computed", "id", "input_digest"}
# Lists whose order breaks ties by post order (random row ids); compared in a canonical order.
TIE_ORDER_KEYS = {"topics", "suggested_topics"}


TIED = "<tied at the cutoff>"


def _cutoff_ties(value: dict) -> dict:
    """A summary's topics are Counter.most_common(limit) (app/ml/content/signals.py): among
    topics with equal counts, which ones make the cut follows the posts' (random) row-id order.
    Topics strictly above the cutoff share stay exact; those at the cutoff are compared by share
    and number only. suggested_topics: a label at the cutoff becomes TIED."""
    topics = value.get("topics")
    if not (isinstance(topics, list) and topics
            and all(isinstance(t, dict) and isinstance(t.get("share"), (int, float))
                    for t in topics)):
        return value
    cutoff = min(t["share"] for t in topics)
    above = {t.get("label") for t in topics if t["share"] > cutoff}
    out = dict(value)
    out["topics"] = ([t for t in topics if t["share"] > cutoff]
                     + [{"label": TIED, "share": cutoff}] * sum(t["share"] == cutoff
                                                                  for t in topics))
    if isinstance(value.get("suggested_topics"), list):
        out["suggested_topics"] = [x if x in above else TIED for x in value["suggested_topics"]]
    return out


def _strip(value, key: str | None = None):
    """Canonical JSON without timestamps (keys ending in _at), row-id hashes and run ids; the
    tie-ordered topic lists in a canonical order, with the topics tied at the cutoff masked."""
    if isinstance(value, dict):
        value = _cutoff_ties(value)
        return {k: _strip(v, k) for k, v in sorted(value.items())
                if not k.endswith("_at") and k not in ROW_ID_KEYS}
    if isinstance(value, list):
        items = [_strip(v) for v in value]
        if key in TIE_ORDER_KEYS:
            items.sort(key=lambda v: json.dumps(v, sort_keys=True, default=str))
        return items
    return value


def _sha(value) -> str:
    return sha256_text(json.dumps(_strip(value), sort_keys=True, default=str))


def split_floats(value):
    """(the value with every float replaced by "<float>", the floats in traversal order)."""
    floats: list[float] = []

    def walk(v):
        if isinstance(v, bool) or v is None:
            return v
        if isinstance(v, float):
            floats.append(v)
            return "<float>"
        if isinstance(v, dict):
            return {k: walk(x) for k, x in sorted(v.items())}
        if isinstance(v, list):
            return [walk(x) for x in v]
        return v

    return walk(_strip(value)), floats


def _discrete(value) -> tuple[str, str]:
    skeleton, floats = split_floats(value)
    return (sha256_text(json.dumps(skeleton, sort_keys=True, default=str)),
            json.dumps(floats))


def rows(url: str) -> list[dict]:
    import psycopg

    plain = read_only_url(url).replace("postgresql+psycopg://", "postgresql://", 1)
    out: list[dict] = []
    with psycopg.connect(plain) as conn:
        creators = dict(conn.execute(
            "SELECT id, display_name FROM creator_profiles WHERE display_name LIKE 'T5 Creator%'"
        ).fetchall())
        if not creators:
            return out
        ids = list(creators)
        post_key = {r[0]: r[1][-4:] for r in conn.execute(
            "SELECT id, external_content_id FROM creator_content_items WHERE creator_id = ANY(%s)",
            (ids,))}
        for r in conn.execute("""
                SELECT creator_id, content_item_id, output_type, status, label, sublabel,
                       label_score, result, error_code, decided_by, rule_name, taxonomy_version,
                       model_version_id::text, input_hash
                FROM content_item_predictions WHERE is_current AND creator_id = ANY(%s)""",
                              (ids,)):
            result_sha, result_floats = _discrete(r[7])
            out.append({"creator": creators[r[0]], "item": post_key.get(r[1], "?"),
                        "kind": f"POST/{r[2]}", "status": r[3], "label": r[4], "sublabel": r[5],
                        "floats": json.dumps([None if r[6] is None else float(r[6]),
                                              *json.loads(result_floats)]),
                        "result_sha": result_sha, "error_code": r[8], "decided_by": r[9],
                        "rule_name": r[10], "taxonomy": r[11], "model_version": r[12],
                        "input_hash": r[13], "vec": None, "revision": None, "version": None})
        for r in conn.execute("""
                SELECT id, content_analysis, content_topics, content_formats
                FROM creator_profiles WHERE id = ANY(%s)""", (ids,)):
            sha, floats = _discrete({"analysis": r[1], "topics": r[2], "formats": r[3]})
            skeleton = split_floats({"analysis": r[1], "topics": r[2], "formats": r[3]})[0]
            out.append({"creator": creators[r[0]], "item": "*", "kind": "SUMMARY",
                        "result_sha": sha, "floats": floats,
                        # local diagnostics only (the parquet is not committed): which part differs
                        "skeleton": json.dumps(skeleton, sort_keys=True, default=str),
                        "vec": None, "revision": None, "version": None})
        for r in conn.execute("""
                SELECT creator_id, label, share, item_count, category_id, subcategory_id,
                       label_source, model_version_id::text, encoder_revision, mean_confidence,
                       top_tag_ids, engagement, exemplar_item_ids, embedding::text
                FROM creator_content_clusters WHERE is_current AND creator_id = ANY(%s)""",
                              (ids,)):
            exemplars = [post_key.get(__import__("uuid").UUID(str(x)), "?") for x in (r[12] or [])]
            sha, floats = _discrete({"tags": r[10], "engagement": r[11],
                                     "exemplars": exemplars})
            out.append({"creator": creators[r[0]], "item": r[1], "kind": "CLUSTER",
                        "floats": json.dumps([None if r[2] is None else float(r[2]),
                                              None if r[9] is None else float(r[9]),
                                              *json.loads(floats)]),
                        "status": str(r[3]), "label": r[4], "sublabel": r[5],
                        "decided_by": r[6], "model_version": r[7], "result_sha": sha,
                        "vec": r[13], "revision": r[8], "version": r[1]})
        for r in conn.execute("""
                SELECT creator_id, representation_version, encoder_revision,
                       overall_embedding::text
                FROM creator_representations
                WHERE is_current AND embedding_role = 'passage' AND creator_id = ANY(%s)""",
                              (ids,)):
            out.append({"creator": creators[r[0]], "item": "*", "kind": "SEARCH",
                        "vec": r[3], "revision": r[2], "version": r[1]})
    return out


def frame(url: str):
    import pandas as pd

    df = pd.DataFrame(rows(guarded_url(url)))
    first = ["creator", "item", "kind", "label"]
    df = df[first + [c for c in df.columns if c not in first]]
    return df.sort_values(["kind", "creator", "item"]).reset_index(drop=True)


def vectors(old, new, kind: str, exact: bool) -> dict:
    """same_vectors.compare over the rows of one kind (SEARCH: gated, bit-identical; CLUSTER:
    centroids from Output01 embeddings, reported)."""
    import numpy as np
    from same_vectors import compare

    def as_map(df):
        return {(r.kind, f"{r.creator}|{r.item}"): (np.array(json.loads(r.vec), dtype=np.float32),
                                                   r.revision, r.version)
                for r in df.itertuples() if isinstance(r.vec, str) and r.kind == kind}

    a, b = as_map(old), as_map(new)
    v = compare(a, b)
    v.pop("examples", None)
    if not a and not b:  # no vectors of this kind on either side (e.g. no clusters)
        v["ok"] = True
    v["exact_required"] = exact
    if exact and v["bit_identical"] != v["compared"]:
        v["ok"] = False
    return v


def _rebuild(skeleton, values: list):
    """The JSON a skeleton was made from: each "<float>" back from the floats, in order."""
    it = iter(values)

    def walk(v):
        if v == "<float>":
            return next(it)
        if isinstance(v, dict):
            return {k: walk(x) for k, x in sorted(v.items())}
        if isinstance(v, list):
            return [walk(x) for x in v]
        return v

    return walk(skeleton)


def resummarise(df):
    """SUMMARY rows dumped with their skeleton: hash and floats again under the current rules
    (e.g. topics tied at the cutoff), so older dumps compare like new ones."""
    if "skeleton" not in df:
        return df
    df = df.copy()
    for i in df.index[(df["kind"] == "SUMMARY") & df["skeleton"].notna()]:
        obj = _rebuild(json.loads(df.at[i, "skeleton"]), json.loads(df.at[i, "floats"]))
        sha, floats_ = _discrete(obj)
        df.at[i, "result_sha"], df.at[i, "floats"] = sha, floats_
        df.at[i, "skeleton"] = json.dumps(split_floats(obj)[0], sort_keys=True, default=str)
    return df


def summary_paths(old, new) -> dict:
    """For SUMMARY rows that differ: the JSON paths that differ (names only, no values)."""
    if "skeleton" not in old or "skeleton" not in new:
        return {}
    a = {r.creator: r.skeleton for r in old.itertuples()
         if r.kind == "SUMMARY" and isinstance(r.skeleton, str)}
    out: dict = {}
    for r in new.itertuples():
        if r.kind != "SUMMARY" or not isinstance(r.skeleton, str) or r.creator not in a:
            continue
        paths: list[str] = []

        def walk(x, y, path, acc):
            if isinstance(x, dict) and isinstance(y, dict):
                for k in sorted(set(x) | set(y)):
                    walk(x.get(k), y.get(k), f"{path}.{k}", acc)
            elif isinstance(x, list) and isinstance(y, list) and len(x) == len(y):
                for i, (p, q) in enumerate(zip(x, y, strict=True)):
                    walk(p, q, f"{path}[{i}]", acc)
            elif x != y:
                acc.append(path)

        walk(json.loads(a[r.creator]), json.loads(r.skeleton), "", paths)
        if paths:
            out[r.creator] = paths[:20]
    return out


FLOAT_FLOOR = 1e-6
NOISE_REPORT = Path(__file__).resolve().parents[1] / "reports" / "data" / \
    "p14_same_predictions_old_vs_old.json"


def float_tolerance(noise_report: Path | None) -> tuple[float, float | None]:
    """The float gate (decision 2026-11-30): max(1e-6, 2 x the baseline's own old-vs-old max
    abs diff), read from that comparison's report; 1e-6 when the report is missing."""
    noise = None
    if noise_report is not None and noise_report.exists():
        noise = json.loads(noise_report.read_text(encoding="utf-8"))["floats"]["max_abs_diff"]
    return max(FLOAT_FLOOR, 2 * noise if noise is not None else 0.0), noise


def floats(old, new) -> dict:
    """Largest |difference| between the float values of matching rows."""
    a = {(r.creator, r.item, r.kind): r.floats for r in old.itertuples()
         if isinstance(getattr(r, "floats", None), str)}
    worst, rows_diff, values, shape = 0.0, 0, 0, 0
    for r in new.itertuples():
        key = (r.creator, r.item, r.kind)
        if key not in a or not isinstance(getattr(r, "floats", None), str):
            continue
        x, y = json.loads(a[key]), json.loads(r.floats)
        if len(x) != len(y):
            shape += 1
            continue
        d = [abs(p - q) for p, q in zip(x, y, strict=True) if p is not None and q is not None]
        values += len(d)
        if any(d):
            rows_diff += 1
            worst = max(worst, max(d))
    return {"rows_with_float_differences": rows_diff, "float_values_compared": values,
            "max_abs_diff": worst, "float_count_mismatch": shape}


def main(argv=None) -> int:
    import pyarrow as pa
    import pyarrow.parquet as pq

    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["dump", "compare"])
    p.add_argument("--out", type=Path)
    p.add_argument("--ref", type=Path)
    p.add_argument("--new", type=Path)
    p.add_argument("--tamper", action="store_true", help="change one prediction label")
    p.add_argument("--tamper-float", type=float, default=None,
                   help="add this to one prediction's first float (e.g. 1e-4)")
    p.add_argument("--noise-report", type=Path, default=NOISE_REPORT,
                   help="the baseline's old-vs-old report: the float gate is max(1e-6, 2x its "
                        "max abs diff)")
    p.add_argument("--report", type=Path)
    a = p.parse_args(argv)
    if a.command == "dump":
        df = frame(None)
        a.out.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_pandas(df, preserve_index=False), a.out)
        counts = df["kind"].str.split("/").str[0].value_counts().to_dict()
        print(json.dumps({"dump": str(a.out), "rows": len(df), "by_kind": counts}))
        return 0
    old, new = pq.read_table(a.ref).to_pandas(), pq.read_table(a.new).to_pandas()
    old, new = resummarise(old), resummarise(new)
    tampered = None
    if a.tamper:
        i = new.index[new["kind"].str.startswith("POST/")][0]
        new.loc[i, "label"] = f"{new.loc[i, 'label']}#tampered"
        tampered = {"row": int(i), "column": "label"}
    if a.tamper_float is not None:
        i = next(k for k in new.index[new["kind"].str.startswith("POST/")]
                 if any(v is not None for v in json.loads(new.at[k, "floats"])))
        vals = json.loads(new.at[i, "floats"])
        j = next(n for n, v in enumerate(vals) if v is not None)
        vals[j] += a.tamper_float
        new.at[i, "floats"] = json.dumps(vals)
        tampered = {"row": int(i), "column": "floats", "delta": a.tamper_float}
    result = compare_frames(old, new, SPEC)
    result["search_vectors"] = vectors(old, new, "SEARCH", exact=True)
    result["cluster_vectors"] = vectors(old, new, "CLUSTER", exact=False)
    result["floats"] = floats(old, new)
    tol, noise = float_tolerance(a.noise_report)
    result["floats"].update(gated=True, tolerance=tol, baseline_noise=noise,
                            ok=result["floats"]["max_abs_diff"] <= tol + 1e-15)
    result["summary_paths"] = summary_paths(old, new)
    result["ok"] = bool(result["ok"] and result["search_vectors"]["ok"]
                        and result["floats"]["ok"]
                        and not result["floats"]["float_count_mismatch"])
    result.update(check="same_predictions", ref=str(a.ref), new=str(a.new), tampered=tampered,
                  rows_by_kind={k: int(v) for k, v in
                                new["kind"].str.split("/").str[0].value_counts().items()},
                  git_sha=git_sha())
    text = json.dumps(result, indent=2, default=str)
    if a.report:
        a.report.parent.mkdir(parents=True, exist_ok=True)
        a.report.write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"same_predictions: {'PASS' if result['ok'] else 'FAIL'}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
