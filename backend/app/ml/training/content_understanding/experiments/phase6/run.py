"""Phase 6 Part B: B-head ablations, training ablations, slices, confusion matrices, error sheet.

    python -m app.ml.training.content_understanding.experiments.phase6.run --step ablations
    ... --step training | slices | confusion | error_sheet

Validation only (the test file is never read). Input ablations use ONLY the GPU vectors in
data/content_understanding/vectors/phase6_gpu (D133); the language baseline uses the Phase 3 GPU
language vectors (parity with the Phase 6 GPU default: cosine >= 0.9999994). Each dimension uses
its best Phase 3 B head with its parameters unchanged; MLP heads average 3 seeds (13, 14, 15),
the probe is deterministic (D131). Every averaged system is a phase "p6" run in runs_index.parquet.
Differences: ablation − default, paired creator bootstrap, pooled / Instagram / YouTube / YouTube
posts truncated at 256 tokens.
"""

import argparse
import hashlib
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments import approaches as ap
from app.ml.training.content_understanding.experiments import data as D
from app.ml.training.content_understanding.experiments import metrics as M
from app.ml.training.content_understanding.experiments.data import structured
from app.ml.training.content_understanding.experiments.labels import PRIMARY, spec
from app.ml.training.content_understanding.experiments.leaderboard import load_scores
from app.ml.training.content_understanding.experiments.phase3 import (
    DATASET,
    FEATURES,
    ROOT,
    RUNS,
    VECTORS,
    input_hashes,
)
from app.ml.training.content_understanding.experiments.runs import INDEX, Run

OUT = ROOT / "data/content_understanding/phase6"
VEC6 = ROOT / "data/content_understanding/vectors/phase6_gpu"
C_RUNS = ROOT / "data/content_understanding/runs_p4_copy"
SEEDS = (13, 14, 15)
MODEL_DIMS = ("category", "subcategory", "subject_tags", "editorial_format", "intent",
              "commercial_intent")  # fmt: skip
INPUT_ABLATIONS = ("len128", "len512", "chunk_pool", "boilerplate_off", "keep_chapter_titles",
                   "keep_legal_lines", "tags_off", "tags_raw", "links_off", "separator")  # fmt: skip
LANGUAGE_ABLATIONS = ("boilerplate_off",)  # language reads the cleaned body only
WEAK_HEADS = ("subcategory", "subject_tags", "intent", "commercial_intent", "language")


# ---------- data ----------


def load_base() -> D.Data:
    data = D.load(DATASET, FEATURES, VECTORS)
    wanted = [c for c in ("truncated_256", "tokens_256") if c not in data.frame.columns]
    frame = data.frame
    if wanted:
        extra = pd.read_parquet(
            FEATURES / "features_trainval.parquet", columns=["post_id", *wanted]
        )
        frame = frame.merge(extra, on="post_id", how="left", validate="one_to_one")
    return D.Data(frame=frame, prior=data.prior, vectors=data.vectors)


def _aligned(folder: Path, kind: str, post_ids) -> np.ndarray:
    idx = pd.read_parquet(folder / "index.parquet").post_id
    pos = pd.Series(np.arange(len(idx)), index=idx)[post_ids].to_numpy()
    return np.load(folder / f"{kind}.npy")[pos].astype(np.float32)


def with_vectors(base: D.Data, variant: str) -> D.Data:
    """`base` with model_input (and language_input, when the variant has it) from phase6_gpu."""
    folder = VEC6 / variant
    vecs = dict(base.vectors)
    vecs["model_input"] = _aligned(folder, "model_input", base.frame.post_id)
    if (folder / "language_input.npy").exists():
        vecs["language_input"] = _aligned(folder, "language_input", base.frame.post_id)
    return D.Data(frame=base.frame, prior=base.prior, vectors=vecs)


def with_frame(base: D.Data, frame: pd.DataFrame) -> D.Data:
    return D.Data(frame=frame, prior=base.prior, vectors=base.vectors)


# ---------- systems ----------


