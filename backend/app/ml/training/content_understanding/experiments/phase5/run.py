"""Phase 5 runner: rules, commercial modes, language, intent refits, calibration and abstain.

    python -m app.ml.training.content_understanding.experiments.phase5.run --step rules
    ... --step commercial | language | intent_refit | calibration | report

Validation only (the test file is never read). Systems are the best seed-13 Phase 3 trial of A,
best B (probe / kNN / MLP) and B+ per dimension; model C plugs in through `system_scores` once
its runs exist (M1 and M4 only, D114). Every trained or re-scored system is a phase "p5" run in
runs_index.parquet; step outputs (JSON, refit scores) go to data/content_understanding/phase5.
"""

import argparse
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import scipy.sparse as sp

from app.ml.training.content_understanding.experiments import approaches as ap
from app.ml.training.content_understanding.experiments import data as D
from app.ml.training.content_understanding.experiments import metrics as M
from app.ml.training.content_understanding.experiments.labels import PRIMARY, spec
from app.ml.training.content_understanding.experiments.leaderboard import load_scores
from app.ml.training.content_understanding.experiments.phase3 import (
    DATASET,
    FEATURES,
    ROOT,
    RUNS,
    VECTORS,
    _finish,
    input_hashes,
)
from app.ml.training.content_understanding.experiments.phase5 import abstain as AB
from app.ml.training.content_understanding.experiments.phase5 import calibrate as CAL
from app.ml.training.content_understanding.experiments.phase5 import language as LANG
from app.ml.training.content_understanding.experiments.phase5 import rules as R
from app.ml.training.content_understanding.experiments.runs import INDEX, Run

OUT = ROOT / "data/content_understanding/phase5"
FAMILIES = ("A", "B", "B+")
SINGLE = ("category", "subcategory", "intent", "commercial_intent", "language")
SEED = 13
COMMERCIAL = "commercial_intent"


# ---------- data and systems ----------


def load_data() -> D.Data:
    data = D.load(DATASET, FEATURES, VECTORS)
    extra = pd.read_parquet(
        FEATURES / "features_trainval.parquet", columns=["post_id", "hashtags_disclosure"]
    )
    frame = data.frame.merge(extra, on="post_id", how="left", validate="one_to_one")
    assert (frame.post_id.to_numpy() == data.frame.post_id.to_numpy()).all()
    return D.Data(frame=frame, prior=data.prior, vectors=data.vectors)


def val_frame(data: D.Data, dim: str) -> pd.DataFrame:
    return data.frame[ap.rows(data, spec(dim), True).val]


def best_runs(dim: str, families=FAMILIES) -> dict[str, pd.Series]:
    """Best seed-13 Phase 3 trial per family (B = best of probe / kNN / MLP)."""
    idx = pd.read_parquet(RUNS / INDEX)
    done = idx[
        (idx.phase == "p3") & (idx.status == "done") & (idx.dimension == dim) & (idx.seed == SEED)
    ]
    out = {}
    for fam in families:
        g = done[done.approach == fam]
        if len(g):
            out[fam] = g.loc[g.primary_value.astype(float).idxmax()]
    return out


def system_scores(run_id: str, val: pd.DataFrame, dim: str):
    """Stored validation scores (+ thresholds) of a run, aligned to `val`. Phase 3 runs keep one
    predictions file; model C runs keep one per head (predictions_val_{dim}.parquet)."""
    s = spec(dim)
    if (RUNS / run_id / "predictions_val.parquet").exists():
        return load_scores(run_id, val, s)
    pred = pd.read_parquet(RUNS / run_id / f"predictions_val_{dim}.parquet")
    pred = pred.set_index("post_id").loc[val.post_id]
    return pred[list(s.labels)].to_numpy(np.float64), None


def _standardise(E: np.ndarray, train: np.ndarray) -> np.ndarray:
    E = E.astype(np.float32)
    return (E - E[train].mean(0)) / (E[train].std(0) + 1e-6)


