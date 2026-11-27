"""Decision rules for the multi-label heads (subject tags, editorial format), D141.

Training treats an absent tag as a weak negative (weight 0.1), but per-label threshold tuning
treats it as a full negative, which pushes thresholds to 0.96-0.996 and makes them unstable across
creator folds. Four rules are compared on stored validation scores (no retraining), each fitted
on one creator half and applied to the other (2-fold creator cross-fitting, as in Phase 3):

  (a) per_label   per-label F1-optimal thresholds (current)
  (b) shrunk      per-label thresholds shrunk toward one global threshold:
                  t_j = w_j * t_label_j + (1 - w_j) * t_global, w_j = n_pos_j / (n_pos_j + kappa)
  (c) platt       per-label Platt calibration (logistic on logit score), then ONE global threshold
                  (a per-label threshold after a monotone per-label map would equal (a))
  (d) top_k       per post, the k highest-scoring labels with score >= m

Every rule is expressed as a per-post threshold matrix, so the Phase 3 metrics score it exactly
like the current one (format keeps its 2-label cap). Hyper-parameters (kappa; k, m) are chosen on
the fitting half only.
"""

from typing import Any

import numpy as np

from app.ml.training.content_understanding.experiments import metrics as M
from app.ml.training.content_understanding.experiments import thresholds as T

RULES = ("per_label", "shrunk", "platt", "top_k")
KAPPAS = (10, 30, 100, 300)
KS = (1, 2, 3, 4, 5)
EPS = 1e-6


def _f1(gold: np.ndarray, pred: np.ndarray, w: np.ndarray, measurable: np.ndarray) -> float:
    """Weighted macro-F1 over measurable labels (as the Phase 3 headline)."""
    wt = w[:, None]
    tp = (wt * (pred & gold)).sum(0)
    fp = (wt * (pred & ~gold)).sum(0)
    fn = (wt * (~pred & gold)).sum(0)
    f1 = np.where(2 * tp + fp + fn > 0, 2 * tp / np.maximum(2 * tp + fp + fn, 1e-12), 0.0)
    return float(f1[measurable].mean())


def global_threshold(gold, scores, w) -> float:
    """One threshold for every label (micro-F1 optimal over the quantile grid)."""
    return T._best(gold.ravel(), scores.ravel(), np.repeat(w, gold.shape[1]))


def shrink(per: np.ndarray, glob: float, n_pos: np.ndarray, kappa: float) -> np.ndarray:
    """t_j = w_j * per_j + (1 - w_j) * global, w_j = n_pos_j / (n_pos_j + kappa)."""
    lam = n_pos / (n_pos + kappa)
    return lam * per + (1 - lam) * glob


def platt_params(gold, scores, w) -> np.ndarray:
    """(L, 2) slope / intercept of a weighted logistic fit on logit(score), per label."""
    from sklearn.linear_model import LogisticRegression

    z = np.log(np.clip(scores, EPS, 1 - EPS) / np.clip(1 - scores, EPS, 1))
    out = np.zeros((scores.shape[1], 2))
    for j in range(scores.shape[1]):
        if gold[:, j].any() and not gold[:, j].all():
            lr = LogisticRegression(C=1e4, max_iter=1000).fit(
                z[:, [j]], gold[:, j], sample_weight=w
            )
            out[j] = lr.coef_[0, 0], lr.intercept_[0]
        else:
            out[j] = 1.0, 0.0
    return out


def platt_apply(scores, params) -> np.ndarray:
    z = np.log(np.clip(scores, EPS, 1 - EPS) / np.clip(1 - scores, EPS, 1))
    return 1 / (1 + np.exp(-(z * params[:, 0] + params[:, 1])))


def topk_matrix(scores: np.ndarray, k: int, m: float) -> np.ndarray:
    """Per-post threshold equal to max(m, k-th highest score): keeps the top k with score >= m."""
    kth = -np.sort(-scores, axis=1)[:, min(k, scores.shape[1]) - 1]
    return np.repeat(np.maximum(kth, m)[:, None], scores.shape[1], axis=1)


def fit_rule(rule: str, gold, scores, w, measurable) -> dict[str, Any]:
    """Fit a rule on one half; returns what `apply_rule` needs."""
    if rule == "per_label":
        return {"thr": T.fit(gold, scores, w)}
    if rule == "shrunk":
        per, glob, n_pos = T.fit(gold, scores, w), global_threshold(gold, scores, w), gold.sum(0)
        best = max(
            KAPPAS, key=lambda k: _f1(gold, scores >= shrink(per, glob, n_pos, k), w, measurable)
        )
        return {"thr": shrink(per, glob, n_pos, best), "kappa": best, "thr_global": glob}
    if rule == "platt":
        params = platt_params(gold, scores, w)
        cal = platt_apply(scores, params)
        return {"params": params, "thr_global": global_threshold(gold, cal, w)}
    if rule == "top_k":
        grid = np.unique(np.quantile(scores, T.QUANTILES))
        best, best_v = (1, 0.5), -1.0
        for k in KS:
            for m in grid:
                v = _f1(gold, scores >= topk_matrix(scores, k, m), w, measurable)
                if v > best_v:
                    best, best_v = (k, float(m)), v
        return {"k": best[0], "m": best[1]}
    raise ValueError(rule)


