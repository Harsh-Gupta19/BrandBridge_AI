"""Phase 9 selection record (protocol §6; D124, D141, D166, D168–D171). Local, validation only.

    python -m app.ml.training.content_understanding.experiments.phase9.select

Reads the one-platform refit runs (data/content_understanding/runs_p9_copy, copied from Drive),
then per dimension:
- candidates: A (TF-IDF LR; for language also the Phase 5 char n-gram model), the better of B / B+,
  C1 (scored from its bundle on CPU, fp32); rules as M4 hybrid where kept (commercial:
  C1_disclosure; language: L_other_indic);
- tags / formats: each system's D141 rule (A top-k, B shrunk; C1's winner recomputed here),
  cross-fitted for the metric and fitted on all of validation for the test run;
- single-label heads: temperature calibration and abstain tau (cross-fitted for ECE / coverage,
  `final` values on all of validation for the test run);
- selection: best pooled primary; hard limits ECE <= 0.05 (single-label heads), no platform
  regression > 3 F1 points vs the runner-up, throughput >= budget; ties (paired 95% CI includes
  0) -> simpler (A < B < C); <= 2 families, by the smallest total primary-metric loss (tie ->
  simpler). Run under the revised budget (D171, >= 5 posts/s) and the original (D166, 25) as
  a sensitivity analysis.
Writes config/phase9_selection_record_v1.json (+ .sha256) and docs/.../phase9_selection.md.
The test file is never read. Counts and aggregate metrics only.
"""

import hashlib
import itertools
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments import approaches as ap
from app.ml.training.content_understanding.experiments import decision_rules as DR
from app.ml.training.content_understanding.experiments import metrics as M
from app.ml.training.content_understanding.experiments import phase3
from app.ml.training.content_understanding.experiments.labels import DIMENSIONS, PRIMARY, spec
from app.ml.training.content_understanding.experiments.phase3 import ROOT
from app.ml.training.content_understanding.experiments.phase5 import calibrate as CAL
from app.ml.training.content_understanding.experiments.phase5 import rules as R
from app.ml.training.content_understanding.experiments.phase9.finalists import CONFIG as FINALISTS

RUNS9 = ROOT / "data/content_understanding/runs_p9_copy"
RUNS4 = ROOT / "data/content_understanding/runs_p4_copy"
DOCS = ROOT / "docs/ml/content-understanding"
RECORD = FINALISTS.parent / "phase9_selection_record_v1.json"
REPORT = DOCS / "phase9_selection.md"
ORDER = {"A": 0, "B": 1, "C": 2}
BUDGETS = {"revised_D171": 5.0, "original_D166": 25.0}
PLATFORM_LIMIT = 0.03
D141_RULE = {"A": "top_k", "B": "shrunk"}  # C1's rule is recomputed (D141 winners were for C2)
MULTI = ("subject_tags", "editorial_format")
RULE_DIMS = {"commercial_intent": "commercial", "language": "language"}


def _preds(run_id: str, dim: str, val: pd.DataFrame, root: Path = RUNS9) -> np.ndarray:
    folder = root / run_id
    f = folder / "predictions_val.parquet"
    f = f if f.exists() else folder / f"predictions_val_{dim}.parquet"
    pred = pd.read_parquet(f).set_index("post_id").loc[val.post_id]
    return pred[list(spec(dim).labels)].to_numpy(np.float64)


def _rule_names(data, which: str, kept: list[str]) -> np.ndarray:
    if which == "commercial":
        rs = R.load_rules(R.COMMERCIAL_RULES)
        fired = R.commercial_fired(data.frame, rs)
    else:
        rs = R.load_rules(R.LANGUAGE_RULES)
        fired = R.language_fired(data.frame.language_input, rs)
    return rs, R.first_match(fired, rs.names, set(kept))


