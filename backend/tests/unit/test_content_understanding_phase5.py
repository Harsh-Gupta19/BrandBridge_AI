"""Phase 5: commercial and language rules, calibration, abstain, romanised-Hindi word list."""

import numpy as np
import pandas as pd
import pytest

from app.ml.training.content_understanding.experiments.phase5 import abstain as A
from app.ml.training.content_understanding.experiments.phase5 import calibrate as C
from app.ml.training.content_understanding.experiments.phase5 import language as L
from app.ml.training.content_understanding.experiments.phase5 import rules as R


def _posts(**cols):
    n = len(next(iter(cols.values())))
    base = {
        "body_clean": [""] * n,
        "hashtags_disclosure": [[] for _ in range(n)],
        "affiliate_flag": [0] * n,
        "n_links_affiliate": [0] * n,
        "n_links_marketplace": [0] * n,
        "n_links_payment_booking": [0] * n,
        "n_links_course_shop": [0] * n,
    }
    return pd.DataFrame({**base, **cols})


# ---------- commercial rules ----------


def test_committed_commercial_rules_put_disclosure_before_affiliate():
    rules = R.load_rules(R.COMMERCIAL_RULES)
    assert rules.names == ["C1_disclosure", "C2_affiliate", "C3_self_selling"]
    assert [rules.label_of(n) for n in rules.names] == [
        "brand_sponsored",
        "affiliate_marketplace",
        "self_promotion",
    ]
    c1 = rules.rules[0]
    assert "affiliate" not in c1["hashtags"]  # affiliate wording belongs to C2 (D113)
    assert not any("affiliate" in p for p in c1["patterns"])
    assert len(rules.sha256) == 64


def test_commercial_rules_fire_on_tags_patterns_links_and_combos():
    rules = R.load_rules(R.COMMERCIAL_RULES)
    f = _posts(
        body_clean=[
            "new reel",
            "In collaboration with a brand",
            "use my code SAVE10 on amazon",
            "use my code SAVE10",
            "Book a session with me",
            "just a vlog",
        ],
        hashtags_disclosure=[["ad"], [], [], [], [], ["affiliate"]],
        n_links_course_shop=[0, 0, 0, 0, 0, 1],
    )
    fired = R.commercial_fired(f, rules)
    assert fired.C1_disclosure.tolist() == [True, True, False, False, False, False]
    assert fired.C2_affiliate.tolist() == [False, False, True, False, False, True]
    assert fired.C3_self_selling.tolist() == [False, False, False, False, True, True]
    names = R.first_match(fired, rules.names)
    assert names.tolist() == [
        "C1_disclosure",
        "C1_disclosure",
        "C2_affiliate",
        "",
        "C3_self_selling",
        "C2_affiliate",
    ]
    only_c3 = R.first_match(fired, rules.names, kept={"C3_self_selling"})
    assert only_c3.tolist() == ["", "", "", "", "C3_self_selling", "C3_self_selling"]


def test_rule_precision_interval_and_keep_flag():
    hit = np.array([1, 1, 1, 1, 0, 0], bool)
    correct = np.array([1, 1, 1, 0, 1, 0], bool)
    w = np.ones(6)
    cr = np.array(["a", "a", "b", "c", "d", "d"])
    p = R.precision_ci(hit, correct, w, cr, n_boot=200)
    assert p["fired"] == 4 and p["correct"] == 3 and p["precision"] == pytest.approx(0.75)
    assert p["ci95"][0] <= 0.75 <= p["ci95"][1]
    assert not R.keep_decision(p)["kept"]
    ok = R.keep_decision({"precision": 0.95, "ci95": [0.85, 0.99]})
    assert ok["kept"] and ok["flag_lower_bound"]
    assert R.precision_ci(np.zeros(3, bool), correct[:3], w[:3], cr[:3])["precision"] is None


def test_override_marks_rule_decisions():
    rules = R.load_rules(R.COMMERCIAL_RULES)
    labels = ["brand_sponsored", "affiliate_marketplace", "self_promotion", "organic"]
    model = np.array([[0.1, 0.1, 0.1, 0.7], [0.1, 0.1, 0.1, 0.7]])
    out, by = R.override(model, np.array(["C1_disclosure", ""], dtype=object), rules, labels)
    assert out[0].argmax() == 0 and np.array_equal(out[1], model[1])
    assert by.tolist() == ["RULE", "MODEL"]


# ---------- language rules ----------


def test_language_script_rules():
    rules = R.load_rules(R.LANGUAGE_RULES)
    texts = pd.Series(
        ["🔥🔥 123", "நன்றி நண்பர்களே", "यह बहुत अच्छा है", "आज ka plan kya hai bhai", "hello friends"]
    )
    fired = R.language_fired(texts, rules)
    names = R.first_match(fired, rules.names)
    assert names.tolist() == ["L_no_letters", "L_other_indic", "L_devanagari", "L_mixed", ""]
    assert [rules.label_of(n) for n in names[:4]] == [
        "unclear",
        "other_indian_languages_and_dialects",
        "hindi",
        "hinglish",
    ]


# ---------- calibration ----------


