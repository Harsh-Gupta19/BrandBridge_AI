"""Refit and save A's selected models (record v1) — run on Colab CPU High-RAM (the refit platform).

    from app.ml.training.content_understanding.bundles import export_a
    export_a.run(DRIVE_ROOT, WORK)

Phase 9 refitted A but did not save it (`model.json: saved false`). This refits exactly the same
way (phase9.refit: same data, code, params, seed, one BLAS thread per fit) for the three A parts
the record selected — category, commercial_intent (A tfidf-lr) and language (char n-gram, Phase 5)
— and saves each as plain arrays (`components`). Checks, per part, on all validation posts:

1. refit vs the stored Phase 9 validation predictions (runs_p9): max |Δ| and argmax agreement;
2. the saved arrays applied with NumPy vs the refitted sklearn model: max |Δ| (must be ~0).

Writes <Drive>/bundles_v1/a_components/ with SHA256SUMS and export_report.json. Validation only:
the test file is never staged or read. Refuses to overwrite an existing export.
"""

import hashlib
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import scipy.sparse as sp

from app.ml.training.content_understanding.bundles.components import LinearPart, Scaler, TfidfPart
from app.ml.training.content_understanding.experiments import approaches as ap
from app.ml.training.content_understanding.experiments import data as D
from app.ml.training.content_understanding.experiments.labels import spec
from app.ml.training.content_understanding.experiments.phase9.refit import SEED, set_threads

OUT_FOLDER = "bundles_v1/a_components"
A_DIMS = ("category", "commercial_intent")
PROB_TOL = 1e-6


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _fit_single(s, data, X, params) -> tuple[Any, np.ndarray]:
    """ap.linear for a single-label dimension, keeping the fitted classifier."""
    from sklearn.linear_model import LogisticRegression
    from threadpoolctl import threadpool_limits

    X_tr, y, w, X_va = ap.single_inputs(s, data, X, params)
    with threadpool_limits(1):
        clf = LogisticRegression(C=params["C"], max_iter=params.get("max_iter", 300), tol=1e-3,
                                 random_state=SEED)  # fmt: skip
        clf.fit(X_tr, y, sample_weight=w)
    return clf, ap._proba_full(clf, X_va, len(s.labels))


def _stored(runs: Path, run_id: str, post_ids: pd.Series, labels) -> np.ndarray:
    df = pd.read_parquet(runs / run_id / "predictions_val.parquet").set_index("post_id")
    return df.loc[post_ids][list(labels)].to_numpy(np.float64)


def _compare(a: np.ndarray, b: np.ndarray) -> dict:
    return {"max_abs_diff": float(np.abs(a - b).max()),
            "argmax_agreement": float(np.mean(a.argmax(1) == b.argmax(1)))}  # fmt: skip


def export_category_like(data, dim: str, params: dict, tf: ap.TfidfFeatures, folder: Path,
                         stored: np.ndarray) -> dict:  # fmt: skip
    s = spec(dim)
    S = D.structured(data, dim)
    tr = data.split("train")
    scaler = Scaler(S[tr].mean(0), S[tr].std(0) + 1e-6)
    X = tf.with_structured(data, dim)
    clf, refit = _fit_single(s, data, X, params)
    rows = ap.rows(data, s, True).val
    texts = data.frame.model_input_256.to_numpy()[rows]
    word, char = TfidfPart.from_vectorizer(tf.word), TfidfPart.from_vectorizer(tf.char)
    lin = LinearPart.from_classifier(clf, len(s.labels))
    Xb = sp.hstack([word.transform(texts), char.transform(texts),
                    sp.csr_matrix(scaler.apply(S[rows]))], format="csr", dtype=np.float32)  # fmt: skip
    bundle = lin.proba(Xb)
    folder.mkdir(parents=True)
    files = word.save(folder, "tfidf_word") + char.save(folder, "tfidf_char")
    files += scaler.save(folder, "structured_scaler") + lin.save(folder, "linear")
    meta = {"dimension": dim, "labels": list(s.labels), "params": params, "seed": SEED,
            "text": "model_input_256", "structured": D.STRUCTURED, "prior_columns": data.prior.shape[1],
            "structured_note": "log1p on counts (n_*, mention_count, body_tokens, chars_body); "
                               "script shares from body_clean; hashtag prior (14) appended"}  # fmt: skip
    (folder / "component.json").write_text(json.dumps(meta, indent=1) + "\n")
    return {"posts": int(rows.sum()), "refit_vs_stored": _compare(refit, stored),
            "bundle_vs_refit": _compare(bundle, refit), "features": int(Xb.shape[1])}  # fmt: skip


