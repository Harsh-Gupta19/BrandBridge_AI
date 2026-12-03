"""Versioned matching config: the three YAML files load, hash and validate; bad files fail loudly."""

import hashlib
import math
import shutil

import pytest
import yaml

from app.core.matching import config as mc
from app.schemas.campaign import CampaignObjective

# SHA-256 of the files. gate is the bundle's reference/config/ copy. scoring-v1 is the bundle copy
# plus the category_relatedness block (Phase 3) the rules_fit / values_fit values (Phase 6) and the intent block (Phase 6b).
# eligibility-v4 is the bundle copy with R2 changed to require_verified_account: false (Phase 4
# decision, 25 Nov 2026) and, in Phase 5, the R11 phrase table and the decisions on R1, R3, R6
# (blocked keywords) and R7.
# Any other change to a file must come with a new version name, and then with new hashes here.
SHA256 = {
    "eligibility": "a954d84ddcb303d295de589ba35ece9d694c212e615663244a65f18e32f02365",
    "scoring": "34e154de6fdd24ac7db75a88e92f362f8471293523e6dce906ae83ca7825f76d",
    "gate": "71c6fbb6d75699f39fd7c2cb8772672a2d90afb3d16742563a64f57582f6509b",
}


@pytest.fixture
def config_dir(tmp_path):
    for path in mc.CONFIG_DIR.glob("*.yaml"):
        shutil.copy(path, tmp_path / path.name)
    return tmp_path


