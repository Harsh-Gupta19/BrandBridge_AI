"""Phase 7 runner: creator profiles vs the annotated reference on validation creators.

    python -m app.ml.training.content_understanding.experiments.phase7.run [--c-run RUN_ID]

Systems: best seed-13 Phase 3 A, B, B+ and model C (the chosen final configuration via
--c-run; until then C2's single best, labelled provisional). C has no language head: its
profile uses the Phase 5 char n-gram language model. Probabilities are temperature-calibrated
and abstain thresholds cross-fitted by creator (Phase 5 code). Primary metric: primary-niche
top-1 agreement (protocol section 4; top-2 with it); content-area Jaccard is the key secondary
(D149). Ties (paired creator-bootstrap CI of the difference includes 0) go to the simpler
method, M1 < M2 < M3 < M4. Recency half-life H: chosen on public posts only; if it does not help
there significantly, H = infinity (D150). Validation only.
"""

import argparse
import json
from typing import Any

import numpy as np
import pandas as pd

from app.core import content_policy as policy
from app.ml.training.content_understanding.experiments.labels import spec
from app.ml.training.content_understanding.experiments.phase3 import ROOT, RUNS
from app.ml.training.content_understanding.experiments.phase5 import abstain as AB
from app.ml.training.content_understanding.experiments.phase5 import calibrate as CAL
from app.ml.training.content_understanding.experiments.phase6 import run as P6
from app.ml.training.content_understanding.experiments.phase7 import profiles as PR
from app.ml.training.content_understanding.experiments.runs import INDEX

OUT = ROOT / "data/content_understanding/phase7"
DIMS = ("category", "language", "commercial_intent")
MIN_POSTS = policy.MIN_COMPLETED_POSTS  # creators with >= 10 labelled category posts
N_BOOT = 1000
STABILITY_N = (5, 10, 20, 50)
STABILITY_DRAWS = 20


# ---------- inputs ----------


def systems(c_run: str | None) -> dict[str, dict[str, tuple]]:
    """name -> dim -> run reference."""
    out = {fam: {d: ("p3", P6.best_p3(d, fam).run_id) for d in DIMS} for fam in ("A", "B", "B+")}
    idx = pd.read_parquet(P6.C_RUNS / INDEX)
    if c_run is None:
        g = idx[(idx.approach == "C") & (idx.variant == "C2") & (idx.status == "done")]
        c_run = g.loc[g.primary_value.astype(float).idxmax()].run_id
    lang = pd.read_parquet(RUNS / INDEX)
    lang = lang[(lang.phase == "p5") & (lang.approach == "L") & (lang.variant == "char_lr")
                & (lang.status == "done")]  # fmt: skip
    out["C"] = {
        "category": ("c", c_run),
        "commercial_intent": ("c", c_run),
        "language": ("p3", lang.loc[lang.primary_value.astype(float).idxmax()].run_id),
    }
    return out


def build_posts(base, ref, dim: str) -> PR.Posts:
    s = spec(dim)
    scores, _, val = P6.system_scores(ref, base, dim)
    gold = s.gold(val)
    w = val.sample_weight.to_numpy(float)
    cr = val.creator_pid.to_numpy()
    cal, _ = CAL.cross_fit_temperature(scores, gold, w, cr)
    tau, _ = AB.cross_fit_tau(cal.max(1), w, cr)
    dates = pd.to_datetime(val.published_at, utc=True)
    latest = dates.groupby(val.creator_pid.to_numpy()).transform("max")
    age = (latest - dates).dt.total_seconds().to_numpy() / 86400.0
    p = PR.Posts(list(s.labels), cr, cal, gold, w, age, cal.max(1) < tau)
    p.provenance = val.data_provenance.to_numpy()
    p.platform = val.platform.to_numpy()
    p.label_source = val.label_source_pre_freeze.to_numpy()
    return p


