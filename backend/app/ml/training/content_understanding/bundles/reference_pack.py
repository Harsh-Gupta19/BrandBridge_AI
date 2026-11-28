"""Reference pack for the production reproduction check of bundles v1.1 (validation only).

    python -m app.ml.training.content_understanding.bundles.reference_pack --encoder <pinned e5>

Runs this branch's v1.1 loader (bundles/predict.py) over every validation post and stores the
inputs (post id, raw caption, platform, stored hashtags) and every decision: the gate flag; for
category, subcategory, intent, commercial_intent and language the label, abstain, calibrated
confidence and decided_by; for subject_tags and editorial_format the label set. The production
check (`scripts.content_shadow check` on feature/content-models-shadow) compares its runtime
with this pack and must reach 100 %.

Output: <bundles_v1_1>/reference/reference_v1_1_validation.parquet + .json (SHA-256, bundle ids).
It holds REAL captions: it stays local and on the private Drive, never in git. The test file is
never read.
"""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from app.ml.training.content_understanding.bundles.assemble import LOCAL
from app.ml.training.content_understanding.bundles.predict import DIMENSIONS, Pipeline
from app.ml.training.content_understanding.experiments.labels import spec

NAMES = ("output01", "commercial_intent", "language")
PACK = "reference_v1_1_validation.parquet"


def build(encoder: Path, root: Path) -> dict:
    from app.ml.training.content_understanding.dataset_io import load_dataset
    from app.ml.training.content_understanding.experiments.phase3 import DATASET

    pipe = Pipeline.load(*(root / n for n in NAMES), encoder_dir=encoder)
    ds = load_dataset(DATASET, ("validation",)).sort_values("post_id").reset_index(drop=True)
    if set(ds.split) != {"validation"}:
        raise RuntimeError("validation only")
    posts = ds[["post_id", "caption", "platform", "stored_hashtags"]]
    feats, _, dec = pipe.run(posts)
    out = posts.copy()
    out["stored_hashtags"] = [list(h) if h is not None else None for h in posts.stored_hashtags]
    out["gate_unclear"] = feats.gate_unclear.to_numpy(bool)
    for dim in DIMENSIONS:
        labels, r = list(spec(dim).labels), dec[dim]
        if spec(dim).multi:
            out[f"{dim}_labels"] = [[labels[j] for j in np.flatnonzero(row)] for row in r["pred"]]
        else:
            out[f"{dim}_label"] = [labels[k] for k in r["index"]]
            out[f"{dim}_abstain"] = np.asarray(r["abstain"], bool)
            out[f"{dim}_confidence"] = np.asarray(r["confidence"], float)
            out[f"{dim}_decided_by"] = [str(x) for x in r["decided_by"]]
    dst = root / "reference"
    dst.mkdir(exist_ok=True)
    f = dst / PACK
    if f.exists():
        raise FileExistsError(f)
    out.to_parquet(f, index=False)
    meta = {"kind": "content_bundles_v1_1_reference", "split": "validation", "posts": len(out),
            "built_by": "bundles/reference_pack.py (experiment loader bundles/predict.py)",
            "bundle_ids": {n: m["bundle_id"] for n, m in pipe.bundles.items()},
            "sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
            "contains": "post ids, raw validation captions and stored hashtags (private: never in git)"}
    Path(str(f) + ".json").write_text(json.dumps(meta, indent=1) + "\n")
    return meta


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--encoder", type=Path, required=True, help="pinned e5 folder")
    p.add_argument("--bundles", type=Path, default=LOCAL / "bundles_v1_1")
    a = p.parse_args(argv)
    meta = build(a.encoder, a.bundles)
    print(json.dumps({k: meta[k] for k in ("posts", "bundle_ids", "sha256")}, indent=1))


if __name__ == "__main__":
    main()
