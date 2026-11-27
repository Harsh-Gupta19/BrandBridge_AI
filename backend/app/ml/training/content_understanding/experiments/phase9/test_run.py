"""Phase 9 ONE-TIME test run (protocol §8; D166, D172) — Colab CPU High-RAM, 06_phase9_test.ipynb.

Locked to selection record v1 (SHA-256 below): nothing is tuned, selected or refitted on test.
- Markers on Drive (runs_test/): TEST_RUN_STARTED.json before the test file is read,
  TEST_RUN_DONE.json at the end. After DONE the run refuses to start again; protocol §8 allows ONE
  re-run, only for a pipeline bug: `rerun_reason=` (logged), output to runs_test_rerun/.
  A disconnect before DONE resumes: finished score files are reused, nothing is re-decided.
- Test posts get preprocess_v2 features and hashtag priors from the frozen procedure (train-only
  assets), checked first on validation posts against the stored features / priors; e5 vectors on
  CPU, checked against stored validation vectors.
- Models are fitted on train exactly as in the refit (same platform, code, seeds); test posts take
  the place of validation in the frame (`true_split` keeps the truth), so validation is never in it.
- Every candidate of the record + C1 seeds 14 / 15 + B0 + Z are scored on test; the record's
  temperatures, abstain taus, decision rules and M4 rules are applied as fitted on validation.
- Results: per dimension and system, pooled / Instagram / YouTube / platform mean / real-Instagram,
  2,000 creator resamples; chosen − other paired differences; C1 seed 13 and the 3-seed mean ± SD;
  the category `unclear` gate (precision / recall); abstain (coverage, error on covered posts,
  intent-`unclear` abstain vs false abstain); creator-level profiles (Phase 7 M1) on test creators.
Writes scores (post ids, Drive only) and metrics_test.json (aggregates). "Production today" is
scored locally afterwards (test_reference.py).
"""

import hashlib
import json
import os
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments import approaches as ap
from app.ml.training.content_understanding.experiments import data as D
from app.ml.training.content_understanding.experiments import decision_rules as DR
from app.ml.training.content_understanding.experiments import metrics as M
from app.ml.training.content_understanding.experiments import phase3
from app.ml.training.content_understanding.experiments.labels import DIMENSIONS, PRIMARY, spec
from app.ml.training.content_understanding.experiments.phase5 import calibrate as CAL
from app.ml.training.content_understanding.experiments.phase5 import rules as R
from app.ml.training.content_understanding.experiments.phase9.finalists import CONFIG as FINALISTS
from app.ml.training.content_understanding.experiments.phase9.refit import set_threads

RECORD = FINALISTS.parent / "phase9_selection_record_v1.json"
RECORD_SHA256 = "4125f8e90f1d04e20331efbf7082d47290aed69f87dd63e7a4b924e5149b1487"
REFERENCES = FINALISTS.parent / "phase9_test_references_v1.json"
N_BOOT = 2000
SEED = 13
CHECK_POSTS = 300
GATE = "unclear"
SELECTION = "revised_D171"


# ---------- lock and markers ----------


def locked_record() -> dict:
    raw = RECORD.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    side = (RECORD.parent / f"{RECORD.name}.sha256").read_text().split()[0]
    if sha != RECORD_SHA256 or side != RECORD_SHA256:
        raise SystemExit(f"selection record changed: {sha} (locked to {RECORD_SHA256})")
    return json.loads(raw)


def _write_new(path: Path, obj: dict) -> None:
    with open(path, "x") as f:  # fails if it exists
        f.write(json.dumps(obj, indent=1) + "\n")


def start(drive_root: Path, rerun_reason: str | None) -> Path:
    first = drive_root / "runs_test"
    if (first / "TEST_RUN_DONE.json").exists():
        if not rerun_reason:
            raise SystemExit("the test run is done; protocol §8 allows one re-run, only for a pipeline bug "
                             "(pass rerun_reason=...)")  # fmt: skip
        out = drive_root / "runs_test_rerun"
        if (out / "TEST_RUN_DONE.json").exists():
            raise SystemExit("the one allowed re-run is done; no further test runs")
    else:
        if rerun_reason:
            raise SystemExit("rerun_reason given, but the first test run has not finished")
        out = first
    out.mkdir(parents=True, exist_ok=True)
    (out / "scores").mkdir(exist_ok=True)
    stamp = {"record_sha256": RECORD_SHA256, "at": datetime.now(UTC).isoformat(timespec="seconds"),
             "repo_commit": _commit(), "rerun_reason": rerun_reason}  # fmt: skip
    if (out / "TEST_RUN_STARTED.json").exists():
        prev = json.loads((out / "TEST_RUN_STARTED.json").read_text())
        if prev["record_sha256"] != RECORD_SHA256:
            raise SystemExit("a test run with another record was started here")
        with open(out / "resumes.log", "a") as f:
            f.write(json.dumps(stamp) + "\n")
    else:
        _write_new(out / "TEST_RUN_STARTED.json", stamp)
    return out


