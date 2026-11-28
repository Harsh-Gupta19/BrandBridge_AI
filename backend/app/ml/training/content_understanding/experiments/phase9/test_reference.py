"""Phase 9 one-time test run, LOCAL part: "production today (possible overlap)" on test (D166).

    python -m app.ml.training.content_understanding.experiments.phase9.test_reference \
        --runs-test <local copy of Drive runs_test> \
        --output01-bundle ... --output01-encoder ... --output02-bundle ... --output02-python ... \
        --output03-bundle ... --output03-python ...

Runs after the Colab part (test_run.py) has written TEST_RUN_DONE.json, locked to the same
selection record. Output01/02/03 unchanged (prod_reference.py), on all test posts; their models
may have seen some of these posts in training, so the scores may be optimistic — a reference,
never a candidate. Also: paired differences chosen system − production on the same test posts
(2,000 creator resamples). Markers in data/content_understanding/runs_test_reference/
(REF_STARTED.json, REF_DONE.json); it runs once. Scores stay local; metrics are aggregates.
"""

import argparse
import hashlib
import json
import pickle
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from app.ml.training.content_understanding.experiments import decision_rules as DR
from app.ml.training.content_understanding.experiments import metrics as M
from app.ml.training.content_understanding.experiments import prod_reference as PRef
from app.ml.training.content_understanding.experiments.labels import DIMENSIONS, PRIMARY, spec
from app.ml.training.content_understanding.experiments.phase3 import DATASET, ROOT
from app.ml.training.content_understanding.experiments.phase5 import calibrate as CAL
from app.ml.training.content_understanding.experiments.phase5 import rules as R
from app.ml.training.content_understanding.experiments.phase9 import test_run as TR

OUT = ROOT / "data/content_understanding/runs_test_reference"


def chosen_scores(dim: str, tf: pd.DataFrame, rec: dict, runs_test: Path):
    """The chosen system's test scores with the record's M4 rule, temperature or decision rule."""
    s = spec(dim)
    name = rec["selection"][TR.SELECTION]["final"][dim]["system"]
    c = next(x for x in rec["systems"][dim] if x["name"] == name)
    f = runs_test / "scores" / f"{TR.SYSTEM_FILES[name].replace('+', 'plus')}__{dim}.parquet"
    sc = TR._aligned(pd.read_parquet(f), tf, dim)
    if dim in ("commercial_intent", "language"):
        which = "commercial" if dim == "commercial_intent" else "language"
        rs, names = TR._rule_names(tf, which, rec["rules"][which]["kept"])
        sc, _ = R.override(sc, names, rs, list(s.labels))
    if s.multi:
        r = c["decision_rule"]
        return (
            sc,
            DR.apply_rule(r["rule"], TR._rule_fitted(r["fitted_on_all_validation"]), sc),
            name,
        )
    return CAL.apply_temperature(sc, c["calibration"]["temperature"]["final"]), None, name


def main(argv=None) -> None:
    from app.ml.training.content_understanding.dataset_io import load_dataset

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runs-test", type=Path, required=True)
    for k in ("output01-bundle", "output01-encoder", "output02-bundle", "output02-python",
              "output03-bundle", "output03-python"):  # fmt: skip
        p.add_argument(f"--{k}", required=True)
    p.add_argument("--device", default="cpu")
    a = p.parse_args(argv)
    rec = TR.locked_record()
    done = json.loads((a.runs_test / "TEST_RUN_DONE.json").read_text())
    if done["record_sha256"] != TR.RECORD_SHA256:
        raise SystemExit("the Colab test run used another record")
    m = a.runs_test / "metrics_test.json"
    if hashlib.sha256(m.read_bytes()).hexdigest() != done["metrics_sha256"]:
        raise SystemExit("metrics_test.json differs from the one the Colab run finished with")
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "REF_DONE.json").exists():
        raise SystemExit("the production reference on test is done; it runs once")
    stamp = {
        "record_sha256": TR.RECORD_SHA256,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    if not (OUT / "REF_STARTED.json").exists():
        TR._write_new(OUT / "REF_STARTED.json", stamp)
    PRef.configure(a)
    test = (
        load_dataset(DATASET, ("test",), allow_test=True)
        .sort_values("post_id")
        .reset_index(drop=True)
    )
    feats = pd.read_parquet(a.runs_test / "features_test.parquet")
    # every preprocess feature (the M4 rules need the typed-link counts and flags too)
    extra = ["post_id"] + [c for c in feats.columns if c not in test.columns]
    test = test.merge(feats[extra], on="post_id", how="left", validate="one_to_one")
    for dim in ("commercial_intent", "language"):  # fail before the slow production scoring
        chosen_scores(dim, test[spec(dim).mask(test)].reset_index(drop=True), rec, a.runs_test)
    cache = OUT / "production_predictions.parquet"
    raw = OUT / "production_raw.pkl"  # local only: lets a rerun skip the production scoring
    if raw.exists():
        preds = pickle.loads(raw.read_bytes())
    else:
        preds = PRef.predict_all(test, a.device)
        raw.write_bytes(pickle.dumps(preds))
    results = {
        "record_sha256": TR.RECORD_SHA256,
        "label": PRef.LABEL,
        "n_boot": TR.N_BOOT,
        "dimensions": {},
    }
    store = {}
    for dim in DIMENSIONS:
        s = spec(dim)
        sel = s.mask(test)
        tf = test[sel].reset_index(drop=True)
        prod = PRef.score_matrix(dim, preds)[sel]
        thr = PRef.EPS if s.multi else None
        res = TR._metrics(s, tf, prod, thr)
        ch, ch_thr, name = chosen_scores(dim, tf, rec, a.runs_test)
        res["paired_chosen_minus_production"] = M.paired_difference(
            s, tf, ch, prod, ch_thr, thr, n_boot=TR.N_BOOT
        )["subsets"]
        res["chosen"] = name
        results["dimensions"][dim] = res
        for j, lab in enumerate(s.labels):
            store[f"{dim}:{lab}"] = pd.Series(prod[:, j], index=tf.post_id)
        print(json.dumps({"dim": dim, "production_primary": round(res["pooled"]["value"], 4),
                          "metric": PRIMARY[dim]}), flush=True)  # fmt: skip
    pd.DataFrame(store).rename_axis("post_id").reset_index().to_parquet(cache, index=False)
    status = {k: sum(getattr(r, "status", "") == "completed" for r in v) for k, v in preds.items()}
    results["completed_rows"] = status
    (OUT / "metrics_reference_test.json").write_text(
        json.dumps(results, indent=1, default=float) + "\n"
    )
    TR._write_new(
        OUT / "REF_DONE.json",
        {**stamp, "finished_at": datetime.now(UTC).isoformat(timespec="seconds")},
    )


if __name__ == "__main__":
    main()
