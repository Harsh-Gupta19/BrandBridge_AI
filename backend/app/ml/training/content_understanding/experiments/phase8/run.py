"""Phase 8 runner (CPU): adding the held-out labels back to B (and later C), and discovery.

    python -m app.ml.training.content_understanding.experiments.phase8.run --step fewshot_b
    ... --step discovery
    ... --step fewshot_c --c-vectors <folder> --c-hidden-run <run_id> --c-full-run <run_id>

B: best Phase 3 B head per dimension (probe deterministic; MLP averaged over seeds 13-15), on
the frozen e5 vectors. C (after the C-p8 GPU run and the vector extraction): the same methods on
the hidden C model's pooled vectors; its head update refits a linear probe on those vectors.
Validation only (the test file is never read).
"""

import argparse
import json
import time
from pathlib import Path
from typing import Any

import numpy as np

from app.ml.training.content_understanding.experiments import approaches as ap
from app.ml.training.content_understanding.experiments.labels import spec
from app.ml.training.content_understanding.experiments.leaderboard import load_scores
from app.ml.training.content_understanding.experiments.phase3 import ROOT, VECTORS
from app.ml.training.content_understanding.experiments.phase6 import run as P6
from app.ml.training.content_understanding.experiments.phase8 import fewshot as FS
from app.ml.training.content_understanding.experiments.phase8 import hidden as HD

OUT = ROOT / "data/content_understanding/phase8"


def definition_vector(dim: str) -> np.ndarray:
    ids = json.loads((VECTORS / "labels_name_definition.json").read_text())[dim]["ids"]
    vecs = np.load(VECTORS / "labels_name_definition.npz")[dim]
    return vecs[ids.index(HD.HIDDEN[dim])].astype(np.float32)


def fewshot(
    base, dim: str, V: np.ndarray, fit, full_scores: np.ndarray, def_vec, tag: str
) -> dict[str, Any]:
    """All methods for one head. `fit(data)` returns validation scores of the head on `data`."""
    s = spec(dim)
    j = s.index[HD.HIDDEN[dim]]
    orig = base.frame
    hid = HD.hide(orig)
    val_mask = ap.rows(base, s, True).val
    val = orig[val_mask]
    V_val = V[val_mask]
    t0 = time.perf_counter()
    hidden_scores = fit(HD.with_frame(base, hid))
    t_hidden = time.perf_counter() - t0
    res: dict[str, Any] = {
        "label": HD.HIDDEN[dim],
        "validation_positives": int(FS.new_gold(dim, val).sum()),
        "hidden": {"old_macro": FS.old_macro(dim, val, hidden_scores), "seconds": t_hidden},
        "full_retrain_upper_bound": {
            **FS.ap_and_f1(
                dim, val, full_scores[:, j], None if s.multi else full_scores.argmax(1) == j
            ),
            "old_macro": FS.old_macro(dim, val, full_scores),
        },
    }
    tr = (hid.split == "train").to_numpy()
    sib = FS.sibling_means(V[tr], hid[tr]) if dim == "subcategory" else None
    rows: list[dict] = []

    def proto_eval(prototype, method, k, rep, t_start):
        if dim == "subcategory":
            score, decide, new = FS.subcategory_ncm(V_val, prototype, sib, hidden_scores)
            m = FS.ap_and_f1(dim, val, score, decide)
            old = FS.old_macro(dim, val, new)
        else:
            score = FS.unit(V_val) @ FS.unit(prototype)
            m = FS.ap_and_f1(dim, val, score, None)
            old = res["hidden"]["old_macro"]  # old-label scores are unchanged
        rows.append({"method": method, "k": k, "repeat": rep, **m, "old_macro": old,
                     "seconds": time.perf_counter() - t_start})  # fmt: skip

    proto_eval(def_vec, "zero_shot", 0, 0, time.perf_counter())
    for k in HD.KS[1:]:
        for rep in range(HD.REPEATS):
            ex = HD.examples(orig, dim, k, rep)
            t = time.perf_counter()
            proto_eval(V[ex].mean(0), "prototype", k, rep, t)
            t = time.perf_counter()
            scores = fit(HD.with_frame(base, HD.add_back(hid, orig, dim, ex)))
            m = FS.ap_and_f1(dim, val, scores[:, j], None if s.multi else scores.argmax(1) == j)
            rows.append({"method": "head_update", "k": k, "repeat": rep, **m,
                         "old_macro": FS.old_macro(dim, val, scores), "seconds": time.perf_counter() - t})  # fmt: skip
            print(
                json.dumps(
                    {
                        tag: dim,
                        "k": k,
                        "rep": rep,
                        "proto_ap": round(rows[-2]["ap"], 3),
                        "head_ap": round(m["ap"], 3),
                    }
                ),
                flush=True,
            )
    res["methods"] = FS.summarise_repeats(rows)
    res["rows"] = rows
    return res


