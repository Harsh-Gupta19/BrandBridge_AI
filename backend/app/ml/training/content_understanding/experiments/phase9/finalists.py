"""Phase 9 finalists (D166): what the one-platform refit fits, from the local run indexes.

    python -m app.ml.training.content_understanding.experiments.phase9.finalists

Writes config/phase9_finalists_v1.json (committed): per dimension the best seed-13 Phase 3 A, B
and B+ trial (approach, variant, params); the Phase 5 char n-gram language model's params; the
kept rules; the C1 runs (deployed seed 13 + seeds 14 / 15) and its bundle; references.
"""

import hashlib
import json
from pathlib import Path

import pandas as pd

from app.ml.training.content_understanding.experiments.labels import DIMENSIONS
from app.ml.training.content_understanding.experiments.phase3 import RUNS
from app.ml.training.content_understanding.experiments.phase5 import rules as R
from app.ml.training.content_understanding.experiments.phase5.language import LEXICON_SHA
from app.ml.training.content_understanding.experiments.runs import INDEX

CONFIG = Path(__file__).resolve().parents[2] / "config" / "phase9_finalists_v1.json"
C1_SEEDS = {
    13: "20261127_p4_C_C1_multitask_s13_6965d8b6",
    14: "20261127_p4_C-seed_C1_multitask_s14_77e93e41",
    15: "20261127_p4_C-seed_C1_multitask_s15_3af5839b",
}
C1_BUNDLE = "runs_p4/bundles/20261127_p4_C_C1_multitask_s13_6965d8b6"


def best(idx: pd.DataFrame, phase: str, approach: str, dim: str, variant: str | None = None):
    g = idx[(idx.phase == phase) & (idx.approach == approach) & (idx.status == "done")
            & (idx.dimension == dim) & (idx.seed == 13)]  # fmt: skip
    if variant:
        g = g[g.variant == variant]
    r = g.loc[g.primary_value.astype(float).idxmax()]
    return {"run_id": r.run_id, "approach": approach, "variant": r.variant,
            "params": json.loads(r.params), "validation_primary": float(r.primary_value)}  # fmt: skip


def build() -> dict:
    idx = pd.read_parquet(RUNS / INDEX)
    com = R.load_rules(R.COMMERCIAL_RULES)
    lang = R.load_rules(R.LANGUAGE_RULES)
    return {
        "version": "phase9_finalists_v1",
        "dimensions": {
            dim: {fam: best(idx, "p3", fam, dim) for fam in ("A", "B", "B+")} for dim in DIMENSIONS
        },
        "language_model": best(idx, "p5", "L", "language", "char_lr"),
        "rules": {
            "commercial": {
                "file": R.COMMERCIAL_RULES.name,
                "sha256": com.sha256,
                "kept": ["C1_disclosure"],
            },
            "language": {
                "file": R.LANGUAGE_RULES.name,
                "sha256": lang.sha256,
                "kept": ["L_other_indic"],
            },
            "mode": "M4 hybrid: model, overridden where a kept rule fires",
        },
        "romanised_hindi_sha256": LEXICON_SHA.read_text().split()[0],
        "c1": {
            "seeds": {str(k): v for k, v in C1_SEEDS.items()},
            "deployed_seed": 13,
            "bundle": C1_BUNDLE,
            "heads": "all but language (C has no language head)",
        },  # fmt: skip
        "references": ["B0", "Z", "production today (possible overlap)", "C1 3-seed mean ± SD"],
    }


def main() -> None:
    cfg = build()
    raw = json.dumps(cfg, indent=1, sort_keys=False) + "\n"
    CONFIG.write_text(raw)
    print(json.dumps({"written": str(CONFIG), "sha256": hashlib.sha256(raw.encode()).hexdigest()}))


if __name__ == "__main__":
    main()