def fit_scores(approach, variant, dim, data, params, cache, extra=None) -> dict[str, Any]:
    """Refit a Phase 3 system (same approach functions, same params, seed 13) on `data`,
    optionally with extra standardised columns appended to its inputs."""
    s = spec(dim)
    if approach == "A":
        kind = ap.text_kind(dim)
        if kind not in cache:
            cache[kind] = ap.TfidfFeatures(data, kind)
        X = cache[kind].with_structured(data, dim)
        if extra is not None:
            X = sp.hstack([X, sp.csr_matrix(extra)], format="csr", dtype=np.float32)
        return ap.linear(s, data, X, params, SEED)
    X = ap.dense_inputs(data, dim, plus=approach == "B+")
    if extra is not None:
        X = np.hstack([X, extra]).astype(np.float32)
    if variant == "probe":
        return ap.linear(s, data, X, {**params, "max_iter": 1000}, SEED)
    if variant == "knn":
        return ap.knn(s, data, X, params)
    if variant == "mlp":
        return ap.mlp(s, data, X, params, SEED)
    raise ValueError(variant)


def record(approach, variant, dim, data, params, out, *, decided_by=None, extra_cfg=None) -> dict:
    run = Run.start(
        RUNS,
        phase="p5",
        approach=approach,
        variant=variant,
        dimension=dim,
        seed=SEED,
        config={**params, **(extra_cfg or {})},
        inputs=input_hashes(),
    )
    try:
        run_id, value = _finish(run, approach, spec(dim), data, out, time.time())
    except Exception as exc:
        run.fail(exc)
        raise
    if decided_by is not None:
        val = val_frame(data, dim)
        pd.DataFrame({"post_id": val.post_id.to_numpy(), "decided_by": decided_by}).to_parquet(
            RUNS / run_id / "decided_by.parquet", index=False
        )
    return {"run_id": run_id, PRIMARY[dim]: round(value, 4)}


def _write(name: str, obj) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    path.write_text(json.dumps(obj, indent=1, default=_json) + "\n")
    return path


def _read(name: str):
    return json.loads((OUT / name).read_text())


def _json(x):
    if isinstance(x, np.generic):
        return x.item()
    if isinstance(x, np.ndarray):
        return x.tolist()
    raise TypeError(type(x))


# ---------- step: rules ----------


def step_rules(data: D.Data) -> dict[str, Any]:
    f = data.frame
    out: dict[str, Any] = {}
    com = R.load_rules(R.COMMERCIAL_RULES)
    fired_all = R.commercial_fired(f, com)
    tr = data.split("train") & (f.commercial_intent_state == "labeled").to_numpy()
    both = (fired_all.C1_disclosure & fired_all.C2_affiliate).to_numpy() & tr
    out["commercial"] = {
        "version": com.version,
        "sha256": com.sha256,
        "order": com.names,
        "order_evidence_train": {
            "posts_matching_C1_and_C2": int(both.sum()),
            "labels": f[both].commercial_intent.value_counts().to_dict(),
        },
        "train_as_applied": R.evaluate_rules(f[tr], fired_all[tr], com, COMMERCIAL),
    }
    v = ap.rows(data, spec(COMMERCIAL), True).val
    out["commercial"]["validation"] = R.evaluate_rules(f[v], fired_all[v], com, COMMERCIAL)
    out["commercial"]["kept"] = [n for n, r in out["commercial"]["validation"].items() if r["kept"]]

    lang = R.load_rules(R.LANGUAGE_RULES)
    lf = R.language_fired(f.language_input, lang)
    trl = data.split("train") & (f.language_state == "labeled").to_numpy()
    vl = ap.rows(data, spec("language"), True).val
    out["language"] = {
        "version": lang.version,
        "sha256": lang.sha256,
        "order": lang.names,
        "train_as_applied": R.evaluate_rules(f[trl], lf[trl], lang, "language"),
        "validation": R.evaluate_rules(f[vl], lf[vl], lang, "language"),
    }
    out["language"]["kept"] = [n for n, r in out["language"]["validation"].items() if r["kept"]]
    _write("rules.json", out)
    return {k: {"kept": v["kept"]} for k, v in out.items()}


def kept_names(data: D.Data, which: str) -> tuple[R.RuleSet, np.ndarray]:
    """rule_name per post of the whole frame, among the rules kept on validation."""
    kept = set(_read("rules.json")[which]["kept"])
    if which == "commercial":
        rs = R.load_rules(R.COMMERCIAL_RULES)
        fired = R.commercial_fired(data.frame, rs)
    else:
        rs = R.load_rules(R.LANGUAGE_RULES)
        fired = R.language_fired(data.frame.language_input, rs)
    return rs, R.first_match(fired, rs.names, kept)


# ---------- step: commercial modes (RQ3) ----------