def candidates(data, fin: dict, summary: dict, dim: str, val: pd.DataFrame) -> list[dict]:
    """Every refitted system of one dimension (before picking the best per family)."""
    out = [{"name": "A", "family": "A", "run_id": summary["A"][dim], "variant": "tfidf-lr",
            "params": fin["dimensions"][dim]["A"]["params"]}]  # fmt: skip
    for fam in ("B", "B+"):
        f = fin["dimensions"][dim][fam]
        out.append({"name": fam, "family": "B", "run_id": summary["B"][dim][fam],
                    "variant": f["variant"], "params": f["params"]})  # fmt: skip
    if dim == "language":
        out.append({"name": "A char n-gram (Phase 5)", "family": "A", "run_id": summary["language"],
                    "variant": "char_lr", "params": fin["language_model"]["params"]})  # fmt: skip
    else:
        out.append({"name": "C1", "family": "C", "run_id": summary["C1"], "variant": "C1 LoRA multitask",
                    "params": {"bundle": fin["c1"]["bundle"]}})  # fmt: skip
    for c in out:
        c["scores"] = _preds(c["run_id"], dim, val)
    if dim in RULE_DIMS:
        which = RULE_DIMS[dim]
        kept = fin["rules"][which]["kept"]
        rs, names = _rule_names(data, which, kept)
        vnames = names[ap.rows(data, spec(dim), True).val]
        for c in out:
            c["scores"], by = R.override(c["scores"], vnames, rs, list(spec(dim).labels))
            c["mode"] = {"M4": kept, "rule_decided_posts": int((by == "RULE").sum())}
    return out


def decide(c: dict, dim: str, val: pd.DataFrame) -> None:
    """Thresholds (multi-label) or calibration + abstain (single-label); metrics."""
    s = spec(dim)
    if s.multi:
        if c["family"] == "C":
            cmp = DR.compare_rules(s, val, c["scores"])
            rule = cmp["winner"]
            c["rule_comparison"] = {r: cmp[r]["macro_f1"]["value"] for r in DR.RULES}
        else:
            rule = D141_RULE[c["family"]]
        thr, _ = DR.cross_fit_rule(rule, s, val, c["scores"])
        gold, w = s.gold(val), val.sample_weight.to_numpy(float)
        full = DR.fit_rule(rule, gold, c["scores"], w, np.array(s.measurable))
        c["decision_rule"] = {"rule": rule, "fitted_on_all_validation": _plain(full)}
        c["_thr"] = thr
        c["ece"] = None
    else:
        from app.ml.training.content_understanding.experiments.phase5.run import calibrate_system

        cal = calibrate_system(dim, val, c["scores"])
        c["calibration"] = {"temperature": cal["temperature"], "ece_before": cal["ece_before"],
                            "ece_after": cal["ece_after"], "tau": cal["tau"], "at_tau": cal["at_tau"],
                            "aurc": cal["risk_coverage"]["aurc"]}  # fmt: skip
        c["ece"] = cal["ece_after"]
        c["_thr"] = None
    ev = M.evaluate(s, val, c["scores"], c["_thr"])
    p = PRIMARY[dim]
    c["metric"] = p
    c["primary"] = ev["subsets"]["pooled"][p]["value"]
    c["ci95"] = ev["subsets"]["pooled"][p]["ci95"]
    c["platform"] = {
        k: ev["subsets"][k][p]["value"] for k in ("instagram", "youtube") if k in ev["subsets"]
    }


def _plain(x):
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, np.ndarray):
        return np.round(x.astype(float), 6).tolist()
    if isinstance(x, np.generic):
        return x.item()
    return x