def best_p3(dim: str, family: str) -> pd.Series:
    idx = pd.read_parquet(RUNS / INDEX)
    g = idx[
        (idx.phase == "p3") & (idx.approach == family) & (idx.status == "done")
        & (idx.dimension == dim) & (idx.seed == 13)
    ]  # fmt: skip
    return g.loc[g.primary_value.astype(float).idxmax()]


def head_inputs(data: D.Data, dim: str, plus: bool, drop_prior: bool = False) -> np.ndarray:
    V = data.vectors[ap.text_kind(dim)]
    if not plus:
        return V
    S = structured(data, dim)
    if drop_prior:
        S = S[:, : S.shape[1] - data.prior.shape[1]]  # the 14 hashtag-prior columns come last
    tr = data.split("train")
    return np.hstack([V, (S - S[tr].mean(0)) / (S[tr].std(0) + 1e-6)]).astype(np.float32)


def fit_head(data: D.Data, dim: str, variant: str, params: dict, X: np.ndarray) -> np.ndarray:
    """Seed-averaged validation scores of one B head (probe: one deterministic fit)."""
    s = spec(dim)
    if variant == "probe":
        return ap.linear(s, data, X, {**params, "max_iter": 1000}, 13)["scores"]
    if variant == "mlp":
        return np.mean([ap.mlp(s, data, X, params, seed)["scores"] for seed in SEEDS], axis=0)
    raise ValueError(f"{dim}: Phase 6 ablations use probe or MLP heads, not {variant}")


def record(
    name: str, family: str, dim: str, data: D.Data, cfg: dict, head: str, params: dict, X
) -> str:
    """One averaged system as a p6 run (cross-fitted thresholds for tags / formats). A finished
    run with the same configuration is reused, not refitted."""
    from app.ml.training.content_understanding.experiments.phase3 import _finish

    run = Run.resume_or_start(
        RUNS, phase="p6", approach=family, variant=name, dimension=dim, seed=13,
        config=cfg, inputs=input_hashes(),
    )  # fmt: skip
    if run.is_done():
        return run.run_id
    try:
        scores = fit_head(data, dim, head, params, X)
        _finish(run, family, spec(dim), data, {"scores": scores}, time.time())
    except Exception as exc:
        run.fail(exc)
        raise
    return run.run_id


def input_cfg(row: pd.Series, dim: str, vectors: str) -> dict:
    params = json.loads(row.params)
    seeds = list(SEEDS) if row.variant == "mlp" else [13]
    return {"head": row.variant, **params, "seeds": seeds, "vectors": vectors}


def vectors_name(dim: str, variant: str) -> str:
    if dim == "language" and variant == "default":
        return "frozen_e5_v1/language_input"  # parity with phase6_gpu default >= 0.9999994
    return f"phase6_gpu/{variant}"


def stored(run_id: str, data: D.Data, dim: str):
    val = data.frame[ap.rows(data, spec(dim), True).val]
    return (*load_scores(run_id, val, spec(dim)), val)


P_BOOT = 10_000  # p-values only (D139); intervals stay at the protocol's 1,000 resamples


def _paired(s, frame, sa, sb, ta, tb) -> dict[str, Any]:
    """1,000-resample intervals + p-values from 10,000 resamples (Holm needs p < 0.05 / m)."""
    out = M.paired_difference(s, frame, sa, sb, ta, tb)["subsets"]
    fine = M.paired_difference(s, frame, sa, sb, ta, tb, n_boot=P_BOOT)["subsets"]
    for k in out:
        out[k]["p_value"] = fine[k]["p_value"]
        out[k]["p_boot"] = P_BOOT
    return out


def compare(dim: str, val: pd.DataFrame, a, b) -> dict[str, Any]:
    """a − b (scores, thresholds) on the same posts: pooled / platforms + YouTube truncated."""
    s = spec(dim)
    (sa, ta), (sb, tb) = a, b
    out = _paired(s, val, sa, sb, ta, tb)
    trunc = ((val.platform == "YOUTUBE") & val.truncated_256.fillna(False)).to_numpy()
    if trunc.sum() >= 20:

        def cut(t):
            return t[trunc] if t is not None and np.ndim(t) == 2 else t

        d = _paired(s, val[trunc], sa[trunc], sb[trunc], cut(ta), cut(tb))
        out["youtube_truncated"] = {**d["pooled"], "posts": int(trunc.sum())}
    return out


