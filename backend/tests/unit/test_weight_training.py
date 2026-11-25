"""Phase 9 learned weights: the non-negative trainer (app/ml/training/weights.py), the learned
configuration (app/services/matching_training.py) and the label checks and refusals of the
harness (app/services/matching_evaluation.py, scripts/evaluate_matching.py)."""

import math
import random
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.matching.config import BRAND_COMPONENTS, CREATOR_COMPONENTS, load_matching_config
from app.ml.training import weights as wt
from app.services import matching_evaluation as ev
from app.services import matching_training as mt

FEATURES = ("a", "b", "c")


def _rows(n, objective="AWARENESS", seed=1):
    """y depends on a strongly, on b weakly, and against c (which must stay at 0)."""
    rng = random.Random(seed)
    rows = []
    for _ in range(n):
        v = {f: rng.random() for f in FEATURES}
        z = 6 * v["a"] + 1.5 * v["b"] - 3 * v["c"] - 2.5
        y = int(rng.random() < 1 / (1 + math.exp(-z)))
        rows.append(wt.Row(values=v, missing={f: False for f in FEATURES}, y=y,
                           objective=objective))
    return rows


def test_the_trainer_keeps_coefficients_non_negative_and_ranks_the_features():
    side = wt.learn_brand(_rows(600), FEATURES, 1e-3)
    assert side.mode == "per_objective"
    w = side.weights["AWARENESS"]
    assert all(v >= 0 for v in w.values())
    assert w["c"] == 0.0  # a negative effect is clipped at 0, never a negative weight
    assert w["a"] > w["b"] > 0
    assert math.isclose(math.fsum(w.values()), 1.0, abs_tol=1e-9)
    assert all(f.converged for f in side.fits)


def test_missing_indicators_are_free_and_not_weights():
    rows = _rows(400)
    rows = [wt.Row(values={**r.values, "b": 0.5}, missing={**r.missing, "b": True}, y=r.y,
                   objective=r.objective) if i % 2 else r for i, r in enumerate(rows)]
    fit = wt.learn_brand(rows, FEATURES, 1e-3).fits[0]
    assert "missing_b" in fit.coef
    assert set(wt.learn_brand(rows, FEATURES, 1e-3).weights["AWARENESS"]) == set(FEATURES)


def test_few_labels_per_objective_fit_one_pooled_model_with_reach_and_budget_interactions():
    features = ("content_fit", "reach_fit", "budget_fit")
    rng = random.Random(3)
    rows = []
    for i in range(240):
        objective = "SALES" if i % 3 else "AWARENESS"
        v = {f: rng.random() for f in features}
        y = int(v["budget_fit"] + (v["reach_fit"] if objective == "AWARENESS" else 0) > 0.9)
        rows.append(wt.Row(values=v, missing={f: False for f in features}, y=y,
                           objective=objective))
    side = wt.learn_brand(rows, features, 1e-3, min_per_objective=150)  # AWARENESS has 80
    assert side.mode == "pooled_interactions"
    assert {"reach_fit:AWARENESS", "reach_fit:SALES", "budget_fit:SALES"} <= set(
        side.fits[0].coef)
    assert "reach_fit" not in side.fits[0].coef  # only per-objective reach / budget columns
    assert side.weights["AWARENESS"]["reach_fit"] > side.weights["SALES"]["reach_fit"]


def test_normalise_rounds_to_a_sum_of_exactly_one_and_refuses_all_zero():
    w = wt.normalise({"a": 1.0, "b": 1.0, "c": 1.0}, FEATURES)
    assert math.fsum(w.values()) == pytest.approx(1.0, abs=1e-9)
    assert wt.normalise({"a": 0.0, "b": -1.0}, FEATURES) is None


def test_the_learned_configuration_changes_only_the_weights_and_keeps_hand_weights_without_data():
    base = load_matching_config()
    brand = wt.SideWeights({"SALES": {f: (1.0 if f == "budget_fit" else 0.0)
                                      for f in BRAND_COMPONENTS}}, [], "per_objective")
    creator = wt.SideWeights({"": {f: (1.0 if f == "pay_fit" else 0.0)
                                   for f in CREATOR_COMPONENTS}}, [], "creator")
    learned = mt.learned_config(base, brand, creator, {"status": "candidate"})
    assert learned.scoring.version == "scoring-v2"
    assert learned.scoring.learned_from == {"status": "candidate"}
    assert learned.scoring.brand_side["SALES"]["budget_fit"] == 1.0
    assert learned.scoring.brand_side["LAUNCH"] == base.scoring.brand_side["LAUNCH"]
    assert learned.eligibility == base.eligibility and learned.gate == base.gate  # never touched
    flag = mt.deal_flag(base, learned)
    assert flag["learned"] == 0.0 and flag["flagged"] is False
    big = mt.learned_config(base, brand, wt.SideWeights(
        {"": {f: (0.6 if f == "deal_model_fit" else 0.4 if f == "pay_fit" else 0.0)
              for f in CREATOR_COMPONENTS}}, [], "creator"), {})
    assert mt.deal_flag(base, big)["flagged"] is True


