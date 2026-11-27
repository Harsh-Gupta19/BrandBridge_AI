"""Phase 9 test references (D166): B0 and Z per dimension, fixed before the test run.

    python -m app.ml.training.content_understanding.experiments.phase9.references

Writes config/phase9_test_references_v1.json: per dimension the best seed-13 Phase 3 B0 and Z
variant (validation), B0 tags / formats at the fixed 0.5 threshold (as in Phase 3), Z tags /
formats with per-label thresholds fitted on all of validation (Phase 3's rule, applied to the
stored validation scores). References only — never selection candidates. Validation only.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments import thresholds as T
from app.ml.training.content_understanding.experiments.labels import DIMENSIONS, spec
from app.ml.training.content_understanding.experiments.leaderboard import load_scores
from app.ml.training.content_understanding.experiments.phase3 import RUNS
from app.ml.training.content_understanding.experiments.runs import INDEX

CONFIG = Path(__file__).resolve().parents[2] / "config" / "phase9_test_references_v1.json"


def build() -> dict:
    from app.ml.training.content_understanding.experiments.phase5.run import load_data, val_frame

    idx = pd.read_parquet(RUNS / INDEX)
    g = idx[
        (idx.phase == "p3")
        & idx.approach.isin(["B0", "Z"])
        & (idx.status == "done")
        & (idx.seed == 13)
    ]
    data = load_data()
    out: dict = {"version": "phase9_test_references_v1", "dimensions": {}}
    for dim in DIMENSIONS:
        s = spec(dim)
        out["dimensions"][dim] = {}
        for ap_ in ("B0", "Z"):
            h = g[(g.approach == ap_) & (g.dimension == dim)]
            r = h.loc[h.primary_value.astype(float).idxmax()]
            ref = {
                "run_id": r.run_id,
                "variant": r.variant,
                "validation_primary": float(r.primary_value),
            }
            if s.multi:
                if ap_ == "B0":
                    ref["threshold"] = 0.5
                else:
                    val = val_frame(data, dim)
                    scores, _ = load_scores(r.run_id, val, s)
                    thr = T.fit(s.gold(val), scores, val.sample_weight.to_numpy(float))
                    ref["thresholds_fitted_on_all_validation"] = np.round(
                        np.asarray(thr, float), 6
                    ).tolist()
            out["dimensions"][dim][ap_] = ref
    return out


def main() -> None:
    CONFIG.write_text(json.dumps(build(), indent=1) + "\n")
    print(json.dumps({"written": str(CONFIG)}))


if __name__ == "__main__":
    main()