# ---------- step: input ablations (B heads on phase6_gpu vectors) ----------


def step_ablations(base: D.Data) -> dict[str, Any]:
    res: dict[str, Any] = {"dimensions": {}}
    for dim in (*MODEL_DIMS, "language"):
        row = best_p3(dim, "B")
        params = json.loads(row.params)
        variants = INPUT_ABLATIONS if dim != "language" else LANGUAGE_ABLATIONS
        out: dict[str, Any] = {"head": row.variant, "params": params, "ablations": {}}
        runs = {}
        for name in ("default", *variants):
            data = base if dim == "language" and name == "default" else with_vectors(base, name)
            cfg = input_cfg(row, dim, vectors_name(dim, name))
            X = head_inputs(data, dim, plus=False)
            runs[name] = record(
                f"input_{name}", "B", dim, data, cfg,
                row.variant, params, X,
            )  # fmt: skip
        sb, tb, val = stored(runs["default"], base, dim)
        out["default"] = _value(dim, val, sb, tb)
        for name in variants:
            sa, ta, _ = stored(runs[name], base, dim)
            out["ablations"][name] = {
                "value": _value(dim, val, sa, ta),
                "minus_default": compare(dim, val, (sa, ta), (sb, tb)),
                "run_id": runs[name],
            }
        res["dimensions"][dim] = out
        print(
            json.dumps(
                {
                    dim: {
                        k: round(v["minus_default"]["pooled"]["diff"], 4)
                        for k, v in out["ablations"].items()
                    }
                }
            ),
            flush=True,
        )
    _write("ablations.json", res)
    return res


def _value(dim, val, scores, thr) -> dict[str, Any]:
    m = M.evaluate(spec(dim), val, scores, thr)
    return {k: m["subsets"][k][PRIMARY[dim]] for k in ("pooled", "instagram", "youtube")}


# ---------- step: training ablations ----------