def apply_rule(rule: str, fitted: dict, scores: np.ndarray) -> np.ndarray:
    """Per-post threshold matrix on the RAW scores of the other half."""
    if rule in ("per_label", "shrunk"):
        return np.broadcast_to(fitted["thr"], scores.shape).copy()
    if rule == "platt":
        # cal >= t  <=>  raw score >= the per-label raw score that maps to t
        a, b = fitted["params"][:, 0], fitted["params"][:, 1]
        t = np.clip(fitted["thr_global"], EPS, 1 - EPS)
        z = (np.log(t / (1 - t)) - b) / np.where(np.abs(a) < 1e-9, 1e-9, a)
        raw = 1 / (1 + np.exp(-z))
        raw = np.where(a > 0, raw, 1.0 + 1e-9)  # a non-increasing map never fires
        return np.broadcast_to(raw, scores.shape).copy()
    if rule == "top_k":
        return topk_matrix(scores, fitted["k"], fitted["m"])
    raise ValueError(rule)


def cross_fit_rule(rule: str, spec, frame, scores: np.ndarray) -> tuple[np.ndarray, dict]:
    """Per-post threshold matrix: each creator half uses the rule fitted on the other half."""
    gold, w = spec.gold(frame), frame.sample_weight.to_numpy(float)
    measurable = np.array(spec.measurable)
    folds = np.array([T.creator_fold(c) for c in frame.creator_pid])
    out = np.zeros_like(scores, dtype=float)
    fitted = {}
    for f in (0, 1):
        fit_rows, apply_rows = folds != f, folds == f
        fr = fit_rule(rule, gold[fit_rows], scores[fit_rows], w[fit_rows], measurable)
        out[apply_rows] = apply_rule(rule, fr, scores[apply_rows])
        fitted[f"applied_to_fold_{f}"] = fr
    return out, fitted


def stability(fitted: dict, spec) -> dict[str, float] | None:
    """Per-label threshold difference between the two halves' fits (per-label rules only)."""
    a, b = (fitted[f"applied_to_fold_{f}"].get("thr") for f in (0, 1))
    if a is None or b is None:
        return None
    d = np.abs(np.asarray(a) - np.asarray(b))
    meas = np.array(spec.measurable)
    return {
        "median_abs_diff": float(np.median(d[meas])),
        "p90_abs_diff": float(np.quantile(d[meas], 0.9)),
        "share_above_0_05": float((d[meas] > 0.05).mean()),
        "median_threshold": float(
            np.median(np.concatenate([np.asarray(a)[meas], np.asarray(b)[meas]]))
        ),
    }


LOW, HIGH = 0.3, 0.95


def threshold_profile(spec, frame, scores: np.ndarray, thr: np.ndarray) -> dict[str, Any]:
    """Distribution of the thresholds actually applied, and where the positive decisions come
    from: decisions made under a threshold < 0.3 or > 0.95, and how many of them are correct."""
    gold = spec.gold(frame)
    pred = M.predict(spec, scores, thr)
    meas = np.array(spec.measurable)
    folds = np.array([T.creator_fold(c) for c in frame.creator_pid])
    per_label = []  # one applied threshold per (fold, label) when the rule is per-label
    for f in (0, 1):
        rows = thr[folds == f]
        if len(rows) and np.allclose(rows, rows[0]):
            per_label.append(rows[0][meas])
    out: dict[str, Any] = {}
    if per_label:
        t = np.concatenate(per_label)
        out["per_label_thresholds"] = {
            "min": float(t.min()), "median": float(np.median(t)), "max": float(t.max()),
            "share_below_0_3": float((t < LOW).mean()), "share_above_0_95": float((t > HIGH).mean()),
        }  # fmt: skip
    n_pred = int(pred.sum())
    for name, sel in (("below_0_3", thr < LOW), ("above_0_95", thr > HIGH)):
        made = pred & sel
        out[f"predictions_threshold_{name}"] = {
            "count": int(made.sum()),
            "share_of_predictions": float(made.sum() / max(n_pred, 1)),
            "precision": float((made & gold).sum() / max(made.sum(), 1)),
        }
    out["predictions"] = n_pred
    return out


def compare_rules(spec, frame, scores: np.ndarray) -> dict[str, Any]:
    out: dict[str, Any] = {}
    mats = {}
    for rule in RULES:
        thr, fitted = cross_fit_rule(rule, spec, frame, scores)
        mats[rule] = thr
        ev = M.evaluate(spec, frame, scores, thr)
        pooled = ev["subsets"]["pooled"]
        out[rule] = {
            "threshold_profile": threshold_profile(spec, frame, scores, thr),
            "macro_f1": pooled["macro_f1"],
            "micro_f1": pooled["micro_f1"],
            "platform_mean_macro_f1": ev["subsets"].get("platform_mean", {}).get("macro_f1"),
            "stability": stability(fitted, spec),
            "fitted": {
                k: {kk: vv for kk, vv in v.items() if kk in ("kappa", "k", "m", "thr_global")}
                for k, v in fitted.items()
            },
        }
    for rule in RULES[1:]:
        d = M.paired_difference(
            spec, frame, scores, scores, mats[rule], mats["per_label"], metric="macro_f1"
        )
        out[rule]["minus_per_label"] = d["subsets"]["pooled"]
    out["winner"] = max(RULES, key=lambda r: out[r]["macro_f1"]["value"])
    return out