def _logits_probs(n=4000, k=4, seed=0, t_true=2.5):
    rng = np.random.default_rng(seed)
    z = rng.normal(size=(n, k)) * 2
    p_true = np.exp(z) / np.exp(z).sum(1, keepdims=True)
    gold = np.array([rng.choice(k, p=row) for row in p_true])
    over = np.exp(z * t_true) / np.exp(z * t_true).sum(1, keepdims=True)  # overconfident
    return over, gold, t_true


def test_temperature_recovers_overconfidence_and_lowers_ece():
    probs, gold, t_true = _logits_probs()
    w = np.ones(len(gold))
    t = C.fit_temperature(probs, gold, w)
    assert t == pytest.approx(t_true, rel=0.15)
    before = C.reliability(probs, gold, w)["ece"]
    after = C.reliability(C.apply_temperature(probs, t), gold, w)["ece"]
    assert after < before and after < 0.05


def test_cross_fitted_temperature_uses_the_other_fold():
    probs, gold, _ = _logits_probs(n=2000)
    w = np.ones(len(gold))
    creators = np.array([f"c{i % 40}" for i in range(len(gold))])
    cal, temps = C.cross_fit_temperature(probs, gold, w, creators)
    folds = C.folds_of(creators)
    for f in (0, 1):
        fit = folds != f
        t = C.fit_temperature(probs[fit], gold[fit], w[fit])
        assert temps[f"fold_{f}"] == pytest.approx(t)
        assert np.allclose(cal[folds == f], C.apply_temperature(probs[folds == f], t))


def test_zero_probability_classes_stay_zero_under_any_temperature():
    probs = np.array([[0.7, 0.3, 0.0, 0.0], [0.0, 0.0, 0.0, 0.0], [0.5, 0.0, 0.5, 0.0]])
    for t in (0.5, 1.0, 3.0):
        out = C.apply_temperature(probs, t)
        assert np.all(out[probs == 0] == 0)
        assert np.allclose(out[[0, 2]].sum(1), 1) and np.all(out[1] == 0)
    assert np.allclose(C.apply_temperature(probs, 1.0), probs)
    # a gold label outside the support costs the same at every T, so it cannot push T up
    gold = np.array([2, 0, 1])
    w = np.ones(3)
    assert C.nll(C.apply_temperature(probs, 1.0), gold, w) > 0


# ---------- abstain ----------


def test_cross_fitted_tau_gives_about_the_target_coverage():
    rng = np.random.default_rng(1)
    conf = rng.uniform(size=5000)
    w = np.ones(5000)
    creators = np.array([f"c{i % 100}" for i in range(5000)])
    tau, fitted = A.cross_fit_tau(conf, w, creators)
    assert np.mean(conf >= tau) == pytest.approx(0.90, abs=0.02)
    assert set(fitted) == {"fold_0", "fold_1", "final"}


def test_risk_coverage_ends_at_the_overall_error():
    conf = np.array([0.9, 0.8, 0.7, 0.6])
    correct = np.array([1, 1, 0, 0])
    rc = A.risk_coverage(conf, correct, np.ones(4), points=4)
    assert rc["curve"][0] == {"coverage": 0.25, "risk": 0.0}
    assert rc["curve"][-1] == {"coverage": 1.0, "risk": 0.5}
    at = A.at_tau(conf, correct, np.ones(4), np.full(4, 0.75))
    assert at["coverage"] == 0.5 and at["risk_covered"] == 0.0 and at["abstain"].sum() == 2


# ---------- romanised-Hindi word list ----------


def test_word_list_needs_enough_creators_and_hinglish_lean():
    texts, labels, creators = [], [], []
    for i in range(40):  # "hai" in hinglish posts of 20 creators; "yaar" from one creator only
        texts.append("kya scene hai bhai" + (" yaar" if i < 30 else ""))
        labels.append("hinglish")
        creators.append("solo" if i < 30 else f"h{i}")
    for i in range(40):
        texts.append("what a scene today")
        labels.append("english")
        creators.append(f"e{i}")
    for i in range(12):
        texts.append("kya scene hai")
        labels.append("hinglish")
        creators.append(f"x{i}")
    lex = L.build_lexicon(texts, labels, creators)
    assert "hai" in lex and "kya" in lex
    assert "yaar" not in lex  # fewer than 10 creators
    assert "scene" not in lex  # used by both languages
    assert L.ratio("kya hai", lex) == 1.0 and L.ratio("", lex) == 0.0


def test_svg_chart_is_self_contained():
    from app.ml.training.content_understanding.experiments.phase5 import report

    svg = report.line_svg({"A x": [(0, 0), (0.5, 0.4), (1, 1)]}, "t", "x", "y", diagonal=True)
    assert svg.startswith("<svg") and "<polyline" in svg and "http" in svg.split(">")[0]
    assert "script" not in svg and "href" not in svg


def test_word_list_lives_outside_git_and_its_hash_is_committed():
    from app.ml.training.content_understanding.experiments.phase3 import ROOT

    assert L.LEXICON == ROOT / "data/content_understanding/phase5/romanised_hindi_v1.json"
    assert len(L.committed_sha()) == 64
    raw = L.lexicon_bytes({"hai": 1.2, "bhai": 2.0})
    assert raw == L.lexicon_bytes({"bhai": 2.0, "hai": 1.2})  # order-independent bytes