def _edit(config_dir, file, change):
    path = config_dir / file
    data = yaml.safe_load(path.read_text())
    change(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def _load(config_dir):
    mc.load_matching_config.cache_clear()
    return mc.load_matching_config(None, config_dir)


def test_every_file_loads_with_its_version_and_hash():
    c = mc.load_matching_config()
    assert c.versions == {"eligibility": "eligibility-v4", "scoring": "scoring-v1",
                          "gate": "gate-v1"}
    assert {part: f.sha256 for part, f in c.files.items()} == SHA256
    for part, name in (("eligibility", "eligibility-v4.yaml"), ("scoring", "scoring-v1.yaml"),
                       ("gate", "gate.yaml")):
        raw = (mc.CONFIG_DIR / name).read_bytes()
        assert c.files[part].file == name
        assert c.files[part].sha256 == hashlib.sha256(raw).hexdigest()


def test_the_hash_is_stable_and_the_result_is_cached(config_dir):
    first = mc.load_matching_config()
    assert mc.load_matching_config() is first
    assert mc.load_matching_config("scoring-v1").combined_sha256 == first.combined_sha256
    copy = _load(config_dir)
    assert copy.combined_sha256 == first.combined_sha256
    assert len(first.combined_sha256) == 64
    (config_dir / "gate.yaml").write_text((config_dir / "gate.yaml").read_text() + "\n# note\n")
    changed = _load(config_dir)
    assert changed.files["gate"].sha256 != first.files["gate"].sha256
    assert changed.files["scoring"].sha256 == first.files["scoring"].sha256
    assert changed.combined_sha256 != first.combined_sha256


def test_objectives_are_the_campaign_enum_and_every_side_sums_to_one():
    s = mc.load_matching_config().scoring
    assert set(s.brand_side) == {o.value for o in CampaignObjective} == {
        "LAUNCH", "SALES", "AWARENESS", "CONTENT"}
    for objective in CampaignObjective:
        weights = s.brand_weights(objective)
        assert tuple(weights) == mc.BRAND_COMPONENTS
        assert math.fsum(weights.values()) == pytest.approx(1.0, abs=1e-9)
        assert min(weights.values()) >= 0
    assert math.fsum(s.creator_side.values()) == pytest.approx(1.0, abs=1e-9)
    c = s.content_fit
    assert (c.best_cluster, c.profile_sim, c.category_share, c.intent_fit) == (0.55, 0.20, 0.15, 0.10)
    assert math.fsum((c.best_cluster, c.profile_sim, c.category_share, c.intent_fit)) == (
        pytest.approx(1.0, abs=1e-9))
    assert s.brand_weights("CONTENT")["reach_fit"] == 0.0
    assert s.similarity_rescale.low == 0.70 and s.similarity_rescale.high == 0.92
    assert s.combine == "harmonic" and not hasattr(s, "creator_hard_boundary_cap")
    assert s.feature_version == "feat-v2"
    r = s.category_relatedness
    assert (r.same_category, r.same_subcategory, r.sibling_subcategories, r.otherwise) == (
        1.0, 1.0, 0.7, 0.0)


def test_eligibility_has_r1_to_r13_and_no_audience_rule():
    e = mc.load_matching_config().eligibility
    assert [r.code for r in e.rules.values()] == list(mc.RULE_CODES)
    assert len(e.rules) == 13 and not any("R14" in k or "AUDIENCE" in k for k in e.rules)
    assert e.evaluate_all_rules is True
    assert e.rule("BUDGET").mode == "hard"
    assert e.rule("BUDGET").settings["policy"] == "budget_stretch_v2"
    assert e.rule("FOLLOWERS").settings["policy"] == "follower_floor_v1"
    assert {r.code for r in e.rules.values() if r.mode == "soft"} == {
        "DEAL_MODEL", "CONTENT_RULES", "WORKLOAD"}
    with pytest.raises(KeyError):
        e.rule("AUDIENCE")


def test_gate():
    g = mc.load_matching_config().gate
    assert g.creator_side_gate == 0.5
    assert g.opportunities_below_gate == "demote" and g.discover_below_gate == "badge"


def _r14(d):
    d["rules"]["R14_AUDIENCE"] = {"code": "AUDIENCE", "mode": "soft"}


def _audience_code(d):
    d["rules"]["R13_WORKLOAD"]["code"] = "AUDIENCE"


def _unknown_code(d):
    d["rules"]["R13_WORKLOAD"]["code"] = "WEATHER"


def _wrong_key(d):
    d["rules"]["R9_BUDGET"] = d["rules"].pop("R5_BUDGET")


def _missing_rule(d):
    d["rules"].pop("R7_AVAILABILITY")


@pytest.mark.parametrize(("change", "message"), [
    (_r14, "R14 / AUDIENCE was removed"),
    (_audience_code, "R14 / AUDIENCE was removed"),
    (_unknown_code, "unknown rule code 'WEATHER'"),
    (_wrong_key, "expected key R5_BUDGET"),
    (_missing_rule, "rules missing: ['AVAILABILITY']"),
    (lambda d: d["rules"]["R1_GEOGRAPHY"].update(mode="maybe"), "mode"),
    (lambda d: d.update(version="eligibility-v5"), "declares version 'eligibility-v5'"),
])
def test_bad_eligibility_files_are_refused(config_dir, change, message):
    _edit(config_dir, "eligibility-v4.yaml", change)
    with pytest.raises(mc.MatchingConfigError, match=message.replace("[", r"\[").replace("]", r"\]")):
        _load(config_dir)


def _sum_off(d):
    d["brand_side"]["SALES"]["budget_fit"] = 0.21


def _tiny_off(d):
    d["brand_side"]["SALES"]["budget_fit"] = 0.2 + 1e-8


def _negative(d):
    d["brand_side"]["LAUNCH"].update(reach_fit=-0.05, content_fit=0.55)


def _audience_component(d):
    d["brand_side"]["AWARENESS"]["audience_fit"] = 0.0


def _unknown_objective(d):
    d["brand_side"]["TRAFFIC"] = d["brand_side"]["SALES"]


def _missing_objective(d):
    d["brand_side"].pop("CONTENT")


def _creator_negative(d):
    d["creator_side"].update(brand_pref=-0.05, pay_fit=0.40)


@pytest.mark.parametrize(("change", "message"), [
    (_sum_off, "brand_side.SALES: weights sum to"),
    (_tiny_off, "brand_side.SALES: weights sum to"),
    (_negative, "brand_side.LAUNCH: negative weight"),
    (_audience_component, "audience components were removed"),
    (_unknown_objective, "objectives must be exactly"),
    (_missing_objective, "objectives must be exactly"),
    (_creator_negative, "creator_side: negative weight"),
    (lambda d: d["creator_side"].update(pay_fit=0.31), "creator_side: weights sum to"),
    (lambda d: d["content_fit"].update(best_cluster=0.5), "content_fit: weights sum to"),
    (lambda d: d["similarity_rescale"].update(low=0.95), "must be below high"),
    (lambda d: d.update(combine="mean"), "combine"),
    (lambda d: d.pop("category_relatedness"), "category_relatedness"),
    (lambda d: d["category_relatedness"].update(sibling_subcategories=1.2), "sibling_subcategories"),
    (lambda d: d["category_relatedness"].update(otherwise=0.8),
     "otherwise <= sibling_subcategories <= same_category"),
    (lambda d: d.update(surprise=1), "surprise"),
])
def test_bad_scoring_files_are_refused(config_dir, change, message):
    _edit(config_dir, "scoring-v1.yaml", change)
    with pytest.raises(mc.MatchingConfigError, match=message):
        _load(config_dir)


def test_a_sum_inside_the_tolerance_is_accepted(config_dir):
    _edit(config_dir, "scoring-v1.yaml",
          lambda d: d["brand_side"]["SALES"].update(budget_fit=0.2 + 1e-12))
    assert _load(config_dir).scoring.brand_weights("SALES")["budget_fit"] == 0.2 + 1e-12


def test_missing_file_repeated_key_and_unknown_scoring_name(config_dir):
    with pytest.raises(mc.MatchingConfigError, match="cannot read matching config scoring-v9.yaml"):
        mc.load_matching_config("scoring-v9", config_dir)
    gate = config_dir / "gate.yaml"
    gate.write_text(gate.read_text() + "creator_side_gate: 0.9\n")
    with pytest.raises(mc.MatchingConfigError, match="repeated key"):
        _load(config_dir)
    gate.write_text("- not\n- a mapping\n")
    with pytest.raises(mc.MatchingConfigError, match="must be a mapping"):
        _load(config_dir)
    gate.unlink()
    with pytest.raises(mc.MatchingConfigError, match="cannot read matching config gate.yaml"):
        _load(config_dir)


def test_another_scoring_version_loads_by_name(config_dir):
    _edit(config_dir, "scoring-v1.yaml", lambda d: d.update(version="scoring-v2"))
    # replace(), not rename(): rename() refuses to overwrite an existing file on Windows.
    (config_dir / "scoring-v1.yaml").replace(config_dir / "scoring-v2.yaml")
    mc.load_matching_config.cache_clear()
    c = mc.load_matching_config("scoring-v2", config_dir)
    assert c.versions["scoring"] == "scoring-v2" and c.files["scoring"].file == "scoring-v2.yaml"
    assert c.combined_sha256 != mc.load_matching_config().combined_sha256


def test_r2_counts_any_account_and_oauth_is_a_badge_only():
    """Phase 4 decision: the data is synthetic, so OAuth never causes FAIL or REVIEW."""
    r2 = mc.load_matching_config().eligibility.rules["R2_PLATFORM"].settings
    assert r2["require_verified_account"] is False
    assert (r2["rate_and_account"], r2["rate_without_account"], r2["account_without_rate"],
            r2["neither"]) == ("pass", "review", "review", "fail")
    assert r2["review_detail"] == {"rate_without_account": "no account to check reach",
                                   "account_without_rate": "price unknown"}
    assert r2["verified_badge"]["evidence_only"] is True
    assert r2["verified_badge"]["sync_status"] == ["SUCCESS", "PARTIAL"]


def test_phase_5_decisions_are_values_in_the_eligibility_file():
    rules = mc.load_matching_config().eligibility.rules
    r1 = rules["R1_GEOGRAPHY"].settings
    assert (r1["outside_country"], r1["outside_target_area"], r1["unknown_location"]) == (
        "fail", "pass_with_info", "pass_with_info")
    assert r1["info_text"]["outside_target_area"] == "Creator based outside the target area"
    presence = r1["physical_presence"]
    assert (presence["outside_allowed_place"], presence["willing_to_travel"],
            presence["unknown_location"]) == ("fail", "review", "review")
    assert "store visit" in presence["constraint_phrases"]
    r3 = rules["R3_CONTENT_TYPE"].settings
    assert (r3["main_covered"], r3["main_missing_other_covered"], r3["none"]) == (
        "pass", "review", "fail")
    r7 = rules["R7_AVAILABILITY"].settings
    assert r7["review_min_overlap_share"] == 0.5 and r7["attendance_city_unknown"] == "review"
    assert r7["full_cover_fail_statuses"] == ["AWAY", "UNAVAILABLE"]
    r6 = rules["R6_CREATOR_BLOCK"].settings
    assert r6["keyword_match"] == "review" and len(r6["blocked_keywords"]) == 12


def test_the_intent_block_uses_taxonomy_intents_and_sums_to_one():
    intent = mc.load_matching_config().scoring.intent
    known = set(mc.taxonomy_intents())
    assert known == {"teach", "inform", "entertain", "share_experience", "inspire", "engage"}
    assert set(intent.objectives) == {o.value for o in CampaignObjective}
    for shares in intent.objectives.values():
        assert set(shares) <= known and math.fsum(shares.values()) == pytest.approx(1.0)
    assert intent.objectives["SALES"] == {"inform": 0.4, "teach": 0.3, "share_experience": 0.3}
    assert intent.objectives["AWARENESS"] == {
        "entertain": 0.35, "share_experience": 0.25, "inspire": 0.2, "engage": 0.2}
    assert (intent.min_posts, intent.word_boost, intent.unknown_objective) == (3, 0.3, "AWARENESS")
    assert set(intent.brief_words) <= known and "unclear" not in intent.brief_words


@pytest.mark.parametrize(("change", "message"), [
    ({"objectives": {"SALES": {"sell": 1.0}}}, "unknown intents"),
    ({"objectives": {"SALES": {"inform": 0.5}}}, "sum to 1"),
    ({"brief_words": {"unclear": ["hmm"]}}, "unknown intents"),
    ({"unknown_objective": "VIRALITY"}, "unknown_objective"),
])
def test_bad_intent_settings_are_refused(change, message):
    base = mc.load_matching_config().scoring.intent.model_dump()
    for key, value in change.items():
        base[key] = {**base[key], **value} if isinstance(value, dict) else value
    with pytest.raises(ValueError, match=message):
        mc.IntentSettings(**base)
