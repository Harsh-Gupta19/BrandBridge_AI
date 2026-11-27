"""Phase 8 addendum (D166): balanced head update for the held-out subcategory, B and C (CPU).

    python -m app.ml.training.content_understanding.experiments.phase8.balanced [--systems B C]

The plain head update rarely predicts the new subcategory (D163: AP rises with k, F1 stays near
0). Here the linear probe keeps sqrt-inverse-frequency class weights for every class (the new
class counted at its own k), and the k new rows are then rescaled so the new class's total
training weight equals the average class's total weight. Same examples (hidden.examples), k and
repeats as Phase 8; the same probes (B: its best Phase 3 probe; C: C=1 sqrt on the hidden C
model's vectors). Validation only. Reported as an addendum, not a selection input.
"""

import argparse
import json
import time
from typing import Any

import numpy as np

from app.ml.training.content_understanding.experiments import approaches as ap
from app.ml.training.content_understanding.experiments.labels import spec
from app.ml.training.content_understanding.experiments.phase6 import run as P6
from app.ml.training.content_understanding.experiments.phase8 import fewshot as FS
from app.ml.training.content_understanding.experiments.phase8 import hidden as HD
from app.ml.training.content_understanding.experiments.phase8.run import OUT, _write

DIM = "subcategory"
OUT_FILE = "balanced_head_update.json"


def balance_new_class(y: np.ndarray, w: np.ndarray, j: int) -> np.ndarray:
    """Rescale rows of class j so its total weight = the mean total weight of the other classes."""
    w = w.astype(float).copy()
    mass = np.bincount(y, weights=w)
    others = [c for c in range(len(mass)) if c != j and mass[c] > 0]
    if j < len(mass) and mass[j] > 0 and others:
        w[y == j] *= mass[others].mean() / mass[j]
    return w


def fit_balanced(data, X: np.ndarray, params: dict, j: int) -> np.ndarray:
    s = spec(DIM)
    X_tr, y, w, X_va = ap.single_inputs(s, data, X, params)
    w = balance_new_class(y, w, j)
    probs = ap.fit_single(X_tr, y, w, X_va, params["C"], 1000, 13, len(s.labels))
    return ap.finish_single(s, probs)["scores"]


def run_system(base, V: np.ndarray, params: dict, tag: str) -> dict[str, Any]:
    s = spec(DIM)
    j = s.index[HD.HIDDEN[DIM]]
    orig = base.frame
    hid = HD.hide(orig)
    val = orig[ap.rows(base, s, True).val]
    vecs = dict(base.vectors)
    vecs["model_input"] = V
    rows = []
    for k in HD.KS[1:]:
        for rep in range(HD.REPEATS):
            ex = HD.examples(orig, DIM, k, rep)
            data = type(base)(frame=HD.add_back(hid, orig, DIM, ex), prior=base.prior, vectors=vecs)
            t = time.perf_counter()
            scores = fit_balanced(data, V, params, j)
            m = FS.ap_and_f1(DIM, val, scores[:, j], scores.argmax(1) == j)
            rows.append({"method": "head_update_balanced", "k": k, "repeat": rep, **m,
                         "predicted_new": int((scores.argmax(1) == j).sum()),
                         "old_macro": FS.old_macro(DIM, val, scores), "seconds": time.perf_counter() - t})  # fmt: skip
            print(json.dumps({tag: DIM, "k": k, "rep": rep, "ap": round(m["ap"], 3), "f1": round(m["f1"], 3),
                              "predicted_new": rows[-1]["predicted_new"]}), flush=True)  # fmt: skip
    return {
        "label": HD.HIDDEN[DIM],
        "params": params,
        "methods": FS.summarise_repeats(rows),
        "rows": rows,
    }


def step(systems=("B", "C")) -> dict[str, Any]:
    import pandas as pd

    base = P6.load_base()
    out: dict[str, Any] = {
        "dimension": DIM,
        "rule": __doc__.split("\n\n")[1].replace("\n", " "),
        "systems": {},
    }
    if "B" in systems:
        row = P6.best_p3(DIM, "B")
        params = json.loads(row.params)
        if row.variant != "probe":
            raise ValueError("the B subcategory head is expected to be a probe")
        out["systems"]["B"] = run_system(base, base.vectors["model_input"], params, "B")
    if "C" in systems:
        prev = json.loads((OUT / "fewshot_C.json").read_text())
        folder = P6.C_RUNS / prev["hidden_run"]
        idx = pd.read_parquet(folder / "c_vectors_index.parquet").post_id
        pos = pd.Series(np.arange(len(idx)), index=idx)[base.frame.post_id].to_numpy()
        V = np.load(folder / "c_vectors.npy")[pos].astype(np.float32)
        out["systems"]["C"] = run_system(base, V, prev["dims"][DIM]["params"], "C")
    _write(OUT_FILE, out)
    return out


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--systems", nargs="+", default=["B", "C"], choices=["B", "C"])
    a = p.parse_args(argv)
    res = step(tuple(a.systems))
    print(json.dumps({"written": str(OUT / OUT_FILE), "systems": list(res["systems"])}))


if __name__ == "__main__":
    main()