def _commit() -> str | None:
    for parent in Path(__file__).resolve().parents:
        if (parent / ".commit").exists():
            return (parent / ".commit").read_text().strip()
    return None


# ---------- inputs: test file, features, priors, vectors ----------


def stage_test(drive_root: Path, test_dir: Path) -> Path:
    """trainval + test + manifest in their own folder (never inside the training work folder)."""
    from app.ml.training.content_understanding import colab

    src = drive_root / colab.DATASET_FOLDER
    sums = colab.read_sums(src / "SHA256SUMS")
    names = [
        "dataset_v1/dataset_v1_trainval.parquet",
        "dataset_v1/dataset_v1_test.parquet",
        "dataset_v1/manifest.json",
    ]
    dst = test_dir / "dataset_v1"
    dst.mkdir(parents=True, exist_ok=True)
    for n in names:
        if not (dst / Path(n).name).exists():
            shutil.copy2(src / n, dst / Path(n).name)
    colab.verify(dst, {Path(n).name: sums[n] for n in names})
    return dst


def _assets(encoder: Path, features: Path):
    import gzip

    from app.ml.training.content_understanding.preprocess import load_assets
    from app.ml.training.content_understanding.preprocess.tokenizer import PinnedTokenizer

    art = features / "artifacts"
    with gzip.open(art / "unigram_counts_v1.json.gz", "rt") as fh:
        counts = json.load(fh)
    lang = [t["tag"] for t in json.loads((art / "language_hashtags_v1.json").read_text())]
    return load_assets(PinnedTokenizer(encoder), counts, language_tags=lang)


def build_features(rows: pd.DataFrame, assets) -> pd.DataFrame:
    from app.ml.training.content_understanding.preprocess import preprocess_post

    out = []
    for r in rows.itertuples(index=False):
        f = preprocess_post(
            {"caption": r.caption, "stored_hashtags": list(r.stored_hashtags)}, assets
        )
        f.pop("private")
        out.append({"post_id": r.post_id, "creator_pid": r.creator_pid, "split": r.split, "platform": r.platform,
                    "data_provenance": r.data_provenance, **f})  # fmt: skip
    return pd.DataFrame(out)


def check_features(val_rows: pd.DataFrame, stored: pd.DataFrame, assets) -> dict:
    """The frozen procedure reproduces the stored validation features exactly."""
    rebuilt = build_features(val_rows, assets).set_index("post_id")
    ref = stored.set_index("post_id").loc[rebuilt.index]
    bad = {}
    for col in D.FEATURE_COLUMNS[1:]:
        a, b = rebuilt[col].tolist(), ref[col].tolist()
        if a != b and not np.allclose(np.asarray(a, float), np.asarray(b, float), equal_nan=True):
            bad[col] = int(sum(x != y for x, y in zip(a, b, strict=True)))
    if bad:
        raise SystemExit(f"preprocess check failed on validation posts: {bad}")
    return {"posts": len(rebuilt), "columns": len(D.FEATURE_COLUMNS) - 1, "identical": True}


def priors(ds: pd.DataFrame, feats: pd.DataFrame, other_ids: list[str], prior_cfg: dict) -> dict:
    """Hashtag priors for `other_ids` from all of train (the frozen preprocess_v2 procedure)."""
    from app.ml.training.content_understanding.preprocess import learn
    from app.ml.training.content_understanding.preprocess.run import train_category
    from app.ml.training.content_understanding.taxonomy import trained_category_ids

    labels = ds.set_index("post_id")
    f = feats.set_index("post_id")

    def row(p):
        return {"post_id": p, "creator_pid": f.at[p, "creator_pid"], "content_tags": list(f.at[p, "hashtags_content"]),
                "category": train_category(labels.loc[p])}  # fmt: skip

    train_ids = ds.loc[ds.split == "train", "post_id"].tolist()
    prior, _ = learn.hashtag_prior([row(p) for p in train_ids], [row(p) for p in other_ids],
                                   trained_category_ids(), prior_cfg)  # fmt: skip
    return {p: np.asarray(prior[p][0], np.float32) for p in other_ids}


