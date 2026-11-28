"""Bundles (D187-D190): A's parts as arrays, export on synthetic data, manifests, the loader.

Synthetic captions only; no dataset, model or Drive file is read.
"""

import hashlib
import json

import numpy as np
import pandas as pd
import pytest
import scipy.sparse as sp

from app.ml.training.content_understanding.bundles import components as C
from app.ml.training.content_understanding.experiments import data as D
from app.ml.training.content_understanding.experiments.labels import spec

WORDS = ["chai", "pav", "bhaji", "recipe", "tour", "mumbai", "street", "review", "kulfi", "dosa",
         "skincare", "serum", "budget", "phone", "camera", "yoga", "trip", "hotel", "aaj", "hum",
         "karo", "#ad", "sponsored", "link", "आज", "हम"]  # fmt: skip


def synthetic_data(n: int = 360, seed: int = 0) -> D.Data:
    """A small frame with every column A, the language model and the masks read."""
    rng = np.random.default_rng(seed)
    cats = list(spec("category").labels)[:4]
    com = list(spec("commercial_intent").labels)
    lang = list(spec("language").labels)
    rows = []
    for i in range(n):
        c = cats[i % 4]
        text = " ".join(rng.choice(WORDS, rng.integers(3, 14))) + f" {c.split('_')[0]}"
        rows.append({
            "post_id": f"p{i:04d}", "creator_pid": f"c{i % 40:02d}",
            "split": "validation" if i % 5 == 0 else "train", "sample_weight": 1.0,
            "category": c, "category_state": "labeled",
            "commercial_intent": com[i % len(com)], "commercial_intent_state": "labeled",
            "language": lang[i % 3], "language_state": "labeled",
            "model_input_256": "query: " + text, "language_input": text, "body_clean": text,
            "has_language_hashtag": bool(i % 7 == 0),
        })  # fmt: skip
    f = pd.DataFrame(rows)
    for c in D.STRUCTURED:
        if not c.startswith("script_"):
            f[c] = rng.integers(0, 5, n).astype(float)
    shares = np.array([D.script_shares(t) for t in f.body_clean])
    for i, k in enumerate(D.SCRIPTS):
        f[f"script_{k}"] = shares[:, i]
    f["holdout"] = False
    prior = rng.dirichlet(np.ones(14), n).astype(np.float32)
    return D.Data(frame=f, prior=prior, vectors={})


def test_tfidf_and_linear_parts_reproduce_sklearn_exactly(tmp_path):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression

    data = synthetic_data()
    texts = data.frame.language_input.to_numpy()
    for an, ng in (("word", (1, 2)), ("char_wb", (2, 5))):
        vec = TfidfVectorizer(analyzer=an, ngram_range=ng, min_df=3, sublinear_tf=True,
                              dtype=np.float32).fit(texts[:200])  # fmt: skip
        part = C.TfidfPart.from_vectorizer(vec)
        part.save(tmp_path, an)
        back = C.TfidfPart.load(tmp_path, an)
        assert abs(vec.transform(texts) - back.transform(texts)).max() < 1e-6
    X = vec.transform(texts)
    y = np.arange(len(texts)) % 3
    clf = LogisticRegression(C=4, max_iter=300, tol=1e-3).fit(X, y)
    lin = C.LinearPart.from_classifier(clf, 5)
    lin.save(tmp_path, "lin")
    p = C.LinearPart.load(tmp_path, "lin").proba(X)
    assert p.shape == (len(texts), 5) and np.allclose(p[:, 3:], 0)
    assert np.abs(p[:, :3] - clf.predict_proba(X)).max() == 0


def test_export_parts_reproduce_their_refit_on_synthetic_data(tmp_path):
    from app.ml.training.content_understanding.bundles import export_a as E
    from app.ml.training.content_understanding.experiments import approaches as ap

    data = synthetic_data()
    tf = ap.TfidfFeatures(data, "model_input")
    s = spec("category")
    stored = np.zeros((int(ap.rows(data, s, True).val.sum()), len(s.labels)))
    r = E.export_category_like(data, "category", {"C": 4, "class_weight": "sqrt"}, tf,
                               tmp_path / "a_category", stored)  # fmt: skip
    assert r["bundle_vs_refit"]["max_abs_diff"] < E.PROB_TOL
    assert r["bundle_vs_refit"]["argmax_agreement"] == 1.0
    assert (tmp_path / "a_category" / "component.json").exists()


def test_export_language_part_reproduces_its_refit(tmp_path, monkeypatch):
    from app.ml.training.content_understanding.bundles import export_a as E
    from app.ml.training.content_understanding.experiments import approaches as ap
    from app.ml.training.content_understanding.experiments.phase5 import language as LANG

    data = synthetic_data()
    monkeypatch.setattr(LANG, "MIN_CREATORS", 2)
    _, lex = LANG.lexicon_ratio(data)
    fin = {"romanised_hindi_sha256": hashlib.sha256(LANG.lexicon_bytes(lex)).hexdigest(),
           "language_model": {"params": {"C": 2, "class_weight": "sqrt"}}}  # fmt: skip
    s = spec("language")
    stored = np.zeros((int(ap.rows(data, s, True).val.sum()), len(s.labels)))
    r = E.export_language(data, fin, tmp_path / "a_language", stored)
    assert r["bundle_vs_refit"]["max_abs_diff"] < E.PROB_TOL
    meta = json.loads((tmp_path / "a_language" / "component.json").read_text())
    assert meta["lexicon_sha256"] == fin["romanised_hindi_sha256"]