def subset(p: PR.Posts, mask: np.ndarray) -> PR.Posts:
    q = PR.Posts(p.labels, p.creator[mask], p.probs[mask], p.gold[mask], p.prose_weight[mask],
                 p.age_days[mask], p.abstain[mask])  # fmt: skip
    for k in ("provenance", "platform", "label_source"):
        setattr(q, k, getattr(p, k)[mask])
    return q


# ---------- profiles and per-creator metrics ----------


def predicted(p: PR.Posts, method: str, H):
    mat, scalar = PR.post_weights(p, method, H)
    return PR.shares(mat, scalar, p.creator), PR.posts_per_creator(p.creator, scalar)


def reference(p: PR.Posts):
    onehot = np.zeros_like(p.probs)
    ok = p.gold >= 0
    onehot[np.flatnonzero(ok), p.gold[ok]] = 1.0
    return PR.shares(onehot, ok.astype(float), p.creator), PR.posts_per_creator(
        p.creator, ok.astype(float)
    )


def category_metrics(p: PR.Posts, method: str, H, creators) -> pd.DataFrame:
    (ps, pn), (rs, rn) = predicted(p, method, H), reference(p)
    rows = []
    for c in creators:
        a, b = (
            ps.loc[c].to_numpy() if c in ps.index else np.zeros(len(p.labels)),
            rs.loc[c].to_numpy(),
        )
        ap_, ar = PR.areas(a, pn.get(c, 0), p.labels), PR.areas(b, rn[c], p.labels)
        top_p, top_r = np.argsort(-a), int(np.argmax(b))
        rows.append({
            "creator": c, "top1": float(top_p[0] == top_r), "top2": float(top_r in top_p[:2]),
            "jaccard": PR.jaccard(ap_, ar), "share_mae": float(np.abs(a - b).mean()),
            "share_js": PR.js(a, b),
            **{f"fit:{lab}": (lab in ap_, lab in ar) for lab in p.labels if lab not in policy.EXCLUDED_CATEGORIES},
        })  # fmt: skip
    return pd.DataFrame(rows).set_index("creator")


def language_metrics(p: PR.Posts, method: str, H, creators) -> pd.DataFrame:
    (ps, pn), (rs, rn) = predicted(p, method, H), reference(p)
    rows = []
    for c in creators:
        if c not in rs.index:
            continue
        a = ps.loc[c].to_numpy() if c in ps.index else np.zeros(len(p.labels))
        b = rs.loc[c].to_numpy()
        la, lb = PR.langs(a, pn.get(c, 0), p.labels), PR.langs(b, rn[c], p.labels)
        rows.append({"creator": c, "lang_mae": float(np.abs(a - b).mean()), "lang_js": PR.js(a, b),
                     **{f"r4:{lab}": (lab in la, lab in lb) for lab in p.labels}})  # fmt: skip
    return pd.DataFrame(rows).set_index("creator")


def commercial_metrics(p: PR.Posts, method: str, H, creators) -> pd.DataFrame:
    (ps, _), (rs, _) = predicted(p, method, H), reference(p)
    idx = [p.labels.index(x) for x in PR.SPONSORED]
    rows = []
    for c in creators:
        if c not in rs.index:
            continue
        a = float(ps.loc[c].to_numpy()[idx].sum()) if c in ps.index else 0.0
        b = float(rs.loc[c].to_numpy()[idx].sum())
        rows.append({"creator": c, "sponsored_mae": abs(a - b),
                     "heavy": (a > PR.SPONSORED_HEAVY, b > PR.SPONSORED_HEAVY)})  # fmt: skip
    return pd.DataFrame(rows).set_index("creator")


def evaluate(P: dict[str, PR.Posts], method: str, H, creators) -> pd.DataFrame:
    cat = category_metrics(P["category"], method, H, creators)
    lang = language_metrics(P["language"], method, H, creators)
    com = commercial_metrics(P["commercial_intent"], method, H, creators)
    return cat.join(lang, how="left").join(com, how="left")


SCALARS = (
    "top1",
    "top2",
    "jaccard",
    "share_mae",
    "share_js",
    "lang_mae",
    "lang_js",
    "sponsored_mae",
)


