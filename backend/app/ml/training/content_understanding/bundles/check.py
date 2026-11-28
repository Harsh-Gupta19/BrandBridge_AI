"""Checks of the bundles + loader on this machine (validation only; the test file is never read).

    python -m app.ml.training.content_understanding.bundles.check validation --encoder <pinned e5>
    python -m app.ml.training.content_understanding.bundles.check latency --encoder <pinned e5>

validation: every validation post from its RAW caption through the loader, compared per dimension
with the stored Phase 9 predictions of the selected system (runs_p9): raw-score max |Δ| and
argmax agreement on the scored rows, then final labels / abstain / calibrated confidence against
the same record decisions applied to the stored scores (and, for single-label dimensions, against
phase10.validation_page's independent implementation).
latency: load time, warm per-caption time (one caption at a time) and peak RAM (RSS) of a
process that only loads the bundles and predicts captions.
Writes aggregates to data/content_understanding/bundles_v1/check_<mode>.json (local).
"""

import argparse
import json
import resource
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.bundles.assemble import BUNDLES, LOCAL
from app.ml.training.content_understanding.bundles.predict import DIMENSIONS, Pipeline, is_s2
from app.ml.training.content_understanding.experiments.labels import spec

OUT = LOCAL / "bundles_v1"
RUNS = LOCAL / "runs_p9_copy"


def peak_rss_mb() -> float:
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(
        r / 1e6 if sys.platform == "darwin" else r / 1e3, 1
    )  # bytes on macOS, KiB on Linux


def load(encoder: Path, root: Path = OUT) -> Pipeline:
    return Pipeline.load(*(root / n for n in BUNDLES), encoder_dir=encoder)


def stored_scores(dim: str, post_ids) -> np.ndarray:
    from app.ml.training.content_understanding.experiments.phase9 import test_run as TR

    rec = TR.locked_record()
    sel = rec["selection"][TR.SELECTION]["final"][dim]["system"]
    run = next(x for x in rec["systems"][dim] if x["name"] == sel)["run_id"]
    f = RUNS / run / "predictions_val.parquet"
    f = f if f.exists() else RUNS / run / f"predictions_val_{dim}.parquet"
    df = pd.read_parquet(f).set_index("post_id")
    return df.loc[list(post_ids)][list(spec(dim).labels)].to_numpy(np.float64)


def s2_reference(post_ids, c1_reference: Path | None) -> tuple[np.ndarray, int]:
    """Subcategory scores the S2 category is checked against: the stored Phase 9 C1 scores, and
    for posts without them (no gold subcategory) the unmerged v1 C1 scores (check_v1_1 merged)."""
    from app.ml.training.content_understanding.experiments.phase9 import test_run as TR

    rec = TR.locked_record()
    sel = rec["selection"][TR.SELECTION]["final"]["subcategory"]["system"]
    run = next(x for x in rec["systems"]["subcategory"] if x["name"] == sel)["run_id"]
    f = RUNS / run / "predictions_val.parquet"
    f = f if f.exists() else RUNS / run / "predictions_val_subcategory.parquet"
    labels = list(spec("subcategory").labels)
    stored = pd.read_parquet(f).set_index("post_id")[labels]
    ids = list(post_ids)
    missing = [i for i in ids if i not in stored.index]
    if missing:
        if c1_reference is None:
            raise RuntimeError(f"{len(missing)} posts have no stored subcategory scores")
        extra = pd.read_parquet(c1_reference).set_index("post_id")[labels].loc[missing]
        stored = pd.concat([stored, extra])
    return stored.loc[ids].to_numpy(np.float64), len(missing)