def build_data(
    drive_root: Path, staged: dict, test_dir: Path, out: Path
) -> tuple[D.Data, dict, Path]:
    """Train + test frame (test in the validation slot, `true_split` = truth), priors, vectors."""
    from app.ml.training.content_understanding import embed
    from app.ml.training.content_understanding.dataset_io import load_dataset

    checks: dict[str, Any] = {}
    ds_dir = stage_test(drive_root, test_dir)
    ds = load_dataset(ds_dir, ("train", "validation", "test"), allow_test=True)
    checks["posts"] = ds.split.value_counts().to_dict()
    features = staged["preprocess_v2"]
    stored = pd.read_parquet(features / "features_trainval.parquet")
    assets = _assets(staged["encoder"], features)
    val_rows = ds[ds.split == "validation"].sort_values("post_id").head(CHECK_POSTS)
    checks["preprocess"] = check_features(val_rows, stored, assets)
    test_rows = ds[ds.split == "test"]
    feat_file = out / "features_test.parquet"
    if feat_file.exists():
        test_feats = pd.read_parquet(feat_file)
    else:
        test_feats = build_features(test_rows, assets)
        test_feats.to_parquet(feat_file, index=False)
    # priors: check on validation posts against the stored artifact, then test
    art = pd.read_parquet(features / "artifacts" / "hashtag_prior_v1.parquet").set_index("post_id")
    tr_val_feats = stored[stored.split != "test"]
    pv = priors(
        ds[ds.split != "test"], tr_val_feats, val_rows.post_id.tolist(), assets.cfg["hashtag_prior"]
    )
    worst = max(float(np.abs(pv[p] - np.asarray(art.at[p, "prior"], np.float32)).max()) for p in pv)
    if worst > 1e-5:
        raise SystemExit(f"prior check failed on validation posts (max diff {worst})")
    checks["prior"] = {"posts": len(pv), "max_abs_diff": worst}
    all_feats = pd.concat(
        [stored[stored.split == "train"], test_feats], ignore_index=True
    )  # train + test only
    if all_feats.post_id.duplicated().any():
        raise SystemExit("test post ids overlap train")
    pt = priors(
        ds[ds.split != "validation"],
        all_feats,
        test_rows.post_id.tolist(),
        assets.cfg["hashtag_prior"],
    )
    # frame: train + test only; test takes the validation slot
    keep = ds[ds.split.isin(["train", "test"])].copy()
    cols = [*D.FEATURE_COLUMNS, "hashtags_disclosure"]
    frame = keep.merge(all_feats[cols], on="post_id", how="inner", validate="one_to_one")
    if len(frame) != len(keep):
        raise SystemExit("features do not cover train + test")
    frame = frame.sort_values("post_id").reset_index(drop=True)
    frame["true_split"] = frame.split
    frame.loc[frame.true_split == "test", "split"] = "validation"
    frame["holdout"] = frame.creator_pid.map(D.in_holdout) & (frame.split == "train")
    shares = np.array([D.script_shares(t) for t in frame.body_clean])
    for i, k in enumerate(D.SCRIPTS):
        frame[f"script_{k}"] = shares[:, i]
    prior = np.stack([pt[p] if s == "test" else np.asarray(art.at[p, "prior"], np.float32)
                      for p, s in zip(frame.post_id, frame.true_split, strict=True)]).astype(np.float32)  # fmt: skip
    # vectors: train from the stored frozen e5 vectors, test encoded on CPU (checked on validation)
    vec_dir = staged["vectors"]
    idx = pd.read_parquet(vec_dir / "index.parquet")
    pos = pd.Series(np.arange(len(idx)), index=idx.post_id)
    model, _ = embed.load_model(staged["encoder"], "cpu")
    vf = stored.set_index("post_id").loc[val_rows.post_id[:128]].reset_index()
    cos = []
    for kind in ("model_input", "language_input"):
        v = embed.encode(model, embed.query_texts(vf, kind), 64)
        ref = np.load(vec_dir / f"{kind}.npy")[pos[vf.post_id].to_numpy()].astype(np.float32)
        cos.append(
            float(
                (np.sum(v * ref, 1) / np.linalg.norm(v, axis=1) / np.linalg.norm(ref, axis=1)).min()
            )
        )
    if min(cos) < 0.999:
        raise SystemExit(f"embedding check failed on validation posts (min cosine {min(cos)})")
    checks["embedding"] = {"posts": len(vf), "min_cosine": min(cos)}
    vectors = {}
    test_mask = (frame.true_split == "test").to_numpy()
    for kind in ("model_input", "language_input"):
        f = out / f"vectors_test_{kind}.npy"
        tf = frame[test_mask]
        if f.exists():
            vt = np.load(f)
        else:
            vt = embed.encode(model, embed.query_texts(tf, kind), 64).astype(np.float32)
            np.save(f, vt)
        V = np.zeros((len(frame), vt.shape[1]), np.float32)
        tr = ~test_mask
        V[tr] = np.load(vec_dir / f"{kind}.npy")[pos[frame.post_id[tr]].to_numpy()].astype(
            np.float32
        )
        V[test_mask] = vt
        vectors[kind] = V
    # features file for C (render_frame reads features_trainval.parquet by post_id)
    c_feat = test_dir / "features_c"
    c_feat.mkdir(exist_ok=True)
    if not (c_feat / "features_trainval.parquet").exists():
        pd.concat([stored[stored.split == "train"], test_feats], ignore_index=True).to_parquet(
            c_feat / "features_trainval.parquet", index=False
        )
    return D.Data(frame=frame, prior=prior, vectors=vectors), checks, c_feat