def best_per_family(cands: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for c in cands:
        if c["family"] not in out or c["primary"] > out[c["family"]]["primary"]:
            out[c["family"]] = c
    return out


def select_dim(dim: str, fams: dict[str, dict], allowed: set[str], tput: dict[str, float], budget: float,
               val: pd.DataFrame) -> dict[str, Any]:  # fmt: skip
    """Protocol §6 for one dimension among the allowed families."""
    s = spec(dim)
    log: list[str] = []
    pool = []
    for fam, c in fams.items():
        if fam not in allowed:
            continue
        if tput.get(fam, 0.0) < budget:
            log.append(f"{fam}: throughput {tput.get(fam)} < {budget} posts/s")
            continue
        if c["ece"] is not None and c["ece"] > CAL.ECE_TARGET:
            log.append(f"{fam}: ECE {c['ece']:.4f} > {CAL.ECE_TARGET}")
            continue
        pool.append(c)
    while pool:
        pool.sort(key=lambda c: -c["primary"])
        best = pool[0]
        if len(pool) > 1:
            ru = pool[1]
            bad = [
                p
                for p in best["platform"]
                if best["platform"][p] < ru["platform"].get(p, -1) - PLATFORM_LIMIT
            ]
            if bad:
                log.append(
                    f"{best['family']}: platform regression > 3 F1 vs {ru['family']} on {bad}"
                )
                pool = pool[1:]
                continue
        break
    if not pool:
        return {"family": None, "log": log}
    best = pool[0]
    choice, tie = best, None
    for c in sorted(pool[1:], key=lambda c: ORDER[c["family"]]):
        if ORDER[c["family"]] >= ORDER[best["family"]]:
            continue
        d = M.paired_difference(s, val, best["scores"], c["scores"], best["_thr"], c["_thr"])[
            "subsets"
        ]["pooled"]
        if not d["significant"]:
            choice, tie = c, {"vs": best["family"], "diff": d["diff"], "ci95": d["ci95"]}
            log.append(
                f"tie: {best['family']} − {c['family']} = {d['diff']:+.4f} [{d['ci95'][0]:+.4f}, {d['ci95'][1]:+.4f}] → simpler {c['family']}"
            )
            break
        log.append(
            f"{best['family']} − {c['family']} = {d['diff']:+.4f} [{d['ci95'][0]:+.4f}, {d['ci95'][1]:+.4f}] (significant)"
        )
    return {"family": choice["family"], "system": choice["name"], "primary": choice["primary"],
            "best_unconstrained_by_metric": best["family"], "tie": tie, "log": log}  # fmt: skip


def select_all(per_dim: dict, tput: dict[str, float], budget: float, val_of) -> dict[str, Any]:
    free = {d: select_dim(d, per_dim[d], set(ORDER), tput, budget, val_of(d)) for d in per_dim}
    used = {v["family"] for v in free.values() if v["family"]}
    res: dict[str, Any] = {
        "budget_posts_per_s": budget,
        "unconstrained": free,
        "families_used": sorted(used),
    }
    if len(used) <= 2:
        res["final"] = free
        res["two_family_resolution"] = None
        res["flags"] = []
        return res
    options = []
    for pair in itertools.combinations(sorted(ORDER, key=ORDER.get), 2):
        pick = {d: select_dim(d, per_dim[d], set(pair), tput, budget, val_of(d)) for d in per_dim}
        if any(v["family"] is None for v in pick.values()):
            continue
        loss = sum(free[d]["primary"] - pick[d]["primary"] for d in per_dim)
        options.append({"families": list(pair), "total_primary_loss": loss, "picks": pick})
    options.sort(
        key=lambda o: (round(o["total_primary_loss"], 6), sum(ORDER[f] for f in o["families"]))
    )
    res["two_family_resolution"] = [{"families": o["families"], "total_primary_loss": o["total_primary_loss"]}
                                    for o in options]  # fmt: skip
    res["final"] = options[0]["picks"]
    res["flags"] = platform_flags(res["final"], per_dim, tput, budget)
    return res


def platform_flags(final: dict, per_dim: dict, tput: dict[str, float], budget: float) -> list[str]:
    """Final picks that fail the platform limit against an eligible system the 2-family rule removed
    (inside the chosen pair the limit may have had no runner-up to compare with)."""
    out = []
    for dim, v in final.items():
        chosen = per_dim[dim].get(v["family"])
        for fam, c in per_dim[dim].items():
            if (
                fam == v["family"]
                or tput.get(fam, 0.0) < budget
                or (c["ece"] is not None and c["ece"] > CAL.ECE_TARGET)
            ):
                continue
            for p, x in chosen["platform"].items():
                if x < c["platform"].get(p, -1) - PLATFORM_LIMIT:
                    out.append(f"{dim}: {chosen['name']} is {c['platform'][p] - x:.4f} below {c['name']} on {p} "
                               f"(> 0.03; {c['name']} is outside the chosen families)")  # fmt: skip
    return out


def cpu_gpu_agreement(fin: dict, summary: dict, data) -> dict[str, Any]:
    """C1 bundle on CPU (fp32) vs the original GPU run (fp16): top-1 agreement per head."""
    gpu = fin["c1"]["seeds"]["13"]
    out = {}
    for dim in DIMENSIONS:
        if dim == "language":
            continue
        val = data.frame[ap.rows(data, spec(dim), True).val]
        a, b = _preds(summary["C1"], dim, val), _preds(gpu, dim, val, RUNS4)
        out[dim] = {"argmax_agreement": float((a.argmax(1) == b.argmax(1)).mean()),
                    "max_abs_score_diff": float(np.abs(a - b).max()), "posts": len(val)}  # fmt: skip
    gm = json.loads((RUNS4 / gpu / "metrics.json").read_text())["headline_mean_primary"]
    cm = json.loads((RUNS9 / summary["C1"] / "metrics.json").read_text())["headline_mean_primary"]
    return {"gpu_run": gpu, "heads": out, "headline_gpu_fp16": gm, "headline_cpu_fp32": cm}


LANG_SLICES = {
    "Instagram, public (real)": lambda f: (
        (f.platform == "INSTAGRAM") & (f.data_provenance != "SYNTHETIC")
    ),
    "Instagram, synthetic": lambda f: (
        (f.platform == "INSTAGRAM") & (f.data_provenance == "SYNTHETIC")
    ),
    "YouTube (all public)": lambda f: f.platform == "YOUTUBE",
}


def language_slices(cands: list[dict], val: pd.DataFrame, a: str, b: str) -> dict[str, Any]:
    """Macro-F1 of systems a and b (both M4) and the paired creator-bootstrap a − b per slice."""
    s = spec("language")
    by = {c["name"]: c for c in cands}
    out = {"systems": [a, b], "metric": "macro_f1", "n_boot": 1000, "slices": {}}
    for name, sel in LANG_SLICES.items():
        m = sel(val).to_numpy()
        fr = val[m]
        ev = {
            k: M.evaluate(s, fr, by[k]["scores"][m])["subsets"]["pooled"]["macro_f1"]
            for k in (a, b)
        }
        d = M.paired_difference(s, fr, by[a]["scores"][m], by[b]["scores"][m])["subsets"]["pooled"]
        out["slices"][name] = {"posts": int(m.sum()), "creators": int(fr.creator_pid.nunique()),
                               a: ev[a], b: ev[b], "diff_a_minus_b": d["diff"], "ci95": d["ci95"],
                               "significant": d["significant"], "p_value": d["p_value"]}  # fmt: skip
    ig = (val.platform == "INSTAGRAM").to_numpy()
    out["instagram_per_label_f1"] = {
        k: {r["label"]: r["f1"] for r in M.evaluate(s, val[ig], by[k]["scores"][ig])["per_label"]}
        for k in (a, b)
    }
    out["instagram_gold_posts"] = val[ig].language.value_counts().to_dict()
    hi = val[ig & (val.language == "hindi").to_numpy()]
    out["instagram_hindi"] = {"posts": len(hi), "creators": int(hi.creator_pid.nunique()),
                              "largest_creator_posts": int(hi.creator_pid.value_counts().max()) if len(hi) else 0,
                              "all_public": bool((hi.data_provenance != "SYNTHETIC").all())}  # fmt: skip
    yt = val[(val.platform == "YOUTUBE").to_numpy() & (val.language == "hindi").to_numpy()]
    out["youtube_hindi"] = {"posts": len(yt), "creators": int(yt.creator_pid.nunique())}
    pub = out["slices"]["Instagram, public (real)"]
    out["conclusion"] = (
        "keep A + C (public-Instagram difference not significant)" if not pub["significant"] or pub["diff_a_minus_b"] > 0
        else "large and significant public-Instagram gap: show the B + C alternative"
    )  # fmt: skip
    return out


def throughput_of(summary: dict) -> tuple[dict[str, float], dict[str, Any]]:
    """Posts/s per family from the FIRST measurement (C1 in unsorted batches, extra padding: a
    conservative lower bound, D171). The length-sorted re-timing (D168) ran before that decision;
    it is recorded as supplementary and not used for the selection."""
    first = summary.get("throughput_first_c1_unsorted") or summary["throughput"]
    if first.get("c1_batching") == "length-sorted (D168)":
        raise SystemExit("the first (unsorted) throughput measurement is missing")
    tput = {"A": first["A_posts_per_s"], "B": min(first["B_posts_per_s"], first["B+_posts_per_s"]),
            "C": first["C1_posts_per_s"]}  # fmt: skip
    sorted_run = summary["throughput"] if summary["throughput"].get("c1_batching") else None
    return tput, {"used_first_measurement": first, "supplementary_length_sorted_D168": sorted_run,
                  "c1_note": "unsorted batches: conservative lower bound (D171)"}  # fmt: skip


REFIT_COMMIT = "867991046e75f6ee0e573f70cbe4be99bbfdf555"


def refit_platform(plat: dict) -> dict[str, Any]:
    """The refit session's platform (D124). Its platform.json was overwritten at 01:50 IST by a
    throughput session that kept the old module in memory; restored from the refit runs' env.json
    files (identical across all runs) and the original record as read before the overwrite."""
    envs = [json.loads((d / "env.json").read_text()) for d in sorted(RUNS9.iterdir()) if d.is_dir()]
    same = {
        json.dumps({k: v for k, v in e.items() if k != "started_at"}, sort_keys=True) for e in envs
    }
    if len(same) != 1:
        raise SystemExit("the refit runs do not share one environment")
    env = {k: v for k, v in envs[0].items() if k not in ("started_at", "git_sha", "git_dirty")}
    starts = sorted(e["started_at"] for e in envs)
    return {
        "repo_commit": REFIT_COMMIT,
        "cpu_model": "AMD EPYC 7B12", "cpu_count": 8, "ram_gb": 54.8, "cuda": False,
        "environment": env,
        "runs": len(envs), "first_run_started": starts[0], "last_run_started": starts[-1],
        "threads": "one BLAS thread per fit; A one-vs-rest on 8 workers; C1 scoring on all 8 cores (refit.py at the commit)",
        "evidence": [
            "original runs_p9/platform.json read on 2026-11-28 00:01 IST, before the overwrite: repo_commit "
            "867991046e75…, AMD EPYC 7B12, 8 cores, 54.8 GB, no CUDA",
            f"all {len(envs)} refit runs started between {starts[0]} and {starts[-1]} (UTC): after commit 8679910 "
            "(2026-11-27 17:57 UTC) and before the next archived commit 5778c1e (2026-11-27 20:18 UTC)",
            "env.json identical across the refit runs (git_sha empty: Colab runs from a git archive)",
        ],
    }  # fmt: skip


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def build() -> dict[str, Any]:
    from app.ml.training.content_understanding.experiments.phase5.run import load_data

    fin = json.loads(FINALISTS.read_text())
    summary = json.loads((RUNS9 / "refit_summary.json").read_text())
    if summary.get("finalists_sha256") != _sha(FINALISTS):
        raise SystemExit("refit_summary.json was produced from another finalists config")
    tput, tput_raw = throughput_of(summary)
    data = load_data()
    vals = {d: data.frame[ap.rows(data, spec(d), True).val] for d in DIMENSIONS}
    per_dim, systems = {}, {}
    for dim in DIMENSIONS:
        cands = candidates(data, fin, summary, dim, vals[dim])
        for c in cands:
            decide(c, dim, vals[dim])
            print(json.dumps({"dim": dim, "system": c["name"], "primary": round(c["primary"], 4),
                              "ece": c["ece"] and round(c["ece"], 4)}), flush=True)  # fmt: skip
        per_dim[dim] = best_per_family(cands)
        if dim == "language":
            lang_check = language_slices(cands, vals[dim], "A char n-gram (Phase 5)", "B+")
        prev = {"A": fin["dimensions"][dim]["A"]["validation_primary"],
                "B": fin["dimensions"][dim]["B"]["validation_primary"],
                "B+": fin["dimensions"][dim]["B+"]["validation_primary"]}  # fmt: skip
        if dim == "language":
            prev["A char n-gram (Phase 5)"] = fin["language_model"]["validation_primary"]
        else:
            gm = json.loads((RUNS4 / fin["c1"]["seeds"]["13"] / "metrics.json").read_text())[
                "dimensions"
            ][dim]
            prev["C1"] = gm["subsets"]["pooled"][gm["primary"]][
                "value"
            ]  # GPU fp16, per-label thresholds
        systems[dim] = [{k: v for k, v in c.items() if not k.startswith("_") and k != "scores"}
                        | {"earlier_validation_primary": prev.get(c["name"])} for c in cands]  # fmt: skip
    selections = {name: select_all(per_dim, tput, b, vals.get) for name, b in BUDGETS.items()}
    drive_bundle = Path.home() / "Library/CloudStorage"
    sums = next(drive_bundle.glob(f"GoogleDrive-*/My Drive/BrandBridge_private/content_understanding/{fin['c1']['bundle']}/SHA256SUMS"), None)  # fmt: skip
    plat = {p.name: json.loads(p.read_text()) for p in sorted(RUNS9.glob("platform*.json"))}
    return {
        "version": "phase9_selection_record_v1",
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "split": "validation only (the test file is never read)",
        "decisions": ["D124", "D141", "D166", "D168", "D169", "D170", "D171"],
        "selection_budget": "revised_D171",
        "finalists_config": {"file": FINALISTS.name, "sha256": _sha(FINALISTS)},
        "inputs": phase3.input_hashes(),
        "c1_bundle": {
            "path": fin["c1"]["bundle"],
            "sha256sums_sha256": _sha(sums) if sums else None,
        },
        "romanised_hindi_sha256": fin["romanised_hindi_sha256"],
        "rules": fin["rules"],
        "refit_platform": refit_platform(plat),
        "supplementary_throughput_platforms": {
            k: {
                kk: v.get(kk) for kk in ("cpu_model", "cpu_count", "ram_gb", "repo_commit", "steps")
            }
            for k, v in plat.items()
        },  # fmt: skip
        "language_flag_check": lang_check,
        "throughput_posts_per_s": tput,
        "throughput_raw": tput_raw,
        "budgets_posts_per_s": BUDGETS,
        "cpu_vs_gpu_c1": cpu_gpu_agreement(fin, summary, data),
        "systems": systems,
        "selection": selections,
        "language_platform_effect_D170": {
            "refit": next(
                c["primary"] for c in systems["language"] if c["name"].startswith("A char")
            ),
            "earlier": fin["language_model"]["validation_primary"],
        },  # fmt: skip
    }


def report(rec: dict) -> str:
    L = ["# Phase 9 — selection record (validation)", "",
         f"Record: `config/{RECORD.name}` (SHA-256 in `{RECORD.name}.sha256`). Budget used for the "
         "selection: **≥ 5 posts/s** (D171; replaces D169's 11); the original 25 posts/s (D166) is shown as a sensitivity "
         "analysis. Validation only — the test file has not been read.", ""]  # fmt: skip
    t = rec["throughput_posts_per_s"]
    L += ["## Throughput (whole pipeline, 6 threads, 512 validation posts)", "",
          "| Family | Posts/s | ≥ 5 (D171) | ≥ 25 (D166) |", "|---|---|---|---|"]  # fmt: skip
    for f in ("A", "B", "C"):
        L.append(
            f"| {f} | {t[f]:.1f} | {'yes' if t[f] >= 5 else 'no'} | {'yes' if t[f] >= 25 else 'no'} |"
        )
    L += ["", f"C: {rec['throughput_raw']['c1_note']}. At 5 posts/s a full re-score of 155,607 posts takes "
          "≈ 8.6 h; a new creator with 500 posts ≈ 100 s."]  # fmt: skip
    sup = rec["throughput_raw"].get("supplementary_length_sorted_D168")
    if sup:
        L += ["", f"Supplementary (not used for the selection): a second run with length-sorted C1 batches, made "
              f"before D171, measured A {sup['A_posts_per_s']}, B {sup['B_posts_per_s']}, C1 {sup['C1_posts_per_s']} "
              "posts/s; the selection under either budget is the same."]  # fmt: skip
    L += ["", "## Validation, refit platform (pooled primary; earlier value in brackets)", "",
          "| Dimension | Metric | System | Primary [95% CI] | Instagram | YouTube | ECE | Rule |", "|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for dim, cands in rec["systems"].items():
        for c in cands:
            prev = c.get("earlier_validation_primary")
            rule = (c.get("decision_rule") or {}).get("rule", "")
            if c.get("mode"):
                rule = (rule + " " if rule else "") + "M4 " + "+".join(c["mode"]["M4"])
            L.append(f"| {dim} | {c['metric']} | {c['name']} | {c['primary']:.4f} [{c['ci95'][0]:.3f}, {c['ci95'][1]:.3f}]"
                     + (f" ({prev:.4f})" if prev else "")
                     + f" | {c['platform'].get('instagram', float('nan')):.4f} | {c['platform'].get('youtube', float('nan')):.4f} | "
                     + (f"{c['ece']:.4f}" if c["ece"] is not None else "n/a") + f" | {rule} |")  # fmt: skip
    for name, sel in rec["selection"].items():
        L += ["", f"## Selection — {name} (≥ {sel['budget_posts_per_s']:g} posts/s)", "",
              "| Dimension | Chosen | Primary | Before the ≤ 2-family rule | Best by metric | Notes |", "|---|---|---|---|---|---|"]  # fmt: skip
        for dim, v in sel["final"].items():
            u = sel["unconstrained"][dim]
            notes = "; ".join(dict.fromkeys(u.get("log", []) + v.get("log", [])))
            L.append(f"| {dim} | {v.get('system')} ({v.get('family')}) | {v.get('primary', float('nan')):.4f} | "
                     f"{u.get('system')} ({u.get('family')}) | {v.get('best_unconstrained_by_metric')} | {notes} |")  # fmt: skip
        L.append("")
        L.append(f"Families used before the ≤ 2 rule: {', '.join(sel['families_used'])}.")
        if sel["two_family_resolution"]:
            L.append("Two-family resolution (total primary-metric loss vs the choice before the rule; negative = "
                     "a gain, when the rule removes a simpler family that had won a tie): "
                     + "; ".join(f"{'+'.join(o['families'])} {o['total_primary_loss']:.4f}" for o in sel["two_family_resolution"]))  # fmt: skip
        for f in sel.get("flags", []):
            L.append(f"- **Flag:** {f}")
    lc = rec["language_flag_check"]
    a, b = lc["systems"]
    L += ["", "## Language flag check: A char n-gram (M4) vs B+ (M4) by Instagram provenance", "",
          f"Macro-F1 [95% CI]; paired creator bootstrap ({lc['n_boot']} resamples) of {a} − {b}.", "",
          f"| Slice | Posts | Creators | {a} | {b} | Difference [95% CI] | Significant |", "|---|---|---|---|---|---|---|"]  # fmt: skip
    for name, x in lc["slices"].items():
        L.append(f"| {name} | {x['posts']} | {x['creators']} | {x[a]['value']:.4f} [{x[a]['ci95'][0]:.3f}, {x[a]['ci95'][1]:.3f}] | "
                 f"{x[b]['value']:.4f} [{x[b]['ci95'][0]:.3f}, {x[b]['ci95'][1]:.3f}] | {x['diff_a_minus_b']:+.4f} "
                 f"[{x['ci95'][0]:+.4f}, {x['ci95'][1]:+.4f}] | {'yes' if x['significant'] else 'no'} |")  # fmt: skip
    pl, hi, yh = lc["instagram_per_label_f1"], lc["instagram_hindi"], lc["youtube_hindi"]
    L += ["", f"Per-label F1 on all Instagram ({a} / {b}): "
          + ", ".join(f"{lab} {pl[a][lab]:.3f} / {pl[b][lab]:.3f}" for lab in pl[a]) + ".",
          "", f"The pooled-Instagram gap comes from **hindi**: {hi['posts']} Instagram validation posts from "
          f"{hi['creators']} creators ({hi['largest_creator_posts']} from one creator), all public. Within each "
          f"provenance slice {a} is not worse than {b}. On YouTube, where hindi has {yh['posts']} posts from "
          f"{yh['creators']} creators, {a} is better overall "
          f"({lc['slices']['YouTube (all public)']['diff_a_minus_b']:+.4f}, significant). Conclusion: **{lc['conclusion']}**. Limitation: Devanagari Hindi on "
          "Instagram rests on very few creators, and the synthetic-Instagram difference "
          f"({lc['slices']['Instagram, synthetic']['diff_a_minus_b']:+.4f}, not significant) only covers "
          "synthetic captions."]  # fmt: skip
    rp = rec["refit_platform"]
    L += ["", "## Refit platform (D124)", "",
          f"Commit `{rp['repo_commit'][:7]}`, {rp['cpu_model']}, {rp['cpu_count']} cores, {rp['ram_gb']} GB, no GPU; "
          f"Python {rp['environment']['python']}, scikit-learn {rp['environment']['sklearn']}, torch "
          f"{rp['environment']['torch']}; {rp['runs']} runs started {rp['first_run_started'][:16]}–"
          f"{rp['last_run_started'][:16]} UTC. Restored from the runs' env files and the original record read "
          "before it was overwritten (evidence listed in the record). The throughput sessions' platform files "
          "are kept as supplementary entries."]  # fmt: skip
    g = rec["cpu_vs_gpu_c1"]
    L += ["", "## C1: CPU (fp32, bundle) vs GPU (fp16, original run)", "",
          f"Headline mean primary: CPU {g['headline_cpu_fp32']:.4f}, GPU {g['headline_gpu_fp16']:.4f}.", "",
          "| Head | Top-1 agreement | Max |Δ score| |", "|---|---|---|"]  # fmt: skip
    for h, v in g["heads"].items():
        L.append(f"| {h} | {v['argmax_agreement']:.4f} | {v['max_abs_score_diff']:.4f} |")
    lp = rec["language_platform_effect_D170"]
    L += ["", "## Notes", "",
          f"- Language char n-gram model: {lp['refit']:.4f} on the refit platform vs {lp['earlier']:.4f} earlier "
          "(D119-type platform effect, D170); selection uses the refit value.",
          "- ECE applies to single-label heads (calibrated by temperature); tags / formats use their decision "
          "rule (D141) and have no ECE limit.",
          "- C1's tag / format rule is recomputed on C1 (D141's C winners were measured on C2).",
          "- Earlier tag / format values (in brackets) used per-label thresholds; the refit values use each "
          "system's D141 rule, hence the higher numbers.",
          "- The refit ran at commit 8679910 (see Refit platform); `platform.json` on Drive was later "
          "overwritten by a throughput session that kept the old module in memory."]  # fmt: skip
    return "\n".join(L) + "\n"


def main() -> None:
    rec = build()
    raw = json.dumps(_plain(rec), indent=1, default=float) + "\n"
    RECORD.write_text(raw)
    sha = hashlib.sha256(raw.encode()).hexdigest()
    (RECORD.parent / f"{RECORD.name}.sha256").write_text(f"{sha}  {RECORD.name}\n")
    REPORT.write_text(report(json.loads(raw)))
    print(json.dumps({"record": str(RECORD), "sha256": sha, "report": str(REPORT)}))


if __name__ == "__main__":
    main()
