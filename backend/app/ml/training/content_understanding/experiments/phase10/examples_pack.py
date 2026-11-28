"""Monastery private examples pack (D186): real captions, LOCAL ONLY, never committed.

    python -m app.ml.training.content_understanding.experiments.phase10.examples_pack

Writes data/content_understanding/monastery_private/examples_pack_v1.json (git-ignored):

- `predictions`: ~60 VALIDATION posts, the 50-caption selection of validation_page (chosen to
  include errors) plus 10 posts right on every scored dimension, each with its preprocessing and
  the selected systems' stored results versus gold. Not an accuracy estimate.
- `walkthrough`: ~20 TRAIN posts from the 150 hand-check posts, picked to cover every
  preprocessing step (removed-line rules, link types, hashtag classes, handle masks, the 256 cut),
  each step's output from the stored preprocess_v2 features.

Handles and emails are masked (@user). The test split is never read: only the train and
validation rows of dataset_v1 are loaded, and every post is checked to be train or validation.
"""

import json
from typing import Any

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments.labels import DIMENSIONS
from app.ml.training.content_understanding.experiments.phase3 import DATASET
from app.ml.training.content_understanding.experiments.phase10 import phase_b as PB
from app.ml.training.content_understanding.experiments.phase10 import validation_page as VP

OUT = PB.LOCAL / "monastery_private/examples_pack_v1.json"
HANDCHECK = PB.LOCAL / "handcheck"
SEED = 20261128
N_RIGHT = 10
N_WALK = 20
WALK_PLATFORM = {"YOUTUBE": 12, "INSTAGRAM": 8}
POLICY = ("D186: real training captions may be shown in Monastery (local pack only); test posts "
          "never; predictions come from validation only.")  # fmt: skip


def all_right(pid: str, results: dict[str, dict]) -> bool:
    cells = [results[d][pid]["right"] for d in DIMENSIONS if pid in results.get(d, {})]
    return bool(cells) and all(cells)