# ---------- scoring on test ----------


def _cached(out: Path, name: str, dim: str, fn) -> pd.DataFrame:
    f = out / "scores" / f"{name}__{dim}.parquet".replace("+", "plus").replace(" ", "_")
    if f.exists():
        return pd.read_parquet(f)
    t0 = time.time()
    post_ids, scores = fn()
    df = pd.DataFrame(np.asarray(scores, np.float32), columns=list(spec(dim).labels))
    df.insert(0, "post_id", list(post_ids))
    df.to_parquet(f, index=False)
    print(
        json.dumps(
            {"scored": name, "dim": dim, "posts": len(df), "seconds": round(time.time() - t0, 1)}
        ),
        flush=True,
    )
    return df


def score_classic(data, fin: dict, refs: dict, out: Path, vec_dir: Path, n_jobs: int) -> None:
    from app.ml.training.content_understanding.experiments.phase5 import language as LANG
    from app.ml.training.content_understanding.experiments.phase6.run import fit_head

    set_threads(1)
    cache: dict = {}
    for dim in DIMENSIONS:
        s = spec(dim)
        ids = lambda s=s: data.frame[ap.rows(data, s, True).val].post_id  # noqa: E731

        def A(dim=dim, s=s, ids=ids):
            kind = ap.text_kind(dim)
            if kind not in cache:
                cache[kind] = ap.TfidfFeatures(data, kind)
            X = cache[kind].with_structured(data, dim)
            p = fin["dimensions"][dim]["A"]["params"]
            return ids(), ap.linear(s, data, X, p, SEED, n_jobs=n_jobs if s.multi else 1)["scores"]

        _cached(out, "A", dim, A)
        for fam in ("B", "B+"):
            f = fin["dimensions"][dim][fam]
            _cached(out, fam, dim, lambda dim=dim, f=f, fam=fam, ids=ids: (
                ids(), fit_head(data, dim, f["variant"], f["params"], ap.dense_inputs(data, dim, plus=fam == "B+"))))  # fmt: skip
        b0, z = refs["dimensions"][dim]["B0"], refs["dimensions"][dim]["Z"]
        _cached(
            out, "B0", dim, lambda s=s, b0=b0, ids=ids: (ids(), ap.b0(s, data, b0["variant"], SEED))
        )
        _cached(
            out,
            "Z",
            dim,
            lambda s=s, z=z, ids=ids: (
                ids(),
                ap.zero_shot(s, data, vec_dir, z["variant"])["scores"],
            ),
        )

    def char():
        ratio, lexicon = LANG.lexicon_ratio(data)
        if hashlib.sha256(LANG.lexicon_bytes(lexicon)).hexdigest() != fin["romanised_hindi_sha256"]:
            raise SystemExit(
                "the rebuilt romanised-Hindi word list differs from the committed hash"
            )
        X = LANG.char_features(data, LANG.extras(data, ratio))
        p = {k: fin["language_model"]["params"][k] for k in ("C", "class_weight")}
        s = spec("language")
        return data.frame[ap.rows(data, s, True).val].post_id, ap.linear(s, data, X, p, SEED)[
            "scores"
        ]

    _cached(out, "A_char", "language", char)