def test_scaler_round_trip(tmp_path):
    sc = C.Scaler(np.array([1.0, 2.0]), np.array([2.0, 4.0]))
    sc.save(tmp_path, "s")
    assert np.allclose(C.Scaler.load(tmp_path, "s").apply(np.array([[3.0, 6.0]])), [[1.0, 1.0]])
    assert sp.issparse(sp.csr_matrix(np.zeros((1, 1))))


@pytest.mark.parametrize("dim", ["category", "commercial_intent", "language"])
def test_synthetic_frame_has_labelled_rows(dim):
    assert spec(dim).mask(synthetic_data().frame).sum() > 100


# ---------- loader pieces ----------


def _bundle(tmp_path, files: dict[str, bytes]):
    from app.ml.training.content_understanding.bundles import predict as P

    root = tmp_path / "b"
    root.mkdir()
    for name, data in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    comp = {"name": "x", "role": "r", "files": {n: P.sha256(root / n) for n in files}}
    (root / "manifest.json").write_text(
        json.dumps({"kind": P.BUNDLE_KIND, "name": "b", "components": [comp]})
    )
    names = sorted([*files, "manifest.json"])
    (root / "SHA256SUMS").write_text("".join(f"{P.sha256(root / n)}  {n}\n" for n in names))
    return root


def test_verify_bundle_refuses_changed_missing_or_extra_files(tmp_path):
    from app.ml.training.content_understanding.bundles import predict as P

    root = _bundle(tmp_path, {"a/x.npz": b"one", "c1/SHA256SUMS": b"inner"})
    assert P.verify_bundle(root)["name"] == "b"
    (root / "a/x.npz").write_bytes(b"two")
    with pytest.raises(P.BundleError, match="changed"):
        P.verify_bundle(root)
    (root / "a/x.npz").write_bytes(b"one")
    (root / "extra.txt").write_text("?")
    with pytest.raises(P.BundleError, match="differ"):
        P.verify_bundle(root)
    (root / "extra.txt").unlink()
    (root / ".DS_Store").write_text("finder")  # dotfiles are ignored
    assert P.verify_bundle(root)
    (root / "c1/SHA256SUMS").unlink()
    with pytest.raises(P.BundleError, match="missing"):
        P.verify_bundle(root)


def test_structured_rows_equal_the_training_features():
    from app.ml.training.content_understanding.bundles.predict import structured_rows

    data = synthetic_data()
    assert (
        np.abs(structured_rows(data.frame, data.prior) - D.structured(data, "category")).max() == 0
    )


def test_decide_multi_applies_the_threshold_and_the_format_cap():
    from app.ml.training.content_understanding.bundles.predict import decide_multi

    scores = np.array([[0.9, 0.8, 0.7, 0.1], [0.2, 0.1, 0.0, 0.05]])
    fitted = {"thr": [0.5, 0.5, 0.5, 0.5]}
    pred, thr = decide_multi(scores, "shrunk", fitted, "subject_tags")
    assert pred[0].tolist() == [True, True, True, False] and not pred[1].any()
    pred, _ = decide_multi(scores, "shrunk", fitted, "editorial_format")
    assert pred[0].tolist() == [True, True, False, False]  # at most 2 formats


def test_decide_single_rule_one_hot_is_confident_and_tau_abstains():
    from app.ml.training.content_understanding.bundles.predict import decide_single

    probs = np.array([[0.5, 0.3, 0.2], [0.0, 1.0, 0.0]])
    r = decide_single(probs, np.array(["MODEL", "RULE"]), 1.0, 0.6)
    assert r["index"].tolist() == [0, 1] and r["abstain"].tolist() == [True, False]
    assert r["confidence"][1] == 1.0


def test_record_decisions_cover_every_dimension_once():
    from app.ml.training.content_understanding.bundles import assemble as A

    rec = json.loads(A.RECORD.read_text())
    seen = []
    for b in A.BUNDLES.values():
        cal, d141 = A.decisions(rec, b["dimensions"])
        seen += [*cal, *d141]
        for d in cal.values():
            assert d["temperature"] > 0 and 0 < d["tau"] < 1
        for d in d141.values():
            assert d["decision_rule"]["rule"] == "shrunk"
    assert sorted(seen) == sorted(["category", "subcategory", "subject_tags", "editorial_format",
                                   "intent", "commercial_intent", "language"])  # fmt: skip
    cal, _ = A.decisions(rec, ["commercial_intent", "language"])
    assert cal["commercial_intent"]["rules_kept"] == ["C1_disclosure"]
    assert cal["language"]["rules_kept"] == ["L_other_indic"]