def validation(encoder: Path, root: Path = OUT, c1_reference: Path | None = None) -> dict:
    from app.ml.training.content_understanding.dataset_io import load_dataset
    from app.ml.training.content_understanding.experiments.phase3 import DATASET
    from app.ml.training.content_understanding.experiments.phase10 import validation_page as VP

    pipe = load(encoder, root)
    ds = load_dataset(DATASET, ("validation",)).sort_values("post_id").reset_index(drop=True)
    posts = ds[["post_id", "caption", "platform", "stored_hashtags"]]
    t1 = time.time()
    feats = pipe.preprocess(posts)
    t_pre = time.time() - t1
    stored_feats = pd.read_parquet(LOCAL / "features/preprocess_v2/features_trainval.parquet",
                                   columns=["post_id", "input_hash_256"]).set_index("post_id")  # fmt: skip
    same_input = float(
        np.mean(
            feats.input_hash_256.to_numpy()
            == stored_feats.loc[feats.post_id, "input_hash_256"].to_numpy()
        )
    )
    t1 = time.time()
    raw = pipe.raw_scores(feats)
    t_models = time.time() - t1

    # reference: the same record decisions on the stored scores
    from app.ml.training.content_understanding.experiments.phase9 import test_run as TR

    rec = TR.locked_record()
    frame = ds.merge(pd.read_parquet(LOCAL / "features/preprocess_v2/features_trainval.parquet"),
                     on="post_id", how="left", suffixes=("", "_f"))  # fmt: skip
    report: dict = {"posts": len(ds), "same_model_input_256": same_input, "dimensions": {}}
    pos = pd.Series(np.arange(len(feats)), index=feats.post_id)
    for dim in DIMENSIONS:
        s = spec(dim)
        m = s.mask(ds)
        ids = ds.post_id[m]
        rows = pos[ids].to_numpy()
        s2 = is_s2(pipe.decisions[dim])
        if s2:  # category from the subcategory (D199): compared on the subcategory distribution
            ref_raw, from_unmerged = s2_reference(ids, c1_reference)
            ours = raw["subcategory"][rows]
        else:
            ref_raw, from_unmerged = stored_scores(dim, ids), 0
            ours = raw[dim][rows]
        sub = feats.iloc[rows].reset_index(drop=True)
        ref_dec = pipe.decide_one(dim, sub, ref_raw)
        our_dec = pipe.decide_one(dim, sub, ours)
        r = {"posts": int(m.sum()), "component": pipe.decisions[dim]["component"],
             "raw_max_abs_diff": float(np.abs(ours - ref_raw).max()),
             "raw_argmax_agreement": float(np.mean(ours.argmax(1) == ref_raw.argmax(1)))}  # fmt: skip
        if s.multi:
            same = (our_dec["pred"] == ref_dec["pred"]).all(1)
            r.update(final_label_sets_match=float(same.mean()), posts_differing=int((~same).sum()))
        else:
            r.update(final_label_match=float(np.mean(our_dec["index"] == ref_dec["index"])),
                     abstain_match=float(np.mean(our_dec["abstain"] == ref_dec["abstain"])),
                     confidence_max_abs_diff=float(np.abs(our_dec["confidence"] - ref_dec["confidence"]).max()),
                     decided_by_rule=int((our_dec["decided_by"] == "RULE").sum()))  # fmt: skip
            if s2:
                r["reference"] = ("S2 on the stored C1 subcategory scores; posts without them: "
                                  "the unmerged v1 C1")
                r["reference_posts_from_unmerged_c1"] = from_unmerged
            else:
                vp = VP.dimension_results(dim, frame.sort_values("post_id").reset_index(drop=True), rec)
                labels = list(s.labels)
                vp_pred = np.array([labels.index(vp[p]["predicted"]) for p in ids])
                r["reference_vs_validation_page"] = float(np.mean(vp_pred == ref_dec["index"]))
        report["dimensions"][dim] = r
    report["gate_unclear_posts"] = int(feats.gate_unclear.sum())
    report["seconds"] = {"preprocess": round(t_pre, 1), "models_batched": round(t_models, 1),
                         "per_post_ms_batched": round(1000 * (t_pre + t_models) / len(ds), 1)}  # fmt: skip
    report["peak_rss_mb"] = peak_rss_mb()
    return report


def latency(encoder: Path, n: int = 100, root: Path = OUT) -> dict:
    from app.ml.training.content_understanding.dataset_io import load_dataset
    from app.ml.training.content_understanding.experiments.phase3 import DATASET

    rss0 = peak_rss_mb()
    t0 = time.time()
    pipe = load(encoder, root)
    t_load = time.time() - t0
    rss_loaded = peak_rss_mb()
    ds = load_dataset(DATASET, ("validation",)).sample(n + 5, random_state=13)
    rows = list(ds.itertuples(index=False))
    for r in rows[:5]:  # warm-up
        pipe.predict(r.caption, platform=r.platform, stored_hashtags=r.stored_hashtags)
    times = []
    for r in rows[5:]:
        t = time.perf_counter()
        pipe.predict(r.caption, platform=r.platform, stored_hashtags=r.stored_hashtags)
        times.append(1000 * (time.perf_counter() - t))
    return {"captions": n, "load_seconds": round(t_load, 1),
            "ms_per_caption": {"median": round(float(np.median(times)), 1), "p90": round(float(np.percentile(times, 90)), 1),
                               "mean": round(float(np.mean(times)), 1)},
            "peak_rss_mb": {"before_load": rss0, "after_load": rss_loaded, "after_predicting": peak_rss_mb()},
            "threads": __import__("torch").get_num_threads()}  # fmt: skip


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["validation", "latency"])
    p.add_argument("--encoder", type=Path, required=True)
    p.add_argument("--bundles", type=Path, default=OUT)
    a = p.parse_args(argv)
    res = (
        validation(a.encoder, a.bundles)
        if a.mode == "validation"
        else latency(a.encoder, root=a.bundles)
    )
    a.bundles.mkdir(parents=True, exist_ok=True)
    (a.bundles / f"check_{a.mode}.json").write_text(json.dumps(res, indent=1, default=float) + "\n")
    print(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    main()