def step_commercial(data: D.Data, families=FAMILIES) -> dict[str, Any]:
    s = spec(COMMERCIAL)
    labels = list(s.labels)
    rs, names = kept_names(data, "commercial")
    fired_all = R.commercial_fired(data.frame, rs)
    vmask = ap.rows(data, s, True).val
    val = data.frame[vmask]
    vnames = names[vmask]
    flags = _standardise(fired_all.to_numpy(float), data.split("train"))
    cache: dict = {}
    rule_cfg = {"rules": rs.version, "rules_sha256": rs.sha256, "kept": sorted(set(vnames) - {""})}
    results: dict[str, Any] = {"kept_rules": rule_cfg["kept"], "systems": {}}
    for fam, row in best_runs(COMMERCIAL, families).items():
        params = json.loads(row.params)
        m1, thr = system_scores(row.run_id, val, COMMERCIAL)
        res: dict[str, Any] = {"phase3_run": row.run_id, "variant": row.variant, "params": params}
        res["M1"] = record(
            fam, f"{row.variant}_M1", COMMERCIAL, data, params, {"scores": m1},
            decided_by=np.full(len(val), "MODEL"), extra_cfg={"mode": "M1", **rule_cfg},
        )  # fmt: skip
        m4, by4 = R.override(m1, vnames, rs, labels)
        res["M4"] = record(
            fam, f"{row.variant}_M4", COMMERCIAL, data, params, {"scores": m4},
            decided_by=by4, extra_cfg={"mode": "M4", **rule_cfg},
        )  # fmt: skip
        # M2: the model is trained only on train posts no kept rule decides
        frame2 = data.frame.copy()
        routed = (names != R.NO_RULE) & ~data.validation
        frame2.loc[routed, "commercial_intent_state"] = "rule_routed"
        data2 = D.Data(frame=frame2, prior=data.prior, vectors=data.vectors)
        out2 = fit_scores(fam, row.variant, COMMERCIAL, data2, params, cache)
        m2, by2 = R.override(out2["scores"], vnames, rs, labels)
        res["M2"] = record(
            fam, f"{row.variant}_M2", COMMERCIAL, data, params, {"scores": m2},
            decided_by=by2,
            extra_cfg={"mode": "M2", "train_posts_routed": int(routed.sum()), **rule_cfg},
        )  # fmt: skip
        # M3: every rule's match flag (C1, C2, C3) appended to the model's inputs
        out3 = fit_scores(fam, row.variant, COMMERCIAL, data, params, cache, extra=flags)
        any_flag = fired_all.to_numpy()[vmask].any(1)
        res["M3"] = record(
            fam, f"{row.variant}_M3", COMMERCIAL, data, params, {"scores": out3["scores"]},
            decided_by=np.where(any_flag, "MODEL_RULE", "MODEL"),
            extra_cfg={"mode": "M3", "rule_flags": rs.names, **rule_cfg},
        )  # fmt: skip
        scores = {"M1": m1, "M2": m2, "M3": out3["scores"], "M4": m4}
        res["paired_vs_M1"] = {
            m: M.paired_difference(s, val, scores[m], m1) for m in ("M2", "M3", "M4")
        }
        res["decided_by_RULE_posts"] = int((vnames != R.NO_RULE).sum())
        results["systems"][fam] = res
        print(json.dumps({fam: {m: res[m] for m in ("M1", "M2", "M3", "M4")}}), flush=True)
    _write("commercial.json", results)
    return results


def step_commercial_a_local(data: D.Data) -> dict[str, Any]:
    """A's Phase 3 run was fitted on Colab (Linux x86); its lbfgs fit (tol 1e-3) is not bitwise
    reproducible across platforms (D119). M2 / M3 were refitted here, so A's M1 is refitted here
    too and A's modes are compared against the local M1 (same platform, same code)."""
    s = spec(COMMERCIAL)
    labels = list(s.labels)
    res = _read("commercial.json")
    a = res["systems"]["A"]
    rs, names = kept_names(data, "commercial")
    val = val_frame(data, COMMERCIAL)
    vnames = names[ap.rows(data, s, True).val]
    rule_cfg = {"rules": rs.version, "rules_sha256": rs.sha256, "kept": res["kept_rules"]}
    local = fit_scores("A", "tfidf-lr", COMMERCIAL, data, a["params"], {})["scores"]
    stored, _ = system_scores(a["phase3_run"], val, COMMERCIAL)
    a["M1_local"] = record(
        "A", "tfidf-lr_M1", COMMERCIAL, data, a["params"], {"scores": local},
        decided_by=np.full(len(val), "MODEL"),
        extra_cfg={"mode": "M1", "m1_source": "local_refit", **rule_cfg},
    )  # fmt: skip
    m4, by4 = R.override(local, vnames, rs, labels)
    a["M4_local"] = record(
        "A", "tfidf-lr_M4", COMMERCIAL, data, a["params"], {"scores": m4},
        decided_by=by4, extra_cfg={"mode": "M4", "m1_source": "local_refit", **rule_cfg},
    )  # fmt: skip
    m2, _ = system_scores(a["M2"]["run_id"], val, COMMERCIAL)
    m3, _ = system_scores(a["M3"]["run_id"], val, COMMERCIAL)
    a["paired_vs_M1_local"] = {
        "M2": M.paired_difference(s, val, m2, local),
        "M3": M.paired_difference(s, val, m3, local),
        "M4": M.paired_difference(s, val, m4, local),
    }
    a["platform_check"] = {
        "max_abs_diff": float(np.abs(local - stored).max()),
        "argmax_agreement": float((local.argmax(1) == stored.argmax(1)).mean()),
        "local_vs_colab_M1": M.paired_difference(s, val, local, stored),
    }
    _write("commercial.json", res)
    return {k: a[k] for k in ("M1_local", "M4_local")} | {
        "agreement": a["platform_check"]["argmax_agreement"]
    }


