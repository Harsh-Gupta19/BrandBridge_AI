"""Phase 3 harness on synthetic fixtures: gate (content on / off, vectors, R4 re-run), cache rows,
re-scoring, metrics, views and the frozen-label loader."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import numpy as np
import pytest

from app.core.matching.config import load_matching_config
from app.ml.evaluation import metrics as hm
from app.ml.training.matching_experiment import features_cache as fc
from app.ml.training.matching_experiment import gate
from app.ml.training.matching_experiment import labels as lb
from app.ml.training.matching_experiment import metrics as mx
from app.ml.training.matching_experiment import scoring as sc
from app.repositories.content_intelligence_repo import CONTENT_TASKS
from app.services import eligibility_v4 as rules
from app.services.pair_engine import PairInput, PoolStats, ScoringFacts
from app.services.pair_scoring import CampaignInputs, PairScoringService

CONFIG = load_matching_config("scoring-v2")
REVISION = "fd1525a9fd15316a2d503bf26ab031a61d056e98"
C1, C2, C3 = uuid.UUID(int=11), uuid.UUID(int=12), uuid.UUID(int=13)
CAMPAIGN = uuid.UUID(int=1)
MODELS = {t: uuid.UUID(int=100 + i) for i, t in enumerate(("OUTPUT01", "COMMERCIAL_INTENT", "LANGUAGE"))}


def _loaded(campaign_id: uuid.UUID = CAMPAIGN) -> CampaignInputs:
    campaign = rules.CampaignFacts(campaign_id=campaign_id, brand_id=uuid.UUID(int=2), objective="AWARENESS",
                                   languages=["hi"], platforms=["INSTAGRAM"], category="food_and_cooking")
    creators = [rules.CreatorFacts(creator_id=c, languages=["hi"], categories=["food_and_cooking"],
                                   accounts=[rules.Account("INSTAGRAM", followers=f, engagement_rate=0.03)])
                for c, f in ((C1, 20_000), (C2, 600_000), (C3, 5_000))]
    run = rules.evaluate_all(creators, campaign, CONFIG.eligibility, CONFIG.files["eligibility"].sha256)
    pool = PoolStats.build(creators, campaign.platforms)
    inputs = {c.creator_id: PairInput(rules.PairFacts(c, campaign), ScoringFacts()) for c in creators}
    return CampaignInputs(campaign, run, pool, inputs)


def _summary(language: str) -> dict:
    return {"model_versions": {k: str(v) for k, v in MODELS.items()}, "category_shares": {"food_and_cooking": 1.0},
            "sponsored_share": 0.1, "intent_shares": {"teach": 1.0}, "intent_posts": 12,
            "language_shares": {language: 1.0}}


def _cluster(label="food_and_cooking"):
    v = np.ones(384, np.float32) / np.sqrt(384)
    return SimpleNamespace(id=uuid.UUID(int=900), label=label, share=1.0, category_id=label, embedding=v,
                           encoder_revision=REVISION, engagement={"lift": 1.2}, exemplar_item_ids=("p1",))


def _language(loaded, creator):
    return next(o.outcome.value for o in loaded.run.pairs[creator].outcomes if o.code == "LANGUAGE")


# ---- gate ----------------------------------------------------------------------------------------

def test_content_off_without_vectors_is_todays_behaviour_exactly():
    loaded = _loaded()
    assert gate.prepare(loaded, content=None, vectors=None, creator_key={}, config=CONFIG) is loaded
    from app.services.pair_engine import PairEngine

    expected = {c: PairEngine().score(pi, CONFIG, loaded.pool, eligibility=loaded.run.pairs[c])
                for c, pi in loaded.inputs.items()}
    assert gate.score(loaded, CONFIG) == expected


def _on(mode, language_map=()):
    content = {C1: gate.CreatorContentInput(_summary("english"), [_cluster()]),
               C2: gate.CreatorContentInput(_summary("hindi"), [])}
    return gate.prepare(_loaded(), content=content, vectors=None, creator_key={}, config=CONFIG, r4_mode=mode,
                        language_map=language_map)


def test_content_on_with_r4_off_reads_language_as_content_off_but_reruns_eligibility():
    loaded = _loaded()
    on = _on("off")
    assert on.run is not loaded.run and not on.campaign.content_models_active
    assert _language(on, C1) == "PASS" and _language(on, C2) == "PASS"
    assert on.inputs[C1].scoring.content is not None and on.inputs[C1].pair.creator.language_shares == {"english": 1.0}
    assert on.inputs[C3].scoring.content is None and on.inputs[C3].scoring.content_reason == gate.NO_SUMMARY_REASON
    assert _language(loaded, C1) == "PASS"  # the content-off inputs are untouched


def test_production_r4_shows_the_key_mismatch_and_mapping_resolves_it():
    production = _on("production")
    assert production.campaign.content_models_active
    assert _language(production, C1) == "REVIEW" and _language(production, C2) == "REVIEW"  # "hindi" != "hi"
    mapped = _on("mapped", (("hi", ("hindi", "hinglish")), ("en", ("english", "hinglish"))))
    assert _language(mapped, C1) == "REVIEW" and _language(mapped, C2) == "PASS"
    assert mapped.inputs[C2].pair.creator.language_shares == {"hi": 1.0, "en": 0.0}


def test_r4_modes_are_checked():
    with pytest.raises(gate.LanguageMapError):
        _on("mapped")
    with pytest.raises(ValueError):
        _on("sometimes")
    assert gate.mapped_shares({"hinglish": 0.5, "english": 0.25}, (("en", ("english", "hinglish")),)) == {"en": 0.75}


def test_content_signals_match_content_for():
    entry = gate.CreatorContentInput(dict(_summary("hindi"), removed_categories=["travel"]),
                                     [_cluster(), _cluster("travel")])
    ours, _ = gate.content_for(entry)
    active = {task: SimpleNamespace(id=MODELS[key])
              for task, key in zip(sorted(CONTENT_TASKS), ("OUTPUT01", "COMMERCIAL_INTENT", "LANGUAGE"), strict=False)}
    rows = [SimpleNamespace(**{**c.__dict__, "embedding": list(c.embedding)}) for c in entry.clusters]
    service = SimpleNamespace(_content=SimpleNamespace(active_models=lambda: active),
                              _matches=SimpleNamespace(current_clusters_for=lambda ids: {C1: rows}))
    production, _ = PairScoringService._content_for(service, [SimpleNamespace(creator_id=C1, content_summary=entry.summary)])[C1]
    assert production is not None and ours == production and [c.label for c in ours.clusters] == ["food_and_cooking"]


def test_vectors_are_swapped_from_the_index():
    loaded = _loaded()
    v = [1.0] + [0.0] * 383
    index = gate.VectorIndex({("campaign", str(loaded.campaign.campaign_id)): (v, "cv"), ("creator", "pid1"): (v, "kv")},
                             REVISION)
    out = gate.prepare(loaded, content=None, vectors=index, creator_key={C1: "pid1", C2: "pid2", C3: "pid3"},
                       config=CONFIG)
    assert out.run is loaded.run  # rules do not read vectors: the run is reused only with content off
    assert out.inputs[C1].scoring.creator_vector.version == "kv" and out.inputs[C2].scoring.creator_vector is None
    assert out.inputs[C3].scoring.campaign_vector.values == v


# ---- cache rows and re-scoring ---------------------------------------------------------------------

def _rows(loaded=None):
    loaded = loaded or _loaded()
    content = {c: gate.CreatorContentInput(_summary("hindi"), [_cluster()]) for c in (C1, C2)}
    prepared = gate.prepare(loaded, content=content, vectors=None, creator_key={}, config=CONFIG)
    keys = {c: fc.PairKey(f"pid{i}", i, "pairs-v4-ai-val" if i < 2 else "", "clean" if i else "in_sample", False)
            for i, c in enumerate((C1, C2, C3))}
    plan = fc.CampaignPlan("validation", loaded.campaign.campaign_id, (C1, C2, C3), keys)
    return fc.campaign_rows(plan, "new", prepared, gate.score(prepared, CONFIG), "cfg")


def test_rows_carry_the_14_features_scores_and_keys():
    rows = _rows()
    assert len(rows) == 3 and all(r["scored"] for r in rows)
    row = rows[0]
    assert row["creator_pid"] == "pid0" and row["view"] == "in_sample" and row["objective"] == "AWARENESS"
    assert all(f"{n}__value" in row and f"{n}__missing" in row for n in fc.FEATURES)
    assert row["followers"] == 20_000 and row["status"] in ("ELIGIBLE", "REVIEW")
    assert row["gate_pass"] == (row["sc"] >= CONFIG.gate.creator_side_gate)


def test_rescoring_with_the_config_weights_reproduces_the_engine():
    rows = _rows()
    again = sc.rescore(rows, sc.weights_from_config(CONFIG), gate_threshold=CONFIG.gate.creator_side_gate)
    assert sc.max_difference(rows, again) < 1e-12
    assert [r["gate_pass"] for r in again] == [r["gate_pass"] for r in rows]
    assert all(abs(a["coverage_brand"] - b["coverage_brand"]) < 1e-12 for a, b in zip(rows, again, strict=True))


def test_rescoring_with_other_weights_and_combinations():
    rows = _rows()
    weights = sc.weights_from_config(CONFIG)
    brand_only = sc.Weights({o: {"reach_fit": 1.0} for o in weights.brand}, weights.creator)
    out = sc.rescore(rows, brand_only, gate_threshold=0.5)
    assert out[0]["sb"] == pytest.approx(rows[0]["reach_fit__value"])
    assert sc.combine(0.5, 0.8, "product", 0.6) == pytest.approx(0.4)
    assert sc.combine(0.5, 0.8, "min", 0.6) == 0.5
    assert sc.combine(0.5, 0.8, "weighted", 0.25) == pytest.approx(0.725)
    assert sc.combine(0.5, 0.8, "harmonic", 0.6) == pytest.approx(2 * 0.4 / 1.3)
    with pytest.raises(ValueError):
        sc.combine(0.5, 0.8, "geometric", 0.6)


def test_cache_file_round_trip_and_counts(tmp_path):
    writers = fc.CacheWriters(tmp_path)
    writers.write("new", _rows())
    writers.close()
    back = fc.read_cache(tmp_path / "features_new.parquet")
    assert len(back) == 3 and back[0]["creator_pid"] == "pid0"
    counts = fc.cache_counts(tmp_path / "features_new.parquet")
    assert {(c["label_sources"], c["view"]): c["rows"] for c in counts} == {
        ("pairs-v4-ai-val", "in_sample"): 1, ("pairs-v4-ai-val", "clean"): 1, ("pool", "clean"): 1}


def test_campaign_plans_pool_only_on_pool_splits_and_round_robin_limit():
    a, b, k1, k2, k3 = (str(uuid.UUID(int=i)) for i in (1, 2, 21, 22, 23))
    labelled = {(a, k1): {"s"}, (b, k2): {"s"}}
    plans = fc.campaign_plans({"train": [a], "validation": [b]}, labelled, {"validation": [k3, k2]},
                              ("validation",), lambda s, c, k: fc.PairKey(k, 0, "", "none", False))
    by_split = {p.split: [p.keys[c].creator_pid for c in p.creators] for p in plans}
    assert by_split == {"train": [k1], "validation": [k2, k3]}
    many = [fc.CampaignPlan(s, uuid.UUID(int=i), ()) for i, s in enumerate(["test", "test", "train", "validation"])]
    assert [p.split for p in fc.limit_plans(many, 3)] == ["test", "train", "validation"]
    assert fc.tie_orders(["b", "a", "b"]) == {"a": 0, "b": 1}


# ---- metrics -----------------------------------------------------------------------------------

def _mrow(campaign, pid, sr, *, scored=True, gate_pass=True, view="clean", source="pairs-v4-ai-val", order=0,
          followers=20_000.0):
    return {"campaign_id": campaign, "creator_pid": pid, "sr": sr, "scored": scored, "gate_pass": gate_pass,
            "view": view, "label_sources": source, "tie_order": order, "followers": followers,
            "coverage_brand": 0.9, "coverage_creator": 0.8}


def test_rank_key_follows_the_harness_order():
    rows = [_mrow("c", "a", 0.9, gate_pass=False, order=0), _mrow("c", "b", None, scored=False, order=1),
            _mrow("c", "c", 0.5, order=2), _mrow("c", "d", 0.7, order=3), _mrow("c", "e", 0.7, order=4)]
    assert [r["creator_pid"] for r in sorted(rows, key=mx.rank_key)] == ["d", "e", "c", "a", "b"]
    assert [r["creator_pid"] for r in sorted(rows, key=lambda r: mx.rank_key(r, gate=False))][0] == "a"


def test_metrics_match_the_harness_functions_and_count_undefined_campaigns():
    rows = [_mrow("c1", "a", 0.9, order=0), _mrow("c1", "b", 0.2, order=1),
            _mrow("c2", "x", 0.5, order=2), _mrow("c2", "y", 0.4, view="in_sample", order=3)]
    ratings = {("c1", "a", "pairs-v4-ai-val"): mx.Rating(1, 3), ("c1", "b", "pairs-v4-ai-val"): mx.Rating(3, 3),
               ("c2", "x", "pairs-v4-ai-val"): mx.Rating(2, 1), ("c2", "y", "pairs-v4-ai-val"): mx.Rating(1, 0)}
    per = mx.per_campaign(rows, ratings, ["pairs-v4-ai-val"], "all", 5)
    assert per["c1"]["ndcg_mutual"] == pytest.approx(hm.ndcg_at_k([1, 3], 5))
    assert per["c1"]["mismatch"] == hm.mismatch_at_k([1, 3], [3, 3], 5)
    summary = mx.summarise(per, 5, 50)
    assert summary["ndcg_mutual_undefined"] == 0 and summary["ndcg_brand"]["n"] == 2
    zero = {("c2", "x", "pairs-v4-ai-val"): mx.Rating(0, 0), ("c2", "y", "pairs-v4-ai-val"): mx.Rating(1, 0)}
    per2 = mx.per_campaign(rows, {**ratings, **zero}, ["pairs-v4-ai-val"], "all", 5)
    assert mx.summarise(per2, 5, 50)["ndcg_mutual_undefined"] == 1
    clean = mx.per_campaign(rows, ratings, ["pairs-v4-ai-val"], "clean", 5)
    assert set(clean) == {"c1", "c2"} and len(mx.labelled_rows(rows, ["pairs-v4-ai-val"], ratings, "in_sample")) == 1


def test_sources_and_side_summary():
    rows = [_mrow("c1", "a", 0.9), _mrow("c1", "b", 0.3, source="pairs-v5-ai-val", gate_pass=False),
            _mrow("c1", "z", 0.4, source="")]
    ratings = {("c1", "a", "pairs-v4-ai-val"): mx.Rating(3, 3), ("c1", "b", "pairs-v5-ai-val"): mx.Rating(2, 2)}
    report = mx.evaluate(rows, ratings, {"v4": ["pairs-v4-ai-val"], "v5": ["pairs-v5-ai-val"],
                                         "combined": ["pairs-v4-ai-val", "pairs-v5-ai-val"]}, k=5, resamples=20)
    assert report["v4"]["all"]["pairs"] == 1 and report["combined"]["all"]["pairs"] == 2
    assert report["combined"]["all"]["gate_pass_rate"] == 0.5
    assert report["combined"]["in_sample"]["campaigns"] == 0


def test_paired_differences_use_shared_resamples():
    a = {"c1": {"ndcg_mutual": 0.5}, "c2": {"ndcg_mutual": 0.7}, "c3": {"ndcg_mutual": None}}
    b = {"c1": {"ndcg_mutual": 0.6}, "c2": {"ndcg_mutual": 0.9}, "c3": {"ndcg_mutual": 0.2}}
    out = mx.paired(a, b, "ndcg_mutual", 200)
    assert out["n"] == 2 and out["mean"] == pytest.approx(0.15)


# ---- labels --------------------------------------------------------------------------------------

def _label(split, source, use="usable", brand="2", creator="3"):
    return {"ml_split": split, "label_source": source, "use": use, "campaign_id": "c", "creator_id": "k",
            "brand_rating": brand, "creator_rating": creator}


def test_test_ratings_are_never_parsed_and_excluded_v5_rows_are_dropped():
    rows = [_label("test", "pairs-v1-human", brand="not-a-number", creator="nan?"),
            _label("validation", "pairs-v5-ai-val", use="excluded by eligibility"),
            _label("validation", "pairs-v4-ai-val")]
    out = lb.parse_rows(rows, "usable")
    assert [k.label_source for k in out.test_keys] == ["pairs-v1-human"]
    assert len(out.rated) == 1 and out.rated[0].mutual_rating == 2.0
    assert out.counts == {"test:pairs-v1-human:keys": 1, "validation:pairs-v4-ai-val:usable": 1,
                          "validation:pairs-v5-ai-val:excluded": 1}
    assert lb.check_counts(out, {"validation:pairs-v5-ai-val:usable": 389}) == [
        "validation:pairs-v5-ai-val:usable: 0 != 389"]


def test_a_changed_label_file_is_refused(tmp_path):
    path = tmp_path / "labels.csv"
    path.write_text("ml_split,label_source,use,campaign_id,creator_id,brand_rating,creator_rating\n")
    with pytest.raises(lb.LabelFileError):
        lb.load_frozen_labels(path, "0" * 64, "usable")


# ---- baselines -----------------------------------------------------------------------------------

def test_tie_aware_ndcg_without_ties_equals_the_harness_ndcg():
    gains = [3, 0, 2, 1]
    scores = [0.9, 0.8, 0.7, 0.1]
    assert mx.tie_aware_ndcg(scores, gains, 5) == pytest.approx(hm.ndcg_at_k(gains, 5))


def test_tie_aware_ndcg_averages_over_tied_orders():
    gains = [3, 0]
    expected = (hm.ndcg_at_k([3, 0], 5) + hm.ndcg_at_k([0, 3], 5)) / 2
    assert mx.tie_aware_ndcg([1, 1], gains, 5) == pytest.approx(expected)
    assert mx.tie_aware_ndcg([1, 1], [0, 0], 5) is None


def test_double_rated_pairs_use_the_first_two_raters_and_ignore_repeats():
    from app.ml.training.matching_experiment import baselines as bl

    def row(creator, rater, b, c):
        return {"label_source": "pairs-v1-human", "campaign_id": "c", "creator_id": creator, "rater": rater,
                "brand_rating": b, "creator_rating": c}

    rows = [row("k1", "H2", 3, 3), row("k1", "H1", 1, 2), row("k1", "H1", 0, 0), row("k2", "H1", 2, 2),
            row("k3", "H3", 1, 1), row("k3", "H1", 2, 0), row("k3", "H2", 3, 3)]
    pairs, counts = bl.double_rated(rows)
    assert counts == {"pairs": 2, "campaigns": 1, "pairs_with_more_than_two_raters": 1, "repeated_ratings_ignored": 1}
    creator, first, second = pairs["c"][0]
    assert creator == "k1" and (first.brand, second.brand) == (1, 3)  # H1 before H2; H1's repeat ignored
    report = bl.noise_ceiling(pairs, 5, 50)
    assert set(report) >= {"ndcg_brand", "ndcg_creator", "ndcg_mutual"}


def test_single_rater_scale_scores_a_ranking_against_each_rater():
    from app.ml.training.matching_experiment import baselines as bl

    pairs = {"c": [("k1", mx.Rating(3, 3), mx.Rating(0, 0)), ("k2", mx.Rating(0, 0), mx.Rating(3, 3))]}
    rows = [{"campaign_id": "c", "creator_pid": "p_k1", "scored": True, "gate_pass": True, "sr": 0.9, "tie_order": 0},
            {"campaign_id": "c", "creator_pid": "p_k2", "scored": True, "gate_pass": True, "sr": 0.1, "tie_order": 1}]
    out = bl.single_rater(rows, pairs, lambda c: "p_" + c, 5, 20)
    expected = (hm.ndcg_at_k([3, 0], 5) + hm.ndcg_at_k([0, 3], 5)) / 2
    assert out["ndcg_brand"]["mean"] == pytest.approx(round(expected, 4), abs=1e-4)
    rand = bl.single_rater(None, pairs, lambda c: "p_" + c, 5, 20)
    assert rand["ndcg_mutual"]["mean"] == pytest.approx(round(hm.random_ndcg_at_k([3, 0], 5), 4), abs=1e-4)


def test_test_ratings_follow_the_harness_aggregation():
    from app.ml.training.matching_experiment import baselines as bl

    def row(source, rater, b, c, creator="k1"):
        return {"id": f"{source}{rater}{creator}", "ml_split": "test", "label_source": source, "rater": rater,
                "campaign_id": "c", "creator_id": creator, "brand_rating": b, "creator_rating": c, "rationale": ""}

    rows = [row("pairs-v1-human", "H1", 1, 1), row("pairs-v1-human", "H2", 3, 3),
            row("pairs-v1-human", "H1", 0, 2, "k2"), row("pairs-v1-human", "H2", 2, 2, "k2"),
            row("pairs-v2-human-adj", "A", 3, 0, "k2")]
    ratings = bl.test_ratings(rows, lambda c: "p_" + c)
    assert ratings[("c", "p_k1", bl.TEST_SOURCE)] == mx.Rating(2.0, 2.0)  # averaged
    assert ratings[("c", "p_k2", bl.TEST_SOURCE)] == mx.Rating(3.0, 0.0)  # adjudication overrides
    cache = [{"split": "test", "campaign_id": "c", "creator_pid": "p_k1", "label_sources": "pairs-v1-human"},
             {"split": "test", "campaign_id": "c", "creator_pid": "p_x", "label_sources": ""}]
    assert [r["label_sources"] for r in bl.as_test_source(cache, ratings)] == [bl.TEST_SOURCE]


def test_variant_rows_rescore_with_the_configuration():
    from app.ml.training.matching_experiment import baselines as bl

    rows = _rows()
    v1 = load_matching_config("scoring-v1")
    again = bl.variant_rows(rows, CONFIG)
    assert sc.max_difference(rows, again) < 1e-12
    other = bl.variant_rows(rows, v1)
    expected = sc.side_score(rows[0], v1.scoring.brand_weights("AWARENESS"), fc.BRAND_FEATURES)
    assert other[0]["sb"] == pytest.approx(expected)


def test_m20_loader_reads_only_human_test_rows(tmp_path):
    path = tmp_path / "labels.csv"
    path.write_text("label_id,label_source,ml_split,campaign_id,creator_id,rater,rubric_version,brand_rating,"
                    "creator_rating,mutually_relevant,unsure,v5_eligibility_status,use\n"
                    "1,pairs-v1-human,test,c,k,H1,r,2,3,true,false,,usable\n"
                    "2,pairs-v2-rubric,test,c,k,R,r,1,1,false,false,,usable\n"
                    "3,pairs-v4-ai-val,validation,c,k,AI,r,1,1,false,false,,usable\n")
    from app.ml.training.matching_experiment.runs import sha256_file

    rows = lb.load_test_rows_m20(path, sha256_file(path))
    assert [(r["label_source"], r["brand_rating"]) for r in rows] == [("pairs-v1-human", 2.0)]
    with pytest.raises(lb.LabelFileError):
        lb.load_test_rows_m20(path, "0" * 64)


def test_summary_category_fit_uses_content_areas_and_the_prior_when_missing():
    loaded = _loaded()
    prior = CONFIG.scoring.missing_value_policy.default_prior
    pair_input = loaded.inputs[C1]
    assert fc.summary_category_fit(pair_input, {"content_areas": ["food_and_cooking"]}, prior) == (1.0, False)
    assert fc.summary_category_fit(pair_input, {"content_areas": []}, prior) == (prior, True)
    assert fc.summary_category_fit(pair_input, None, prior) == (prior, True)
    travel, missing = fc.summary_category_fit(pair_input, {"content_areas": ["travel"]}, prior)
    assert not missing and travel < 1.0