def step_fewshot_b() -> dict[str, Any]:
    base = P6.load_base()
    V = base.vectors["model_input"]
    out: dict[str, Any] = {"system": "B", "dims": {}}
    for dim in HD.HIDDEN:
        row = P6.best_p3(dim, "B")
        params = json.loads(row.params)
        val = base.frame[ap.rows(base, spec(dim), True).val]
        full, _ = load_scores(row.run_id, val, spec(dim))

        def fit(data, row=row, params=params, dim=dim):
            return P6.fit_head(data, dim, row.variant, params, data.vectors["model_input"])

        out["dims"][dim] = {"head": row.variant, "params": params,
                            **fewshot(base, dim, V, fit, full, definition_vector(dim), "B")}  # fmt: skip
    _write("fewshot_B.json", out)
    return out


def step_fewshot_c(c_hidden_run: str, c_full_run: str) -> dict[str, Any]:
    """The same methods on the hidden C model's pooled vectors (D157): prototype / zero-shot use
    those vectors and C's own definition vectors; the head update (and its "without" baseline)
    refits a linear probe on them (C2-style head on frozen C features); full retrain = C1's
    final run (stored predictions)."""
    import pandas as pd

    base = P6.load_base()
    folder = P6.C_RUNS / c_hidden_run
    idx = pd.read_parquet(folder / "c_vectors_index.parquet").post_id
    pos = pd.Series(np.arange(len(idx)), index=idx)[base.frame.post_id].to_numpy()
    V = np.load(folder / "c_vectors.npy")[pos].astype(np.float32)
    defs = json.loads((folder / "c_definition_vectors.json").read_text())
    vecs = dict(base.vectors)
    vecs["model_input"] = V
    base_c = type(base)(frame=base.frame, prior=base.prior, vectors=vecs)
    out: dict[str, Any] = {
        "system": "C",
        "hidden_run": c_hidden_run,
        "full_run": c_full_run,
        "dims": {},
    }
    probe = {"C": 1.0, "class_weight": "sqrt"}
    for dim in HD.HIDDEN:
        s = spec(dim)
        val = base_c.frame[ap.rows(base_c, s, True).val]
        full, _, _ = P6.system_scores(("c", c_full_run), base_c, dim)
        params = {"C": 1.0, "weak_neg": 0.1} if s.multi else probe

        def fit(data, dim=dim, params=params):
            return ap.linear(
                spec(dim), data, data.vectors["model_input"], {**params, "max_iter": 1000}, 13
            )["scores"]

        out["dims"][dim] = {"head": "linear probe on C vectors", "params": params,
                            **fewshot(base_c, dim, V, fit, full, np.asarray(defs[dim], np.float32), "C")}  # fmt: skip
        del val
    _write("fewshot_C.json", out)
    return out


def _write(name: str, obj) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(obj, indent=1, default=float) + "\n")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--step", required=True, choices=["fewshot_b", "fewshot_c", "discovery"])
    p.add_argument("--c-hidden-run")
    p.add_argument("--c-full-run")
    p.add_argument("--candidates", type=Path, help="JSON list of staged tag candidates")
    p.add_argument("--private-dir", type=Path, help="private Drive folder for cluster examples")
    a = p.parse_args(argv)
    if a.step == "fewshot_b":
        step_fewshot_b()
    elif a.step == "fewshot_c":
        step_fewshot_c(a.c_hidden_run, a.c_full_run)
    else:
        from app.ml.training.content_understanding.experiments.phase8 import discovery

        discovery.main(a.candidates, a.private_dir)


if __name__ == "__main__":
    main()