def summarise(df: pd.DataFrame, rng_seed: int = 20261127) -> dict[str, Any]:
    """Means with creator-bootstrap CIs; decision agreement and kappa (category fit, R4, heavy)."""
    rng = np.random.default_rng(rng_seed)
    n = len(df)
    idx = rng.integers(0, n, size=(N_BOOT, n))
    out: dict[str, Any] = {"creators": n}
    for k in SCALARS:
        v = df[k].to_numpy(float)
        ok = ~np.isnan(v)
        boots = np.nanmean(v[idx], axis=1)
        out[k] = {
            "value": float(v[ok].mean()),
            "ci95": [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))],
        }
    for prefix, name in (
        ("fit:", "category_fit"),
        ("r4:", "r4_language"),
        ("heavy", "sponsored_heavy"),
    ):
        cols = [c for c in df.columns if c.startswith(prefix)]
        pairs = [x for c in cols for x in df[c].dropna()]
        if pairs:
            a, b = np.array([x[0] for x in pairs]), np.array([x[1] for x in pairs])
            out[name] = {"agreement": float((a == b).mean()), "kappa": PR.kappa(a, b),
                         "decisions": len(pairs), "positive_rate_reference": float(b.mean())}  # fmt: skip
    return out


def paired(df_a: pd.DataFrame, df_b: pd.DataFrame, key: str = "top1") -> dict[str, Any]:
    common = df_a.index.intersection(df_b.index)
    d = df_a.loc[common, key].to_numpy(float) - df_b.loc[common, key].to_numpy(float)
    rng = np.random.default_rng(20261127)
    boots = d[rng.integers(0, len(d), size=(N_BOOT, len(d)))].mean(1)
    lo, hi = float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))
    return {"diff": float(d.mean()), "ci95": [lo, hi], "significant": bool(lo > 0 or hi < 0)}