def score_c(
    data, fin: dict, out: Path, drive_root: Path, encoder: Path, c_feat: Path, cache_dir: Path
) -> None:
    """C1 seed 13 from its bundle; seeds 14 / 15 from their checkpoints; all test posts, CPU fp32."""
    import torch
    import yaml

    from app.ml.training.content_understanding.model_c.config import TrainConfig
    from app.ml.training.content_understanding.model_c.export import load_bundle
    from app.ml.training.content_understanding.model_c.model import MultiTaskModel, load_encoder
    from app.ml.training.content_understanding.model_c.train import Prepared, predict

    heads = [d for d in DIMENSIONS if d != "language"]
    todo = [sd for sd in ("13", "14", "15")
            if not all((out / "scores" / f"C1_s{sd}__{h}.parquet").exists() for h in heads)]  # fmt: skip
    if not todo:
        return
    set_threads(os.cpu_count() or 1)
    prep = Prepared(data, encoder, c_feat, cache_dir)
    test_idx = np.flatnonzero((data.frame.true_split == "test").to_numpy())
    ids = data.frame.post_id.to_numpy()[test_idx]
    for sd in todo:
        if sd == "13":
            model, cfg = load_bundle(drive_root / fin["c1"]["bundle"], encoder)
        else:
            run = drive_root / "runs_p4" / fin["c1"]["seeds"][sd]
            cfg = TrainConfig.from_dict(yaml.safe_load((run / "config.yaml").read_text())["params"])
            model = MultiTaskModel(load_encoder(encoder, cfg), cfg)
            model.load_state_dict(torch.load(run / "best.pt", map_location="cpu"), strict=False)
            model.eval()
        t0 = time.time()
        scores = predict(model, prep, test_idx, cfg, "cpu", batch_size=64)
        for h in heads:
            _cached(out, f"C1_s{sd}", h, lambda h=h, sc=scores: (ids, sc[h]))
        print(json.dumps({"C1 seed": sd, "seconds": round(time.time() - t0, 1)}), flush=True)


# ---------- decisions from the record, metrics ----------


def _aligned(df: pd.DataFrame, frame: pd.DataFrame, dim: str) -> np.ndarray:
    return df.set_index("post_id").loc[frame.post_id][list(spec(dim).labels)].to_numpy(np.float64)


def _rule_names(frame: pd.DataFrame, which: str, kept: list[str]):
    if which == "commercial":
        rs = R.load_rules(R.COMMERCIAL_RULES)
        fired = R.commercial_fired(frame, rs)
    else:
        rs = R.load_rules(R.LANGUAGE_RULES)
        fired = R.language_fired(frame.language_input, rs)
    return rs, R.first_match(fired, rs.names, set(kept))


def _rule_fitted(fitted: dict) -> dict:
    return {k: (np.asarray(v, float) if isinstance(v, list) else v) for k, v in fitted.items()}


def _metrics(s, frame: pd.DataFrame, scores: np.ndarray, thr) -> dict:
    p = PRIMARY[s.name]
    ev = M.evaluate(s, frame, scores, thr, n_boot=N_BOOT)
    res = {
        k: ev["subsets"][k][p]
        for k in ("pooled", "instagram", "youtube", "platform_mean")
        if k in ev["subsets"]
    }
    res["posts"] = {
        k: ev["subsets"][k]["posts"]
        for k in ("pooled", "instagram", "youtube")
        if k in ev["subsets"]
    }
    res["creators"] = ev["creators"]
    real = ((frame.platform == "INSTAGRAM") & (frame.data_provenance != "SYNTHETIC")).to_numpy()
    if real.any():
        er = M.evaluate(
            s, frame[real], scores[real], thr if np.ndim(thr) < 2 else thr[real], n_boot=N_BOOT
        )
        res["real_instagram"] = {
            **er["subsets"]["pooled"][p],
            "posts": int(real.sum()),
            "creators": er["creators"],
        }
    res["secondary"] = {
        k: v["value"]
        for k, v in ev["subsets"]["pooled"].items()
        if isinstance(v, dict) and "value" in v
    }
    return res