def test_the_ablations_are_valid_configurations():
    base = load_matching_config()
    ab = ev.ablation_configs(base)
    assert all(w["budget_fit"] == 0 for w in ab["no_budget_fit"].scoring.brand_side.values())
    assert ab["raw_cosine"].scoring.similarity_rescale.low == 0.0
    assert ab["no_intent_fit"].scoring.content_fit.intent_fit == 0.0
    names = [v.name for v in ev.variants(base)]
    assert names[:5] == ["E1", "E2", "E3", "E4", "E5"] and "E5b" not in names
    assert "E5b" in [v.name for v in ev.variants(base, base)]


# ---- label checks ---------------------------------------------------------------------------


def _label(split, source, *, brand_split=None, creator=None, rationale="ok", b=2, c=1):
    return {"id": uuid4(), "campaign_id": uuid4(), "creator_id": creator or uuid4(),
            "rater_id": "r", "brand_rating": b, "creator_rating": c, "label_source": source,
            "rubric_version": "pair-rubric-v1", "rationale": rationale, "ml_split": split,
            "brand_split": brand_split or split}


def test_the_checks_refuse_every_mixed_or_leaking_label_set():
    good = [_label("train", "pairs-v4-ai-train"), _label("validation", "pairs-v4-ai-val"),
            _label("test", "pairs-v1-human"), _label("test", "pairs-v2-rubric")]
    assert ev.check_labels(good, held_out=[]) == []
    held = uuid4()
    cases = {
        "split differs": _label("train", "pairs-v4-ai-train", brand_split="test"),
        "AI on test": _label("test", "pairs-v4-ai-train"),
        "human outside test": _label("validation", "pairs-v1-human"),
        "held-out": _label("train", "pairs-v4-ai-train", creator=held),
        "no split": _label(None, "pairs-v4-ai-train", brand_split="train"),
    }
    for what, bad in cases.items():
        assert ev.check_labels([*good, bad], held_out=[str(held)]), what
    spans = ev.check_labels([*good, _label("validation", "pairs-v4-ai-train")], held_out=[])
    assert any("spans splits" in p for p in spans)


def test_labels_are_one_per_pair_averaged_and_unsure_can_be_left_out():
    campaign, creator = uuid4(), uuid4()
    a = {**_label("test", "pairs-v1-human", b=3, c=1), "campaign_id": campaign,
         "creator_id": creator}
    b = {**_label("test", "pairs-v1-human", b=1, c=1), "campaign_id": campaign,
         "creator_id": creator}
    rubric = {**_label("test", "pairs-v2-rubric"), "campaign_id": campaign}
    labels = ev.labels_for([a, b, rubric], "test")
    assert len(labels) == 1 and labels[0].brand_rating == 2.0 and len(labels[0].ids) == 2
    unsure = _label("train", "pairs-v4-ai-train", rationale="[unsure] close call")
    sure = _label("train", "pairs-v4-ai-train")
    assert len(ev.labels_for([unsure, sure], "train")) == 2
    assert len(ev.labels_for([unsure, sure], "train", drop_unsure=True)) == 1
    assert ev.label_summary(ev.labels_for([unsure, sure], "train"))["unsure"] == 1
    assert ev.dataset_version(labels) == ev.dataset_version(list(labels))
    assert len(ev.dataset_version(labels)) == 32


# ---- script refusals ------------------------------------------------------------------------


def _deps(host="127.0.0.1", tty=True, typed=""):
    from scripts._matching_eval import Deps

    def no_session():
        raise AssertionError("no database session may be opened")

    return Deps(session=no_session, input=lambda _: typed, isatty=lambda: tty,
                out=lambda _: None, target=lambda: (host, 5432, "/db"))


def test_the_test_split_is_refused_without_final_test():
    from scripts import evaluate_matching

    result = evaluate_matching.main(["--split", "test"], _deps())
    assert "final test" in result["refused"] and result["written"] == 0


def test_apply_writes_only_to_a_local_database_after_the_typed_phrase():
    from scripts._matching_eval import confirm

    report: dict = {}
    assert confirm(_deps(host="db.supabase.co"), "x", report) is False
    assert "local database" in report["refused"]
    report = {}
    assert confirm(_deps(tty=False), "x", report) is False and "terminal" in report["refused"]
    report = {}
    assert confirm(_deps(typed="nope"), "x", report) is False
    assert confirm(_deps(typed="x"), "x", {}) is True


def test_the_service_refuses_test_without_permission():
    service = ev.MatchingEvaluationService.__new__(ev.MatchingEvaluationService)
    service._repo = SimpleNamespace(pair_labels=lambda: [])
    with pytest.raises(ev.EvaluationRefused, match="final test"):
        service.checked_labels("test", [])
    with pytest.raises(ev.EvaluationRefused, match="unknown split"):
        service.checked_labels("holdout", [])