def choose_method(per_method: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """Best by top-1; then the simplest method whose top-1 is not significantly lower (D149)."""
    best = max(per_method, key=lambda m: per_method[m]["top1"].mean())
    ties = {m: paired(per_method[best], per_method[m]) for m in per_method}
    chosen = next(m for m in PR.METHODS if m in per_method and not ties[m]["significant"])
    return {"best_by_top1": best, "chosen": chosen, "best_minus_method": ties}


def choose_half_life(P, creators) -> dict[str, Any]:
    """D150: H from public posts only; keep it only if it beats H = infinity there significantly."""
    out: dict[str, Any] = {}
    for prov in ("PUBLIC_OBSERVABLE", "SYNTHETIC"):
        sub = {d: subset(p, p.provenance == prov) for d, p in P.items()}
        enough = sub["category"]
        counts = pd.Series(enough.creator).value_counts()
        cs = sorted(counts[counts >= MIN_POSTS].index)
        res = {str(H): evaluate(sub, "M3", H, cs) for H in PR.HALF_LIVES}
        out[prov] = {
            "creators": len(cs),
            "top1": {k: float(v["top1"].mean()) for k, v in res.items()},
            "vs_infinity": {k: paired(v, res["None"]) for k, v in res.items() if k != "None"},
        }
    pub = out["PUBLIC_OBSERVABLE"]["vs_infinity"]
    good = [k for k, v in pub.items() if v["significant"] and v["diff"] > 0]
    out["chosen"] = None if not good else int(max(good, key=lambda k: pub[k]["diff"]))
    return out


def stability(P, method: str, H, creators_big) -> dict[str, Any]:
    """Top-1 / Jaccard / share MAE when the profile uses only n posts of each creator."""
    p = P["category"]
    rng = np.random.default_rng(20261127)
    rs, rn = reference(p)
    out: dict[str, Any] = {}
    for n in STABILITY_N:
        for mode in ("random", "most_recent"):
            vals = {"top1": [], "jaccard": [], "share_mae": []}
            draws = STABILITY_DRAWS if mode == "random" else 1
            for _ in range(draws):
                keep = np.zeros(len(p.creator), bool)
                for c in creators_big:
                    ix = np.flatnonzero(p.creator == c)
                    pick = (
                        rng.choice(ix, n, replace=False)
                        if mode == "random"
                        else ix[np.argsort(p.age_days[ix])[:n]]
                    )
                    keep[pick] = True
                q = subset(p, keep)
                ps, pn = predicted(q, method, H)
                for c in creators_big:
                    a, b = ps.loc[c].to_numpy(), rs.loc[c].to_numpy()
                    vals["top1"].append(float(np.argmax(a) == np.argmax(b)))
                    vals["jaccard"].append(
                        PR.jaccard(PR.areas(a, pn[c], p.labels), PR.areas(b, rn[c], p.labels))
                    )
                    vals["share_mae"].append(float(np.abs(a - b).mean()))
            out[f"{mode}:{n}"] = {k: float(np.mean(v)) for k, v in vals.items()}
    return out


def creator_slices(P, creators) -> pd.DataFrame:
    p = P["category"]
    f = pd.DataFrame({"creator": p.creator, "platform": p.platform, "provenance": p.provenance,
                      "source": p.label_source})  # fmt: skip
    g = f.groupby("creator")
    n = g.size()
    lang_ref, _ = reference(P["language"])
    main_lang = lang_ref.idxmax(axis=1).map(lambda j: P["language"].labels[j])
    return pd.DataFrame({
        "platform": g.platform.agg(lambda s: s.mode()[0]),
        "provenance": g.provenance.agg(lambda s: s.mode()[0]),
        "label source": g.source.agg(lambda s: s.mode()[0]),
        "size": pd.cut(n, [0, 49, np.inf], labels=["10-49", "50+"]).astype(str),
        "main language": main_lang,
    }).loc[creators]  # fmt: skip


def run(c_run: str | None) -> dict[str, Any]:
    base = P6.load_base()
    res: dict[str, Any] = {"systems": {}, "provisional_c": c_run is None}
    for name, refs in systems(c_run).items():
        P = {d: build_posts(base, refs[d], d) for d in DIMS}
        counts = pd.Series(P["category"].creator).value_counts()
        creators = sorted(counts[counts >= MIN_POSTS].index)
        hl = choose_half_life(P, creators)
        H = hl["chosen"]
        per_method = {m: evaluate(P, m, H, creators) for m in PR.METHODS}
        choice = choose_method(per_method)
        chosen = choice["chosen"]
        big = sorted(counts[counts >= 50].index)
        sl = creator_slices(P, creators)
        df = per_method[chosen]
        slices = {
            col: {str(v): {"creators": int((sl[col] == v).sum()),
                           "top1": float(df.loc[sl.index[sl[col] == v], "top1"].mean()),
                           "jaccard": float(df.loc[sl.index[sl[col] == v], "jaccard"].mean())}
                  for v in sorted(sl[col].dropna().unique())}
            for col in sl.columns
        }  # fmt: skip
        res["systems"][name] = {
            "runs": {d: r[1] for d, r in refs.items()},
            "half_life": hl,
            "methods": {m: summarise(per_method[m]) for m in PR.METHODS},
            # D156: headline on creators whose posts are mostly public (synthetic / AI-finalised
            # creators sit at a ceiling)
            "methods_public": {
                m: summarise(per_method[m].loc[sl.index[sl["provenance"] == "PUBLIC_OBSERVABLE"]])
                for m in PR.METHODS
            },
            "choice": choice,
            "stability": {
                "M1": stability(P, "M1", None, big),
                chosen: stability(P, chosen, H, big),
                "creators": len(big),
            },  # fmt: skip
            "slices": slices,
        }
        print(
            json.dumps(
                {
                    name: {
                        m: round(res["systems"][name]["methods"][m]["top1"]["value"], 3)
                        for m in PR.METHODS
                    },
                    "chosen": chosen,
                    "H": H,
                }
            ),
            flush=True,
        )
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=float) + "\n")
    return res


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--c-run", help="the chosen C run (final configuration, seed 13)")
    a = p.parse_args(argv)
    run(a.c_run)


if __name__ == "__main__":
    main()