# ---------- step: language ----------

CHAR_GRID = [{"C": c, "class_weight": w} for c in (0.5, 1, 2, 4, 8) for w in ("none", "sqrt")]
E5_GRID = [{"C": c, "class_weight": w} for c in (0.25, 1, 4, 16) for w in ("none", "sqrt")]


def label_f1_ci(dim: str, frame: pd.DataFrame, scores: np.ndarray, label: str, n_boot=1000):
    """F1 of one label with a creator-bootstrap 95% interval (pooled)."""
    s = spec(dim)
    j = s.index[label]
    gold, pred = s.gold(frame), M.predict(s, scores)
    w = frame.sample_weight.to_numpy(float)
    codes, cr = np.unique(frame.creator_pid.to_numpy(), return_inverse=True)
    c = M.creator_counts(s, gold, pred, w, cr, len(codes))[:, j, :]  # (creators, 3)
    mult = M._resample(len(codes), n_boot, 20261126)
    tp, fp, fn = (mult @ c).T
    f1 = 2 * tp / np.maximum(2 * tp + fp + fn, 1e-12)
    T = c.sum(0)
    return {
        "value": float(2 * T[0] / max(2 * T[0] + T[1] + T[2], 1e-12)),
        "ci95": [float(np.quantile(f1, 0.025)), float(np.quantile(f1, 0.975))],
    }


def step_language(data: D.Data) -> dict[str, Any]:
    dim = "language"
    s = spec(dim)
    labels = list(s.labels)
    val = val_frame(data, dim)
    hr, lexicon = LANG.lexicon_ratio(data)
    LANG.save_lexicon(lexicon)
    E = LANG.extras(data, hr)
    cfg_common = {
        "lexicon_words": len(lexicon),
        "extras": "ratio, lang hashtag, scripts, no letters",
    }
    results: dict[str, Any] = {"lexicon_words": len(lexicon), "models": {}}
    for variant, X, grid in (
        ("char_lr", LANG.char_features(data, E), CHAR_GRID),
        ("e5_probe", LANG.e5_features(data, E), E5_GRID),
    ):
        trials = []
        for params in grid:
            p = {**params, "max_iter": 1000} if variant == "e5_probe" else params
            out = ap.linear(s, data, X, p, SEED)
            trials.append(
                {**record("L", variant, dim, data, p, out, extra_cfg=cfg_common), "params": p}
            )
            print(json.dumps(trials[-1]), flush=True)
        results["models"][variant] = trials
        del X
    rs, names = kept_names(data, "language")
    vnames = names[ap.rows(data, s, True).val]
    systems: dict[str, Any] = {}
    for variant, trials in results["models"].items():
        best = max(trials, key=lambda t: t[PRIMARY[dim]])
        model, _ = system_scores(best["run_id"], val, dim)
        both, by = R.override(model, vnames, rs, labels)
        rec = record(
            "L", f"{variant}+rules", dim, data, best["params"], {"scores": both},
            decided_by=by,
            extra_cfg={**cfg_common, "rules": rs.version, "rules_sha256": rs.sha256,
                       "kept": sorted(set(vnames) - {""})},
        )  # fmt: skip
        systems[f"{variant} (model only)"] = {"run_id": best["run_id"], "scores": model}
        systems[f"{variant} + script rules"] = {"run_id": rec["run_id"], "scores": both}
    for fam, row in best_runs(dim, (*FAMILIES, "REF")).items():
        systems[f"Phase 3 {fam} {row.variant}"] = {
            "run_id": row.run_id,
            "scores": system_scores(row.run_id, val, dim)[0],
        }
    ref = "char_lr (model only)"
    results["systems"] = {
        name: {
            "run_id": x["run_id"],
            "macro_f1": M.evaluate(s, val, x["scores"])["subsets"]["pooled"]["macro_f1"],
            "hinglish_f1": label_f1_ci(dim, val, x["scores"], "hinglish"),
            "paired_macro_vs_char_lr": M.paired_difference(s, val, x["scores"], systems[ref]["scores"]),
        }
        for name, x in systems.items()
    }  # fmt: skip
    _write("language.json", results)
    return {k: v["hinglish_f1"] for k, v in results["systems"].items()}