def main() -> None:
    """Compare the rules for C2's single best, A and best B on tags and format (validation)."""
    import json

    from app.ml.training.content_understanding.experiments.phase3 import ROOT
    from app.ml.training.content_understanding.experiments.phase6 import run as P6

    base = P6.load_base()
    res: dict[str, Any] = {}
    for dim in ("subject_tags", "editorial_format"):
        from app.ml.training.content_understanding.experiments.labels import spec

        s = spec(dim)
        fin = P6.finalists(dim)
        res[dim] = {}
        for name in ("C2", "A", "B"):
            sc, _, val = P6.system_scores(fin[name], base, dim)
            res[dim][name] = {"run": fin[name][1], **compare_rules(s, val, sc)}
            print(
                json.dumps(
                    {
                        dim: {
                            name: {
                                r: round(res[dim][name][r]["macro_f1"]["value"], 4) for r in RULES
                            }
                        }
                    }
                ),
                flush=True,
            )
    out = ROOT / "data/content_understanding/phase6/decision_rules.json"
    out.write_text(json.dumps(res, indent=1, default=float) + "\n")
    L = [
        "# Decision rules for tags and formats (validation, D141)",
        "",
        "Stored validation scores, 2-fold creator cross-fitting (each half uses the rule fitted on "
        "the other half); macro-F1 over measurable labels with the Phase 3 metrics (format keeps its "
        "2-label cap). Δ = rule − per-label thresholds, paired creator bootstrap (p from 1,000 "
        "resamples). Threshold stability: |threshold fitted on half 0 − fitted on half 1| per "
        "measurable label.",
        "",
    ]
    for dim, systems in res.items():
        L += [f"## {dim}", "", "| System | Rule | Macro-F1 [95% CI] | Micro-F1 | Δ vs per-label | Fitted | Threshold stability (median / p90 / share > 0.05; median threshold) |",
              "|---|---|---|---|---|---|---|"]  # fmt: skip
        for name, r in systems.items():
            for rule in RULES:
                v = r[rule]
                mf = v["macro_f1"]
                dd = v.get("minus_per_label")
                dtxt = (
                    f"{dd['diff']:+.3f} [{dd['ci95'][0]:+.3f}, {dd['ci95'][1]:+.3f}]{' *' if dd['significant'] else ''}"
                    if dd
                    else "—"
                )
                fit = v["fitted"]["applied_to_fold_0"]
                ftxt = (
                    ", ".join(
                        f"{k}={val:.3g}" if isinstance(val, float) else f"{k}={val}"
                        for k, val in fit.items()
                    )
                    or "—"
                )
                st = v["stability"]
                stxt = (
                    f"{st['median_abs_diff']:.3f} / {st['p90_abs_diff']:.3f} / {st['share_above_0_05']:.0%}; {st['median_threshold']:.3f}"
                    if st
                    else "—"
                )
                win = " **winner**" if rule == r["winner"] else ""
                L.append(
                    f"| {name} | {rule}{win} | {mf['value']:.3f} [{mf['ci95'][0]:.3f}, {mf['ci95'][1]:.3f}] | {v['micro_f1']['value']:.3f} | {dtxt} | {ftxt} | {stxt} |"
                )
        L += ["", f"Thresholds applied and where the predictions come from ({dim}):", "",
              "| System | Rule | Per-label thresholds min / median / max (share < 0.3; > 0.95) | Predictions | From threshold < 0.3 (count, share, precision) | From threshold > 0.95 (count, share, precision) |",
              "|---|---|---|---|---|---|"]  # fmt: skip
        for name, r in systems.items():
            for rule in RULES:
                tp = r[rule]["threshold_profile"]
                pl = tp.get("per_label_thresholds")
                pltxt = (
                    f"{pl['min']:.3f} / {pl['median']:.3f} / {pl['max']:.3f} ({pl['share_below_0_3']:.0%}; {pl['share_above_0_95']:.0%})"
                    if pl
                    else "per post (top-k)"
                )
                lo, hi = (
                    tp["predictions_threshold_below_0_3"],
                    tp["predictions_threshold_above_0_95"],
                )
                L.append(
                    f"| {name} | {rule} | {pltxt} | {tp['predictions']:,} | {lo['count']:,}, {lo['share_of_predictions']:.1%}, {lo['precision']:.2f} | {hi['count']:,}, {hi['share_of_predictions']:.1%}, {hi['precision']:.2f} |"
                )
        L.append("")
    (ROOT / "docs/ml/content-understanding/decision_rules_report.md").write_text("\n".join(L))
    print(json.dumps({d: {n: r["winner"] for n, r in v.items()} for d, v in res.items()}))


if __name__ == "__main__":
    main()