# ---- final test (docs/matching/final_test_plan.md) ------------------------------------------


def test_on_test_an_adjudicated_label_overrides_the_human_ratings_of_its_pair():
    campaign, creator, other = uuid4(), uuid4(), uuid4()
    v1 = [{**_label("test", "pairs-v1-human", b=b, c=0), "campaign_id": campaign,
           "creator_id": creator} for b in (0, 1)]
    adj = {**_label("test", "pairs-v2-human-adj", b=3, c=3), "campaign_id": campaign,
           "creator_id": creator}
    plain = [{**_label("test", "pairs-v1-human", b=b, c=2), "campaign_id": campaign,
              "creator_id": other} for b in (1, 2)]
    labels = {lb.creator_id: lb for lb in ev.labels_for([*v1, adj, *plain], "test")}
    assert (labels[creator].brand_rating, labels[creator].creator_rating) == (3.0, 3.0)
    assert labels[creator].sources == ("pairs-v2-human-adj",)
    assert labels[other].brand_rating == 1.5  # v1 only: averaged
    rubric = ev.labels_for([*v1, adj, {**_label("test", "pairs-v2-rubric"),
                                       "campaign_id": campaign}], "test",
                           sources=[ev.RUBRIC_SOURCE])
    assert [lb.sources for lb in rubric] == [("pairs-v2-rubric",)]  # never mixed


def test_e5b_brand_takes_the_learned_brand_side_and_the_hand_creator_side():
    base = load_matching_config()
    brand = wt.SideWeights({"SALES": {f: (1.0 if f == "budget_fit" else 0.0)
                                      for f in BRAND_COMPONENTS}}, [], "per_objective")
    creator = wt.SideWeights({"": {f: (1.0 if f == "deal_model_fit" else 0.0)
                                   for f in CREATOR_COMPONENTS}}, [], "creator")
    learned = mt.learned_config(base, brand, creator, {})
    by_name = {v.name: v for v in ev.variants(base, learned)}
    brand_only = by_name["E5b-brand"].config
    assert brand_only.scoring.brand_side == learned.scoring.brand_side
    assert brand_only.scoring.creator_side == base.scoring.creator_side
    assert by_name["E5b"].config is learned


def _final_args(tmp_path, **changes):
    from scripts import evaluate_matching

    learned = tmp_path / "scoring-v2.yaml"
    learned.write_text("x")
    argv = ["--split", "test", "--final-test", "--learned", str(learned),
            "--learned-sha", evaluate_matching.sha256(learned), "--out", str(tmp_path / "out")]
    args = evaluate_matching.parser().parse_args(argv)
    for key, value in changes.items():
        setattr(args, key, value)
    return args


def test_the_final_test_runs_only_as_planned_and_only_once(tmp_path, monkeypatch):
    from scripts import evaluate_matching as em

    plan = tmp_path / "plan.md"
    plan.write_text("plan")
    monkeypatch.setattr(em, "PLAN", plan)
    assert em.final_test_refusal(_final_args(tmp_path)) is None
    assert "no --variant" in em.final_test_refusal(_final_args(tmp_path, variant=["E5"]))
    assert "needs --learned" in em.final_test_refusal(_final_args(tmp_path, learned_sha=None))
    assert "not the planned" in em.final_test_refusal(_final_args(tmp_path, learned_sha="0" * 64))
    assert "--split test" in em.final_test_refusal(_final_args(tmp_path, split="validation"))
    out = tmp_path / "out"
    out.mkdir()
    (out / "final_test_started_20261126T000000Z.json").write_text("{}")
    assert "runs once" in em.final_test_refusal(_final_args(tmp_path))
    monkeypatch.setattr(em, "PLAN", tmp_path / "missing.md")
    (out / "final_test_started_20261126T000000Z.json").unlink()
    assert "plan comes before" in em.final_test_refusal(_final_args(tmp_path))


def test_the_decision_rule_prefers_e5b_brand_and_otherwise_keeps_the_hand_weights():
    from scripts.evaluate_matching import decision

    def result(values):
        keys = ("ndcg5_mutual", "ndcg5_brand", "ndcg5_creator", "mismatch5")
        return SimpleNamespace(per_campaign={f"c{i}": {k: v for k in keys}
                                             for i, v in enumerate(values)})

    hand = [0.5 + 0.01 * (i % 7) for i in range(40)]
    better = [v + 0.05 for v in hand]
    same = list(hand)
    both = decision({"E5": result(hand), "E5b-brand": result(better), "E5b": result(better)})
    assert both["qualified"] == ["E5b-brand", "E5b"] and both["outcome"] == "E5b-brand"
    only_full = decision({"E5": result(hand), "E5b-brand": result(same), "E5b": result(better)})
    assert only_full["outcome"] == "E5b"
    none = decision({"E5": result(hand), "E5b-brand": result(same), "E5b": result(same)})
    assert none["qualified"] == [] and "scoring-v1" in none["outcome"]