def step_training(base: D.Data) -> dict[str, Any]:
    """1/n prose weights off (B heads; scoring stays weighted), hashtag prior off (B+ heads),
    class weights on / off (read from existing Phase 3 trials of A and the probes)."""
    res: dict[str, Any] = {"no_prose_weights": {}, "no_hashtag_prior": {}, "class_weights": {}}
    data6 = with_vectors(base, "default")
    for dim in (*MODEL_DIMS, "language"):
        data = data6 if dim != "language" else base
        vec = vectors_name(dim, "default")
        # 1/n weighting off in training: train rows weigh 1, validation keeps its weights
        row = best_p3(dim, "B")
        params = json.loads(row.params)
        frame = data.frame.copy()
        frame.loc[~frame.split.eq("validation"), "sample_weight"] = 1.0
        unweighted = with_frame(data, frame)
        X = head_inputs(data, dim, plus=False)
        cfg = input_cfg(row, dim, vec)
        base_id = record("input_default", "B", dim, data, cfg,
                         row.variant, params, X)  # fmt: skip
        off_id = record("train_no_prose_weights", "B", dim, unweighted, cfg,
                        row.variant, params, X)  # fmt: skip
        sb, tb, val = stored(base_id, base, dim)
        sa, ta, _ = stored(off_id, base, dim)
        res["no_prose_weights"][dim] = {
            "minus_default": compare(dim, val, (sa, ta), (sb, tb)),
            "value": _value(dim, val, sa, ta),
            "default": _value(dim, val, sb, tb),
        }
        # hashtag prior off: B+ heads with and without the 14 prior columns
        rowp = best_p3(dim, "B+")
        pp = json.loads(rowp.params)
        ids = {}
        for drop in (False, True):
            Xp = head_inputs(data, dim, plus=True, drop_prior=drop)
            name = "train_bplus_no_prior" if drop else "train_bplus_with_prior"
            cfgp = {"head": rowp.variant, **pp, "vectors": vec, "prior": not drop,
                    "seeds": list(SEEDS) if rowp.variant == "mlp" else [13]}  # fmt: skip
            ids[drop] = record(name, "B+", dim, data, cfgp,
                               rowp.variant, pp, Xp)  # fmt: skip
        sb, tb, val = stored(ids[False], base, dim)
        sa, ta, _ = stored(ids[True], base, dim)
        res["no_hashtag_prior"][dim] = {"minus_with_prior": compare(dim, val, (sa, ta), (sb, tb)),
                                        "value": _value(dim, val, sa, ta), "with_prior": _value(dim, val, sb, tb)}  # fmt: skip
    # class weights: existing Phase 3 trials with the best C and the other class_weight
    idx = pd.read_parquet(RUNS / INDEX)
    for fam in ("A", "B", "B+"):
        for dim in ("category", "subcategory", "intent", "commercial_intent", "language"):
            best = best_p3(dim, fam)
            p = json.loads(best.params)
            if "class_weight" not in p:
                continue
            other = {**p, "class_weight": "none" if p["class_weight"] == "sqrt" else "sqrt"}
            g = idx[(idx.phase == "p3") & (idx.approach == fam) & (idx.dimension == dim)
                    & (idx.variant == best.variant) & (idx.seed == 13) & (idx.status == "done")]  # fmt: skip
            match = g[[json.loads(q) == other for q in g.params]]
            if match.empty:
                continue
            sw, tw, val = stored(best.run_id, base, dim)
            so, to, _ = stored(match.iloc[0].run_id, base, dim)
            on, off = (sw, tw), (so, to)
            if p["class_weight"] != "sqrt":
                on, off = off, on
            res["class_weights"][f"{fam} {best.variant} / {dim}"] = {
                "best_uses": p["class_weight"],
                "sqrt_minus_none": compare(dim, val, on, off),
            }
    _write("training.json", res)
    return res


# ---------- finalists (slices, confusion, error sheet) ----------


def finalists(dim: str) -> dict[str, str]:
    """name -> run reference: best seed-13 Phase 3 A / B / B+ and C1 / C2 single best (D129)."""
    out = {f: ("p3", best_p3(dim, f).run_id) for f in ("A", "B", "B+")}
    if dim != "language" and (C_RUNS / INDEX).exists():
        idx = pd.read_parquet(C_RUNS / INDEX)
        for v in ("C1", "C2"):
            g = idx[(idx.approach == "C") & (idx.variant == v) & (idx.status == "done")]
            if len(g):
                out[v] = ("c", g.loc[g.primary_value.astype(float).idxmax()].run_id)
    return out


def system_scores(ref, base: D.Data, dim: str):
    """(scores, per-post thresholds or None, val frame) for a finalist, on the same posts."""
    kind, run_id = ref
    val = base.frame[ap.rows(base, spec(dim), True).val]
    if kind == "p3":
        s, t = load_scores(run_id, val, spec(dim))
        return s, t, val
    from app.ml.training.content_understanding.model_c.run import _head_outputs

    ids, s, t = _head_outputs(C_RUNS / run_id, dim, list(spec(dim).labels), val.post_id.to_numpy())
    return s, t, val


def creator_size(frame: pd.DataFrame) -> pd.Series:
    n = frame.groupby("creator_pid").post_id.transform("size")
    return pd.cut(n, [0, 9, 49, np.inf], labels=["1-9", "10-49", "50+"]).astype(str)