# ---------- step: intent refits (D116) ----------


def step_intent_refit(data: D.Data, families=FAMILIES) -> dict[str, Any]:
    """Refit the best intent systems so the 422 validation `unclear` posts get scores; check the
    refit reproduces the stored predictions on the shared posts."""
    dim = "intent"
    s = spec(dim)
    f = data.frame
    unclear = (
        data.validation
        & (f.intent_state == "labeled").to_numpy()
        & (f.intent == "unclear").to_numpy()
    )
    frame2 = f.copy()
    frame2.loc[unclear, "intent"] = s.labels[0]  # placeholder label: only to be scored
    data2 = D.Data(frame=frame2, prior=data.prior, vectors=data.vectors)
    v2 = frame2[ap.rows(data2, s, True).val]
    stored_val = val_frame(data, dim)
    cache: dict = {}
    out: dict[str, Any] = {"unclear_posts": int(unclear.sum()), "systems": {}}
    OUT.mkdir(parents=True, exist_ok=True)
    for fam, row in best_runs(dim, families).items():
        scores = fit_scores(fam, row.variant, dim, data2, json.loads(row.params), cache)["scores"]
        frame_scores = pd.DataFrame(scores, columns=list(s.labels))
        frame_scores.insert(0, "post_id", v2.post_id.to_numpy())
        frame_scores.insert(1, "unclear", unclear[ap.rows(data2, s, True).val])
        frame_scores.to_parquet(OUT / f"intent_refit_{fam}.parquet", index=False)
        stored, _ = system_scores(row.run_id, stored_val, dim)
        again = frame_scores.set_index("post_id").loc[stored_val.post_id][list(s.labels)].to_numpy()
        out["systems"][fam] = {
            "phase3_run": row.run_id,
            "variant": row.variant,
            "max_abs_diff": float(np.abs(again - stored).max()),
            "argmax_agreement": float((again.argmax(1) == stored.argmax(1)).mean()),
            "reproduced": bool(np.allclose(again, stored, atol=1e-5)),
        }
        print(json.dumps({fam: out["systems"][fam]}), flush=True)
    _write("intent_refit.json", out)
    return out


# ---------- step: calibration and abstain ----------


def calibrate_system(dim, val, probs) -> dict[str, Any]:
    s = spec(dim)
    gold = s.gold(val)
    w = val.sample_weight.to_numpy(float)
    cr = val.creator_pid.to_numpy()
    cal, temps = CAL.cross_fit_temperature(probs, gold, w, cr)
    before, after = CAL.reliability(probs, gold, w), CAL.reliability(cal, gold, w)
    conf = cal.max(1)
    correct = (cal.argmax(1) == gold).astype(float)
    tau, taus = AB.cross_fit_tau(conf, w, cr)
    at = AB.at_tau(conf, correct, w, tau)
    covered = ~at.pop("abstain")
    return {
        "temperature": temps,
        "ece_before": before["ece"],
        "ece_after": after["ece"],
        "meets_target": after["ece"] <= CAL.ECE_TARGET,
        "reliability_before": before["bins"],
        "reliability_after": after["bins"],
        "tau": taus,
        "at_tau": at,
        "risk_coverage": AB.risk_coverage(conf, correct, w),
        "_covered": covered,
        "_post_ids": val.post_id.to_numpy(),
        "_calibrated": cal,
        "_tau": tau,
    }