def export_language(data, fin: dict, folder: Path, stored: np.ndarray) -> dict:
    from sklearn.feature_extraction.text import TfidfVectorizer

    from app.ml.training.content_understanding.experiments.phase5 import language as LANG

    s = spec("language")
    ratio, lexicon = LANG.lexicon_ratio(data)
    lex_bytes = LANG.lexicon_bytes(lexicon)
    if hashlib.sha256(lex_bytes).hexdigest() != fin["romanised_hindi_sha256"]:
        raise SystemExit("the rebuilt romanised-Hindi word list differs from the committed hash")
    f, tr = data.frame, data.split("train")
    texts = f.language_input.fillna("")
    sh = np.array([D.script_shares(t) for t in texts])
    import regex

    no_letters = np.array([not regex.search(r"\p{L}", t) for t in texts], dtype=float)
    E_raw = np.column_stack([ratio, f.has_language_hashtag.to_numpy(float), sh, no_letters]).astype(
        np.float32
    )
    scaler = Scaler(E_raw[tr].mean(0), E_raw[tr].std(0) + 1e-6)
    E = scaler.apply(E_raw)
    if np.abs(E - LANG.extras(data, ratio)).max() > 0:
        raise SystemExit("extras differ from phase5.language.extras")
    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(1, 4), min_df=3, sublinear_tf=True,
                          max_features=300_000, dtype=np.float32)  # fmt: skip
    vec.fit(texts.to_numpy()[tr])
    X = sp.hstack(
        [vec.transform(texts.to_numpy()), sp.csr_matrix(E)], format="csr", dtype=np.float32
    )
    params = {k: fin["language_model"]["params"][k] for k in ("C", "class_weight")}
    clf, refit = _fit_single(s, data, X, params)
    rows = ap.rows(data, s, True).val
    char = TfidfPart.from_vectorizer(vec)
    lin = LinearPart.from_classifier(clf, len(s.labels))
    Xb = sp.hstack([char.transform(texts.to_numpy()[rows]), sp.csr_matrix(scaler.apply(E_raw[rows]))],
                   format="csr", dtype=np.float32)  # fmt: skip
    bundle = lin.proba(Xb)
    folder.mkdir(parents=True)
    char.save(folder, "tfidf_char")
    scaler.save(folder, "extras_scaler")
    lin.save(folder, "linear")
    (folder / "romanised_hindi_v1.json").write_bytes(lex_bytes)
    meta = {"dimension": "language", "labels": list(s.labels), "params": params, "seed": SEED,
            "text": "language_input",
            "extras": ["romanised_hindi_ratio", "has_language_hashtag", "script_devanagari",
                       "script_latin", "script_other_indic", "no_letters"],
            "lexicon_sha256": fin["romanised_hindi_sha256"]}  # fmt: skip
    (folder / "component.json").write_text(json.dumps(meta, indent=1) + "\n")
    return {"posts": int(rows.sum()), "refit_vs_stored": _compare(refit, stored),
            "bundle_vs_refit": _compare(bundle, refit), "features": int(Xb.shape[1]),
            "lexicon_words": len(lexicon)}  # fmt: skip


def run(drive_root: Path, work: Path) -> dict:
    from app.ml.training.content_understanding import colab
    from app.ml.training.content_understanding.experiments import phase3
    from app.ml.training.content_understanding.experiments.phase9 import refit as RF
    from app.ml.training.content_understanding.experiments.phase9 import test_run as TR
    from app.ml.training.content_understanding.experiments.phase9.finalists import CONFIG

    drive_root, work = Path(drive_root), Path(work)
    out = drive_root / OUT_FOLDER
    if out.exists():
        raise SystemExit(f"{out} exists; remove it first to export again")
    rec = TR.locked_record()
    fin = json.loads(CONFIG.read_text())
    runs = drive_root / "runs_p9"
    summary = json.loads((runs / "refit_summary.json").read_text())
    staged = colab.stage_inputs(drive_root, work, encoder=False)
    phase3.configure(
        dataset=staged["dataset_v1"], features=staged["preprocess_v2"], vectors=None, runs=runs
    )
    data = D.load(staged["dataset_v1"], staged["preprocess_v2"], None)
    set_threads(1)
    staging = work / "a_components"
    staging.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"record_sha256": TR.RECORD_SHA256, "platform": RF.platform_record(),
                              "finalists_sha256": _sha(CONFIG), "parts": {}}  # fmt: skip
    tf = ap.TfidfFeatures(data, "model_input")
    for dim in A_DIMS:
        if rec["selection"][TR.SELECTION]["final"][dim]["system"] != "A":
            raise SystemExit(f"record does not select A for {dim}")
        t0 = time.time()
        s = spec(dim)
        ids = data.frame.post_id[ap.rows(data, s, True).val]
        stored = _stored(runs, summary["A"][dim], ids, s.labels)
        params = fin["dimensions"][dim]["A"]["params"]
        report["parts"][f"a_{dim}"] = {**export_category_like(data, dim, params, tf, staging / f"a_{dim}", stored),
                                       "run_id": summary["A"][dim], "seconds": round(time.time() - t0, 1)}  # fmt: skip
        print(json.dumps({dim: report["parts"][f"a_{dim}"]}), flush=True)
    t0 = time.time()
    s = spec("language")
    ids = data.frame.post_id[ap.rows(data, s, True).val]
    stored = _stored(runs, summary["language"], ids, s.labels)
    report["parts"]["a_language"] = {**export_language(data, fin, staging / "a_language", stored),
                                     "run_id": summary["language"], "seconds": round(time.time() - t0, 1)}  # fmt: skip
    print(json.dumps({"language": report["parts"]["a_language"]}), flush=True)
    bad = [k for k, v in report["parts"].items() if v["bundle_vs_refit"]["max_abs_diff"] > PROB_TOL
           or v["bundle_vs_refit"]["argmax_agreement"] < 1.0]  # fmt: skip
    report["ok"] = not bad
    (staging / "export_report.json").write_text(json.dumps(report, indent=1, default=float) + "\n")
    files = sorted(p for p in staging.rglob("*") if p.is_file() and p.name != "SHA256SUMS")
    (staging / "SHA256SUMS").write_text(
        "".join(f"{_sha(p)}  {p.relative_to(staging)}\n" for p in files)
    )
    published = colab.publish(staging, out)
    print(
        json.dumps({"ok": report["ok"], "bad": bad, "published": str(out), "files": len(published)})
    )
    if bad:
        raise SystemExit(f"bundle arrays do not reproduce the refit: {bad}")
    return report