def slice_masks(val: pd.DataFrame, base: D.Data) -> dict[str, dict[str, np.ndarray]]:
    f = val
    size = creator_size(base.frame).loc[f.index]
    length = pd.cut(f.body_tokens.fillna(0), [-1, 31, 127, 255, np.inf],
                    labels=["<32", "32-127", "128-255", ">=256"]).astype(str)  # fmt: skip
    lang = f.language.where(f.language_state == "labeled", "unlabelled")
    unseen = ~f.prose_seen_in_train.fillna(False) & ~f.prose_crosses_splits_dataset.fillna(False)
    groups = {
        "platform": {"Instagram": f.platform == "INSTAGRAM", "YouTube": f.platform == "YOUTUBE"},
        "provenance": {k: f.data_provenance == k for k in sorted(f.data_provenance.unique())},
        "real Instagram": {"real Instagram": (f.platform == "INSTAGRAM") & (f.data_provenance != "SYNTHETIC")},
        "prose": {"seen in train": f.prose_seen_in_train.fillna(False), "unseen": unseen},
        "truncated at 256": {"truncated": f.truncated_256.fillna(False), "full": ~f.truncated_256.fillna(False)},
        "has_title": {"has title": f.has_title.fillna(False)},
        "language group": {k: lang == k for k in sorted(lang.unique())},
        "caption length (tokens)": {k: length == k for k in ["<32", "32-127", "128-255", ">=256"]},
        "label source": {str(k): f.label_source_pre_freeze == k for k in sorted(f.label_source_pre_freeze.dropna().unique())},
        "creator size (posts)": {k: size == k for k in ["1-9", "10-49", "50+"]},
    }  # fmt: skip
    return {g: {k: np.asarray(m, bool) for k, m in d.items()} for g, d in groups.items()}


def step_slices(base: D.Data) -> dict[str, Any]:
    res: dict[str, Any] = {}
    for dim in (*MODEL_DIMS, "language"):
        res[dim] = {}
        for name, ref in finalists(dim).items():
            s, t, val = system_scores(ref, base, dim)
            masks = slice_masks(val, base)
            out = {}
            for group, d in masks.items():
                out[group] = {}
                for k, m in d.items():
                    n, cr = int(m.sum()), int(val.creator_pid[m].nunique())
                    if n < 20 or cr < 5:
                        out[group][k] = {"posts": n, "creators": cr, "measurable": False}
                        continue
                    tt = t[m] if t is not None and np.ndim(t) == 2 else t
                    ev = M.evaluate(spec(dim), val[m], s[m], tt)
                    out[group][k] = {"posts": n, "creators": cr, "measurable": True,
                                     **ev["subsets"]["pooled"][PRIMARY[dim]]}  # fmt: skip
            res[dim][name] = out
        print(json.dumps({dim: list(res[dim])}), flush=True)
    _write("slices.json", res)
    return res


# ---------- confusion matrices ----------


def confusion(dim: str, val: pd.DataFrame, scores: np.ndarray) -> dict[str, Any]:
    s = spec(dim)
    gold, pred = s.gold(val), M.predict(s, scores)
    w = val.sample_weight.to_numpy(float)
    L = len(s.labels)
    C = np.zeros((L, L + 1))  # last column: no prediction
    for g, p, wt in zip(gold, pred, w, strict=True):
        if g >= 0:
            C[g, p if p >= 0 else L] += wt
    rows = C / np.maximum(C.sum(1, keepdims=True), 1e-12)
    pairs = [
        {"gold": s.labels[i], "predicted": s.labels[j], "share_of_gold": float(rows[i, j]), "weight": float(C[i, j])}
        for i in range(L) for j in range(L) if i != j and C[i, j] > 0
    ]  # fmt: skip
    pairs.sort(key=lambda r: -r["weight"])
    return {
        "labels": list(s.labels),
        "row_normalised": rows[:, :L].round(4).tolist(),
        "top_confusions": pairs[:20],
    }


def multi_errors(dim: str, val: pd.DataFrame, scores: np.ndarray, thr) -> dict[str, Any]:
    s = spec(dim)
    gold, pred = s.gold(val), M.predict(s, scores, thr)
    w = val.sample_weight.to_numpy(float)[:, None]
    fn, fp = ((gold & ~pred) * w).sum(0), ((~gold & pred) * w).sum(0)
    lab = list(s.labels)
    return {
        "most_missed": [
            {"label": lab[i], "weighted_fn": float(fn[i])} for i in np.argsort(-fn)[:15]
        ],
        "most_false": [
            {"label": lab[i], "weighted_fp": float(fp[i])} for i in np.argsort(-fp)[:15]
        ],
    }


