"""The synthetic examples (D105) predicted by the SELECTED systems (D196), for snapshot v11.

    python -m app.ml.training.content_understanding.experiments.phase10.synthetic_predictions \
        --encoder <pinned e5 folder> [--bundles ../data/content_understanding/bundles_v1]

Snapshots v1-v10 carry the synthetic examples with the predictions stored in v1 (Phase 3
systems). This reruns the same captions offline through the committed bundles' loader (D189:
preprocess_v2 → A / C1 → kept rules → temperature → τ) and keeps, for every dimension that has
a gold label, the final label, its calibrated confidence, abstain and decided_by. Writes
data/content_understanding/phase10/synthetic_predictions.json; snapshot v11 uses it.
"""

import argparse
import json
from pathlib import Path

import pandas as pd

from app.ml.training.content_understanding.experiments.labels import spec
from app.ml.training.content_understanding.experiments.phase10 import phase_b as PB

OUT = PB.CACHE / "synthetic_predictions.json"
SOURCE = PB.DOCS / "monastery_snapshot_v1.json"
PREDICTED_BY = "selected systems (record v1) through the bundles' loader (D189, D196)"


def predicted(examples: list[dict], dec: dict[str, dict]) -> list[dict]:
    """Per example: the selected systems' decision for each dimension that has a gold label."""
    out = []
    for i, ex in enumerate(examples):
        pred = {}
        for dim in ex["gold"]:
            d = dec[dim]
            labels = list(spec(dim).labels)
            if spec(dim).multi:
                pred[dim] = {"system": d["component"],
                             "labels": [labels[j] for j in d["pred"][i].nonzero()[0]],
                             "decided_by": "MODEL"}  # fmt: skip
                continue
            pred[dim] = {
                "system": d["component"],
                "label": labels[int(d["index"][i])],
                "confidence": round(float(d["confidence"][i]), 4),
                "abstain": bool(d["abstain"][i]),
                "decided_by": str(d["decided_by"][i]),
            }
        out.append({"ref": ex["ref"], "predicted": pred})
    return out


def main(argv=None) -> None:
    from app.ml.training.content_understanding.bundles.check import load

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--encoder", type=Path, required=True)
    p.add_argument("--bundles", type=Path, default=PB.LOCAL / "bundles_v1")
    a = p.parse_args(argv)
    examples = json.loads(SOURCE.read_text())["examples"]
    pipe = load(a.encoder, a.bundles)
    posts = pd.DataFrame([{"post_id": e["ref"], "caption": e["text"], "platform": e["platform"],
                           "stored_hashtags": None} for e in examples])  # fmt: skip
    _, _, dec = pipe.run(posts)
    for d in dec:
        dec[d]["component"] = pipe.decisions[d]["component"]
    res = {"predicted_by": PREDICTED_BY, "examples": predicted(examples, dec)}
    PB.CACHE.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps(res, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