SYSTEM_FILES = {"A": "A", "B": "B", "B+": "B+", "C1": "C1_s13", "A char n-gram (Phase 5)": "A_char"}


def evaluate_dimension(dim: str, data, rec: dict, refs: dict, out: Path, val_preds: dict) -> dict:
    s = spec(dim)
    f = data.frame
    tf = f[ap.rows(data, s, True).val].reset_index(drop=True)
    labels = list(s.labels)
    cands = {c["name"]: c for c in rec["systems"][dim]}
    chosen = rec["selection"][SELECTION]["final"][dim]["system"]
    res: dict[str, Any] = {"chosen": chosen, "posts": len(tf), "systems": {}}
    names = None
    if dim in ("commercial_intent", "language"):
        which = "commercial" if dim == "commercial_intent" else "language"
        rs, names_all = _rule_names(f, which, rec["rules"][which]["kept"])
        names = names_all[ap.rows(data, s, True).val]
    scored: dict[str, tuple[np.ndarray, Any]] = {}
    for name, c in cands.items():
        sc = _aligned(
            pd.read_parquet(
                out / "scores" / f"{SYSTEM_FILES[name].replace('+', 'plus')}__{dim}.parquet"
            ),
            tf,
            dim,
        )
        if names is not None:
            sc, _ = R.override(sc, names, rs, labels)
        if s.multi:
            r = c["decision_rule"]
            thr = DR.apply_rule(r["rule"], _rule_fitted(r["fitted_on_all_validation"]), sc)
        else:
            sc = CAL.apply_temperature(sc, c["calibration"]["temperature"]["final"])
            thr = None
        scored[name] = (sc, thr)
        res["systems"][name] = {"family": c["family"], **_metrics(s, tf, sc, thr)}
    for ref in ("B0", "Z"):
        sc = _aligned(pd.read_parquet(out / "scores" / f"{ref}__{dim}.parquet"), tf, dim)
        r = refs["dimensions"][dim][ref]
        thr = (
            (
                r.get("threshold")
                if ref == "B0"
                else np.asarray(r["thresholds_fitted_on_all_validation"])
            )
            if s.multi
            else None
        )
        res["systems"][f"{ref} ({r['variant']})"] = {
            "family": "reference",
            **_metrics(s, tf, sc, thr),
        }
    ch_sc, ch_thr = scored[chosen]
    res["paired_chosen_minus"] = {
        n: M.paired_difference(s, tf, ch_sc, sc, ch_thr, thr, n_boot=N_BOOT)["subsets"]
        for n, (sc, thr) in scored.items() if n != chosen
    }  # fmt: skip
    if (
        dim != "language"
    ):  # C1 seeds 13 / 14 / 15 (each with its own validation-fitted rule for tags / formats)
        vals = {}
        for sd in ("13", "14", "15"):
            sc = _aligned(pd.read_parquet(out / "scores" / f"C1_s{sd}__{dim}.parquet"), tf, dim)
            thr = None
            if s.multi:
                if sd == "13":
                    r = cands["C1"]["decision_rule"]
                    thr = DR.apply_rule(r["rule"], _rule_fitted(r["fitted_on_all_validation"]), sc)
                else:
                    vg, vs, vw = val_preds[(sd, dim)]
                    fitted = DR.fit_rule(
                        cands["C1"]["decision_rule"]["rule"], vg, vs, vw, np.array(s.measurable)
                    )
                    thr = DR.apply_rule(cands["C1"]["decision_rule"]["rule"], fitted, sc)
            if names is not None:
                sc, _ = R.override(sc, names, rs, labels)
            vals[sd] = M.evaluate(s, tf, sc, thr, n_boot=N_BOOT)["subsets"]["pooled"][PRIMARY[dim]][
                "value"
            ]
        v = np.array(list(vals.values()))
        res["c1_seeds"] = {"per_seed": vals, "mean": float(v.mean()), "sd": float(v.std(ddof=1)),
                           "deployed": "13"}  # fmt: skip
    return res, scored[chosen], tf