def step_confusion(base: D.Data) -> dict[str, Any]:
    res: dict[str, Any] = {}
    for dim in (*MODEL_DIMS, "language"):
        res[dim] = {}
        for name, ref in finalists(dim).items():
            s, t, val = system_scores(ref, base, dim)
            res[dim][name] = (
                multi_errors(dim, val, s, t) if spec(dim).multi else confusion(dim, val, s)
            )
    # intent errors by gold editorial format (protocol: intent "confusion with format")
    sI, _, valI = system_scores(finalists("intent")["A"], base, "intent")
    si = spec("intent")
    wrong = M.predict(si, sI) != si.gold(valI)
    fmt = valI.editorial_format.where(valI.editorial_format_state == "labeled")
    share = {}
    for has_err, label in ((True, "errors"), (False, "correct")):
        sel = wrong == has_err
        counts = pd.Series([x for v in fmt[sel].dropna() for x in v]).value_counts(normalize=True)
        share[label] = counts.head(10).round(4).to_dict()
    res["intent_by_format_A"] = share
    _write("confusion.json", res)
    return {d: list(v) for d, v in res.items()}


# ---------- error-coding sheet (D131) ----------

CODEBOOK = {
    "G1": "gold label wrong",
    "G2": "gold ambiguous (two labels defensible)",
    "T1": "taxonomy overlap (labels too close)",
    "C1": "missing context (caption too short / visual-only)",
    "C2": "information past the 256-token cut",
    "P1": "boilerplate / template text dominates",
    "P2": "misleading hashtags",
    "L1": "code-mixed language",
    "M1": "clear model error (clear caption, clear label)",
    "R1": "rule misfire",
    "O": "other (explain in notes)",
}
PER_HEAD = 50
QUOTAS = {"commercial_intent": ({"affiliate_marketplace", "organic"}, 20),
          "language": ({"hinglish", "english"}, 15)}  # fmt: skip


def _h(prefix: str, pid: str) -> str:
    return hashlib.sha256((prefix + pid).encode()).hexdigest()


def best_candidate(dim: str, base: D.Data) -> tuple[str, Any]:
    best, ref_best = None, None
    for name, ref in finalists(dim).items():
        s, t, val = system_scores(ref, base, dim)
        v = M.evaluate(spec(dim), val, s, t)["subsets"]["pooled"][PRIMARY[dim]]["value"]
        if best is None or v > best[1]:
            best, ref_best = (name, v), ref
    return best[0], ref_best


def error_rows(dim: str, base: D.Data) -> pd.DataFrame:
    s = spec(dim)
    name, ref = best_candidate(dim, base)
    sc, t, val = system_scores(ref, base, dim)
    gold = s.gold(val)
    pred = M.predict(s, sc, t)
    lab = np.array(s.labels)
    if s.multi:
        wrong = (gold != pred).any(1)
        gtxt = [", ".join(lab[g]) for g in gold]
        ptxt = [", ".join(lab[p]) for p in pred]
    else:
        wrong = pred != gold
        gtxt = [lab[g] if g >= 0 else "" for g in gold]
        ptxt = [lab[p] if p >= 0 else "(none)" for p in pred]
    top3 = ["; ".join(f"{lab[j]} {row[j]:.2f}" for j in np.argsort(-row)[:3]) for row in sc]
    f = val.assign(_gold=gtxt, _pred=ptxt, _top3=top3, _wrong=wrong)
    f = f[f._wrong]
    f = f.assign(_key=f.post_id.map(lambda p: _h(f"errsheet:{dim}:", p)), _system=name)
    return f.sort_values("_key")