def _refit_scores(dim: str, fam: str, val: pd.DataFrame) -> np.ndarray | None:
    """Intent refit scores for `val` when the refit did not reproduce the stored ones."""
    if dim != "intent" or not (OUT / "intent_refit.json").exists():
        return None
    info = _read("intent_refit.json")["systems"].get(fam)
    if not info or info["reproduced"]:
        return None
    rf = pd.read_parquet(OUT / f"intent_refit_{fam}.parquet").set_index("post_id")
    return rf.loc[val.post_id][list(spec(dim).labels)].to_numpy(np.float64)


def step_calibration(data: D.Data, families=FAMILIES) -> dict[str, Any]:
    out: dict[str, Any] = {}
    keep = {}
    for dim in SINGLE:
        val = val_frame(data, dim)
        out[dim] = {}
        for fam, row in best_runs(dim, families).items():
            probs, _ = system_scores(row.run_id, val, dim)
            source = "stored"
            refit = _refit_scores(dim, fam, val)
            if refit is not None:  # D116: not reproduced -> refit scores throughout
                probs, source = refit, "refit (not reproduced)"
            res = calibrate_system(dim, val, probs)
            res["scores"] = source
            keep[(dim, fam)] = res
            out[dim][fam] = {"run_id": row.run_id, "variant": row.variant}
            out[dim][fam].update({k: v for k, v in res.items() if not k.startswith("_")})
    # hierarchy: subcategory abstains, category kept (same family, posts in both)
    out["hierarchy"] = {}
    for fam in families:
        if ("category", fam) not in keep or ("subcategory", fam) not in keep:
            continue
        c, sub = keep[("category", fam)], keep[("subcategory", fam)]
        cat_ok = pd.Series(c["_covered"], index=c["_post_ids"])
        sub_ab = pd.Series(~sub["_covered"], index=sub["_post_ids"])
        both = sub_ab.index.intersection(cat_ok.index)
        sa = sub_ab.loc[both]
        out["hierarchy"][fam] = {
            "posts": int(len(both)),
            "subcategory_abstains": int(sa.sum()),
            "category_kept_when_subcategory_abstains": int((sa & cat_ok.loc[both]).sum()),
        }
    # intent `unclear` (refit scores, D116): calibrated and thresholded with the labelled posts'
    # cross-fitted temperature and tau of the post's creator fold
    out["intent_unclear"] = {}
    for fam in families:
        path = OUT / f"intent_refit_{fam}.parquet"
        if not path.exists() or ("intent", fam) not in keep:
            continue
        res = keep[("intent", fam)]
        rf = pd.read_parquet(path)
        s = spec("intent")
        un = rf[rf.unclear]
        lab = rf[~rf.unclear].set_index("post_id").loc[res["_post_ids"]]
        folds_u = CAL.folds_of(data.frame.set_index("post_id").loc[un.post_id].creator_pid)
        probs_u = un[list(s.labels)].to_numpy()
        cal_u = np.empty_like(probs_u)
        tau_u = np.empty(len(un))
        for fld in (0, 1):
            sel = folds_u == fld
            cal_u[sel] = CAL.apply_temperature(probs_u[sel], res["temperature"][f"fold_{fld}"])
            tau_u[sel] = res["tau"][f"fold_{fld}"]
        w_u = data.frame.set_index("post_id").loc[un.post_id].sample_weight.to_numpy(float)
        abst_u = cal_u.max(1) < tau_u
        w_l = data.frame.set_index("post_id").loc[lab.index].sample_weight.to_numpy(float)
        abst_l = ~res["_covered"]
        out["intent_unclear"][fam] = {
            "unclear_posts": int(len(un)),
            "abstain_rate_on_unclear": float((w_u * abst_u).sum() / w_u.sum()),
            "false_abstain_rate_on_others": float((w_l * abst_l).sum() / w_l.sum()),
            "scores": "refit (reproduction check in intent_refit.json)",
        }
    _write("calibration.json", out)
    return {dim: {fam: round(v["ece_after"], 4) for fam, v in out[dim].items()} for dim in SINGLE}


STEPS = {
    "rules": step_rules,
    "commercial": step_commercial,
    "commercial_a_local": step_commercial_a_local,
    "language": step_language,
    "intent_refit": step_intent_refit,
    "calibration": step_calibration,
}


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--step", required=True, choices=[*STEPS, "report"])
    a = p.parse_args(argv)
    if a.step == "report":
        from app.ml.training.content_understanding.experiments.phase5 import report

        report.main()
        return
    data = load_data()
    print(json.dumps(STEPS[a.step](data), default=_json), flush=True)


if __name__ == "__main__":
    main()