def gate(data) -> dict:
    """Category `unclear` gate (rule: no letters after cleanup) on ALL test posts, measured once."""
    f = data.frame[(data.frame.true_split == "test").to_numpy()]
    fired = f.gate_unclear.astype(bool).to_numpy()
    gold = ((f.category == GATE) & (f.category_state == "labeled")).to_numpy()
    tp = int((fired & gold).sum())
    out = {"test_posts": len(f), "gold_unclear": int(gold.sum()), "fired": int(fired.sum()), "true_positives": tp,
           "precision": tp / max(int(fired.sum()), 1), "recall": tp / max(int(gold.sum()), 1)}  # fmt: skip
    out["f1"] = 2 * out["precision"] * out["recall"] / max(out["precision"] + out["recall"], 1e-12)
    out["per_platform"] = {}
    for plat in ("INSTAGRAM", "YOUTUBE"):
        m = (f.platform == plat).to_numpy()
        out["per_platform"][plat.lower()] = {"gold_unclear": int(gold[m].sum()), "fired": int(fired[m].sum()),
                                             "true_positives": int((fired & gold)[m].sum())}  # fmt: skip
    return out


def abstain(dim: str, data, rec: dict, chosen_scores, tf: pd.DataFrame, out: Path) -> dict | None:
    s = spec(dim)
    if s.multi:
        return None
    c = next(
        x
        for x in rec["systems"][dim]
        if x["name"] == rec["selection"][SELECTION]["final"][dim]["system"]
    )
    tau = c["calibration"]["tau"]["final"]
    sc, _ = chosen_scores
    conf = sc.max(1)
    w = tf.sample_weight.to_numpy(float)
    correct = (sc.argmax(1) == s.gold(tf)).astype(float)
    keep = conf >= tau
    res = {"tau": tau, "coverage": float(w[keep].sum() / w.sum()),
           "error_all": float((w * (1 - correct)).sum() / w.sum()),
           "error_covered": float((w[keep] * (1 - correct[keep])).sum() / max(w[keep].sum(), 1e-12)),
           "validation_target_coverage": 0.90}  # fmt: skip
    if dim == "intent":  # intent `unclear` posts (not scored as a class): abstain vs false abstain
        f = data.frame
        un = f[
            (
                (f.true_split == "test") & (f.intent == GATE) & (f.intent_state == "labeled")
            ).to_numpy()
        ]
        name = SYSTEM_FILES[c["name"]].replace("+", "plus")
        allp = pd.read_parquet(out / "scores" / f"{name}__intent.parquet").set_index("post_id")
        if len(un) and set(un.post_id) <= set(allp.index):
            pu = CAL.apply_temperature(allp.loc[un.post_id][list(s.labels)].to_numpy(np.float64),
                                       c["calibration"]["temperature"]["final"])  # fmt: skip
            wu = un.sample_weight.to_numpy(float)
            res["intent_unclear"] = {"posts": len(un), "abstain_rate": float((wu * (pu.max(1) < tau)).sum() / wu.sum()),
                                     "false_abstain_rate_on_other_intent_posts": float((w * ~keep).sum() / w.sum())}  # fmt: skip
        else:
            res["intent_unclear"] = {
                "posts": len(un),
                "note": "the chosen intent system has no scores for these posts",
            }
    return res


def creator_profiles(data, chosen: dict[str, tuple]) -> dict:
    """Phase 7 M1 (no recency decay, the chosen method) on test creators, chosen systems."""
    from app.ml.training.content_understanding.experiments.phase7 import profiles as PR
    from app.ml.training.content_understanding.experiments.phase7 import run as P7

    P = {}
    for dim in ("category", "language", "commercial_intent"):
        (sc, _), tf, tau = chosen[dim]
        dates = pd.to_datetime(tf.published_at, utc=True)
        latest = dates.groupby(tf.creator_pid.to_numpy()).transform("max")
        age = (latest - dates).dt.total_seconds().to_numpy() / 86400.0
        P[dim] = PR.Posts(list(spec(dim).labels), tf.creator_pid.to_numpy(), sc, spec(dim).gold(tf),
                          tf.sample_weight.to_numpy(float), age, sc.max(1) < tau)  # fmt: skip
    test = data.frame[(data.frame.true_split == "test").to_numpy()]
    creators = sorted(set(P["category"].creator))
    df = P7.evaluate(P, "M1", None, creators)
    return {"test_creators": int(test.creator_pid.nunique()), "creators_with_category_posts": len(creators),
            "method": "M1, no recency decay (D150)", "summary": P7.summarise(df)}  # fmt: skip