def sample_errors(dim: str, errs: pd.DataFrame) -> pd.DataFrame:
    """50 per head, about half per platform; quota of the named confusion pair first."""
    picked: list[str] = []
    if dim in QUOTAS:
        pair, n = QUOTAS[dim]
        q = errs[errs._gold.isin(pair) & errs._pred.isin(pair)]
        picked += list(q.post_id[:n])
    for plat in ("INSTAGRAM", "YOUTUBE"):
        need = (
            PER_HEAD // 2 - sum(errs.set_index("post_id").loc[picked].platform.eq(plat))
            if picked
            else PER_HEAD // 2
        )
        pool = errs[(errs.platform == plat) & ~errs.post_id.isin(picked)]
        picked += list(pool.post_id[: max(0, need)])
    rest = errs[~errs.post_id.isin(picked)]
    picked += list(rest.post_id[: PER_HEAD - len(picked)])
    return errs.set_index("post_id").loc[picked[:PER_HEAD]].reset_index()


def step_error_sheet(base: D.Data) -> dict[str, Any]:
    feats = pd.read_parquet(
        FEATURES / "features_trainval.parquet", columns=["post_id", "tags_section"]
    )
    tags = feats.set_index("post_id").tags_section
    rows, n = [], 0
    for dim in WEAK_HEADS:
        errs = error_rows(dim, base)
        for _, r in sample_errors(dim, errs).iterrows():
            n += 1
            body = r.body_clean or ""
            rows.append({
                "sheet_id": f"E{n:03d}", "head": dim, "system": r._system, "platform": r.platform,
                "provenance": r.data_provenance,
                "text": body[:600] + ("…" if len(body) > 600 else ""),
                "tags_section": ", ".join(tags.get(r.post_id, [])),
                "gold": r._gold, "predicted": r._pred, "top3_scores": r._top3,
                "codes": "", "notes": "", "_post_id": r.post_id,
            })  # fmt: skip
    sheet = pd.DataFrame(rows)
    OUT.mkdir(parents=True, exist_ok=True)
    mapping = sheet[["sheet_id", "_post_id"]].rename(columns={"_post_id": "post_id"})
    mapping.to_csv(OUT / "error_sheet_v1_ids_LOCAL.csv", index=False)
    public = sheet.drop(columns=["_post_id"])
    public.to_csv(OUT / "error_sheet_v1.csv", index=False, encoding="utf-8-sig")
    # 25-item self-recheck after a gap: same items, new ids, shuffled, codes blank
    rc = (
        public.assign(_k=public.sheet_id.map(lambda x: _h("recheck:", x)))
        .sort_values("_k")
        .head(25)
    )
    rc = rc.assign(recheck_id=[f"R{i + 1:02d}" for i in range(len(rc))])
    rc[["recheck_id", "sheet_id"]].to_csv(OUT / "error_sheet_v1_recheck_key_LOCAL.csv", index=False)
    rc.drop(columns=["_k", "sheet_id"])[["recheck_id", *[c for c in public.columns if c != "sheet_id"]]].to_csv(
        OUT / "error_sheet_v1_recheck.csv", index=False, encoding="utf-8-sig")  # fmt: skip
    summary = {"rows": len(public), "per_head": public.groupby("head").size().to_dict(),
               "per_platform": public.groupby(["head", "platform"]).size().unstack(fill_value=0).to_dict(),
               "systems": public.groupby("head").system.first().to_dict(), "codebook": CODEBOOK}  # fmt: skip
    _write("error_sheet_summary.json", summary)
    return summary


# ---------- io ----------


def _write(name: str, obj) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(obj, indent=1, default=_json) + "\n")


def _json(x):
    if isinstance(x, np.generic):
        return x.item()
    if isinstance(x, np.ndarray):
        return x.tolist()
    raise TypeError(type(x))


STEPS = {"ablations": step_ablations, "training": step_training, "slices": step_slices,
         "confusion": step_confusion, "error_sheet": step_error_sheet}  # fmt: skip


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--step", required=True, choices=list(STEPS))
    a = p.parse_args(argv)
    STEPS[a.step](load_base())
    print(json.dumps({"step": a.step, "done": True}), flush=True)


if __name__ == "__main__":
    main()