def pick_right(posts: pd.DataFrame, results: dict[str, dict], chosen: list[str],
               n: int = N_RIGHT, seed: int = SEED) -> list[str]:  # fmt: skip
    """`n` posts right on every scored dimension, half per platform, public first."""
    rng = np.random.default_rng(seed + 1)
    order = posts.assign(_r=rng.random(len(posts)), _pub=posts.data_provenance != "SYNTHETIC")
    order = order.sort_values(["_pub", "_r"], ascending=[False, True])
    quota = {"INSTAGRAM": n // 2, "YOUTUBE": n - n // 2}
    out: list[str] = []
    for pid, plat in zip(order.post_id, order.platform, strict=True):
        if pid in chosen or quota.get(plat, 0) == 0 or not all_right(pid, results):
            continue
        out.append(pid)
        quota[plat] -= 1
        if len(out) == n:
            break
    return out


def traits(feat: pd.Series, removed: list[dict]) -> set[str]:
    """What a post shows of the preprocessing (one trait per step variant)."""
    t = {f"removed:{r['rule']}" for r in removed}
    t |= {f"link:{x['type']}" for x in PB._list(feat.links)}
    t |= {"link:affiliate_flag"} if feat.affiliate_flag else set()
    for k in ("content", "generic", "disclosure"):
        if len(PB._list(feat[f"hashtags_{k}"])):
            t.add(f"hashtag:{k}")
    if len(PB._list(feat.inline_tags)):
        t.add("hashtag:inline")
    if any(" " in s for s in PB._list(feat.content_tags_segmented)):
        t.add("hashtag:segmented")
    if feat.mention_count:
        t.add("handle_mask")
    if feat.truncated_256:
        t.add("cut_256")
    if len(PB._list(feat.links_section)):
        t.add("links_section")
    if feat.gate_unclear:
        t.add("gate_unclear")
    return t


def pick_walkthrough(cands: pd.DataFrame, trait_sets: dict[str, set[str]],
                     n: int = N_WALK, quota: dict | None = None, seed: int = SEED) -> list[str]:  # fmt: skip
    """Greedy cover of the traits within platform quotas, then seeded fill."""
    rng = np.random.default_rng(seed)
    quota = dict(quota or WALK_PLATFORM)
    order = list(cands.post_id.to_numpy()[rng.permutation(len(cands))])
    plat = dict(zip(cands.post_id, cands.platform, strict=True))
    chosen: list[str] = []
    covered: set[str] = set()
    while len(chosen) < n:
        best, gain = None, 0
        for pid in order:
            if pid in chosen or quota.get(plat[pid], 0) == 0:
                continue
            g = len(trait_sets[pid] - covered)
            if g > gain:
                best, gain = pid, g
        if best is None:
            break
        chosen.append(best)
        covered |= trait_sets[best]
        quota[plat[best]] -= 1
    for pid in order:  # fill: plain posts too
        if len(chosen) >= n:
            break
        if pid not in chosen and quota.get(plat[pid], 0) > 0:
            chosen.append(pid)
            quota[plat[pid]] -= 1
    return chosen


def build() -> dict[str, Any]:
    from app.ml.training.content_understanding.dataset_io import load_dataset
    from app.ml.training.content_understanding.experiments.phase9 import test_run as TR

    rec = TR.locked_record()
    feats = pd.read_parquet(PB.FEATURES / "features_trainval.parquet")
    priv = pd.read_parquet(
        PB.FEATURES / "features_private.parquet", columns=["post_id", "removed_lines"]
    )
    removed = priv.set_index("post_id").removed_lines

    # predictions (validation only)
    val = load_dataset(DATASET, ("validation",))
    frame = val.merge(feats[["post_id"] + [c for c in feats.columns if c not in val.columns]],
                      on="post_id", how="left", validate="one_to_one")  # fmt: skip
    frame = frame.sort_values("post_id").reset_index(drop=True)
    results = {dim: VP.dimension_results(dim, frame, rec) for dim in DIMENSIONS}
    base = frame[
        frame.post_id.isin(results["category"]) & frame.post_id.isin(results["commercial_intent"])
    ]
    picked = VP.pick(base, results)
    right = pick_right(base, results, picked)
    fi = frame.set_index("post_id")
    preds = []
    for pid in picked + right:
        rec_ = VP.post_record(pid, fi.loc[pid], PB._list(removed.get(pid)), results)
        rec_["selection"] = "error_mix" if pid in picked else "all_right"
        rec_["category_gold"] = fi.at[pid, "category"]
        preds.append(rec_)

    # walkthrough (train, hand-check posts)
    key = pd.read_csv(HANDCHECK / "handcheck_v1_key.csv")
    verdict = pd.read_csv(HANDCHECK / "handcheck_v1_filled_2026-11-26.csv")[["post_ref", "verdict"]]
    hc = key.merge(verdict, on="post_ref", how="left")
    train = load_dataset(DATASET, ("train",))
    train = train[train.post_id.isin(hc.post_id)][
        ["post_id", "caption", "platform", "data_provenance", "split"]
    ]
    tf = feats.set_index("post_id")
    tsets = {p: traits(tf.loc[p], PB._list(removed.get(p))) for p in train.post_id}
    walk_ids = pick_walkthrough(train, tsets)
    tr = train.set_index("post_id")
    ref = hc.set_index("post_id")
    walk = []
    for pid in walk_ids:
        steps = PB.walkthrough_steps(tr.at[pid, "caption"], tf.loc[pid], PB._list(removed.get(pid)),
                                     links_masked=False)  # fmt: skip
        walk.append({"id": pid[:8], "handcheck_ref": ref.at[pid, "post_ref"],
                     "handcheck_verdict": ref.at[pid, "verdict"],
                     "platform": tr.at[pid, "platform"].lower(),
                     "provenance": "synthetic" if tr.at[pid, "data_provenance"] == "SYNTHETIC" else "public",
                     "shows": sorted(tsets[pid]), **steps})  # fmt: skip

    splits = feats.set_index("post_id").split
    used = set(picked + right) | set(walk_ids)
    if any(splits.get(p) not in ("train", "validation") for p in used):
        raise SystemExit("a pack post is not train or validation")
    if any(splits.get(p) != "validation" for p in picked + right):
        raise SystemExit("a prediction post is not validation")
    covered = set().union(*(tsets[p] for p in walk_ids)) if walk_ids else set()
    cells = [r["right"] for p in preds for r in p["results"].values() if r]
    counts = {
        "predictions": {
            "posts": len(preds), "error_mix": len(picked), "all_right": len(right),
            "platform": pd.Series([p["platform"] for p in preds]).value_counts().to_dict(),
            "provenance": pd.Series([p["provenance"] for p in preds]).value_counts().to_dict(),
            "cells": len(cells), "wrong_cells": int(sum(not x for x in cells)),
            "posts_all_right": int(sum(all(r["right"] for r in p["results"].values() if r) for p in preds)),
        },
        "walkthrough": {
            "posts": len(walk),
            "platform": pd.Series([w["platform"] for w in walk]).value_counts().to_dict(),
            "from_handcheck": len(walk), "traits_covered": len(covered),
            "traits_available": len(set().union(*tsets.values())),
            "with_removed_lines": sum(bool(w["removed_lines"]) for w in walk),
            "with_links": sum(bool(w["links"]) for w in walk),
            "with_handles_masked": sum(w["handles_masked"] > 0 for w in walk),
            "cut_at_256": sum(bool(w["budget"]["truncated"]) for w in walk),
        },
    }  # fmt: skip
    return {
        "name": "monastery_examples_pack_v1",
        "private": True,
        "policy": POLICY,
        "record_sha256": TR.RECORD_SHA256,
        "notes": [
            "LOCAL ONLY: real captions. Never commit, never upload.",
            "Predictions: validation posts; the error-mix selection targets ~30% wrong cells, plus "
            "10 all-right posts. Not an accuracy estimate.",
            "Wrong = differs from the dataset_v1 annotation (AI-finalised or imported; D147).",
            "Walkthrough: train posts from the 150 hand-check posts (all marked OK).",
        ],
        "counts": counts,
        "traits_missing_from_walkthrough": sorted(set().union(*tsets.values()) - covered),
        "predictions": preds,
        "walkthrough": walk,
    }


def main() -> None:
    pack = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(pack, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8"
    )
    print(json.dumps({"written": str(OUT), **pack["counts"],
                      "traits_missing": pack["traits_missing_from_walkthrough"]}, indent=1, default=int))  # fmt: skip


if __name__ == "__main__":
    main()