def validation_preds_for_seeds(drive_root: Path, fin: dict, ds_dir: Path) -> dict:
    """Validation predictions of C1 seeds 14 / 15 (GPU runs) with gold, for their own decision rules."""
    from app.ml.training.content_understanding.dataset_io import load_dataset

    val = load_dataset(ds_dir)  # train + validation only
    val = val[val.split == "validation"]
    out = {}
    for sd in ("14", "15"):
        run = drive_root / "runs_p4" / fin["c1"]["seeds"][sd]
        for dim in ("subject_tags", "editorial_format"):
            s = spec(dim)
            v = val[s.mask(val)]
            pred = (
                pd.read_parquet(run / f"predictions_val_{dim}.parquet")
                .set_index("post_id")
                .loc[v.post_id]
            )
            out[(sd, dim)] = (
                s.gold(v),
                pred[list(s.labels)].to_numpy(np.float64),
                v.sample_weight.to_numpy(float),
            )
    return out


def run(
    drive_root: Path, work: Path, test_dir: Path, n_jobs: int = 8, rerun_reason: str | None = None
) -> dict:
    from app.ml.training.content_understanding import colab

    drive_root, work, test_dir = Path(drive_root), Path(work), Path(test_dir)
    rec = locked_record()
    fin = json.loads(FINALISTS.read_text())
    if hashlib.sha256(FINALISTS.read_bytes()).hexdigest() != rec["finalists_config"]["sha256"]:
        raise SystemExit("finalists config differs from the record")
    refs = json.loads(REFERENCES.read_text())
    staged = colab.stage_inputs(
        drive_root, work
    )  # train + validation; the test file is staged separately
    vec_src, vec_dst = drive_root / "vectors" / "frozen_e5_v1", work / "frozen_e5_v1"
    sums = colab.read_sums(vec_src / "SHA256SUMS")
    for name in sums:
        if not (vec_dst / name).exists():
            (vec_dst / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(vec_src / name, vec_dst / name)
    colab.verify(vec_dst, sums)
    staged["vectors"] = vec_dst
    phase3.configure(
        dataset=staged["dataset_v1"], features=staged["preprocess_v2"], vectors=vec_dst
    )
    if phase3.input_hashes() != rec["inputs"]:
        raise SystemExit("staged inputs differ from the record")
    out = start(drive_root, rerun_reason)  # marker BEFORE the test file is read
    return execute(drive_root, staged, test_dir, out, rec, fin, refs, n_jobs)


def execute(drive_root: Path, staged: dict, test_dir: Path, out: Path, rec: dict, fin: dict, refs: dict,
            n_jobs: int) -> dict:  # fmt: skip
    """Everything after the lock, staging and the start marker."""
    vec_dst = staged["vectors"]
    data, checks, c_feat = build_data(drive_root, staged, test_dir, out)
    score_classic(data, fin, refs, out, vec_dst, n_jobs)
    score_c(data, fin, out, drive_root, staged["encoder"], c_feat, test_dir / "c_cache")
    val_preds = validation_preds_for_seeds(drive_root, fin, staged["dataset_v1"])
    results: dict[str, Any] = {"record_sha256": RECORD_SHA256, "n_boot": N_BOOT, "checks": checks, "dimensions": {},
                               "abstain": {}}  # fmt: skip
    chosen = {}
    for dim in DIMENSIONS:
        res, ch, tf = evaluate_dimension(dim, data, rec, refs, out, val_preds)
        results["dimensions"][dim] = res
        a = abstain(dim, data, rec, ch, tf, out)
        if a:
            results["abstain"][dim] = a
            chosen[dim] = (ch, tf, a["tau"])
        print(json.dumps({"dim": dim, "chosen": res["chosen"],
                          "test_primary": round(res["systems"][res["chosen"]]["pooled"]["value"], 4)}), flush=True)  # fmt: skip
    results["gate_unclear"] = gate(data)
    results["creator_profiles"] = creator_profiles(data, chosen)
    test = data.frame[(data.frame.true_split == "test").to_numpy()]
    results["coverage"] = {"test_posts": len(test), "test_creators": int(test.creator_pid.nunique()),
                           "real_instagram_posts": int(((test.platform == "INSTAGRAM") & (test.data_provenance != "SYNTHETIC")).sum())}  # fmt: skip
    (out / "metrics_test.json").write_text(json.dumps(results, indent=1, default=float) + "\n")
    done = {"record_sha256": RECORD_SHA256, "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "metrics_sha256": hashlib.sha256((out / "metrics_test.json").read_bytes()).hexdigest()}  # fmt: skip
    _write_new(out / "TEST_RUN_DONE.json", done)
    return results
