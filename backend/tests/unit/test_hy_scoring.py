"""HY (scoring-v3): the config file, the flag, and the engine's hybrid brand side."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from app.core.matching.config import CONFIG_DIR, load_matching_config
from app.services import content_alignment as ca
from app.services.matching_config import with_hybrid
from app.services.pair_engine import ClusterSignal, ContentSignals
from tests.unit import test_pair_engine as te

V2 = load_matching_config("scoring-v2")
V3 = load_matching_config("scoring-v3")


def test_scoring_v3_is_scoring_v2_plus_the_hybrid_block():
    v2 = (Path(CONFIG_DIR) / "scoring-v2.yaml").read_text().splitlines()
    v3 = (Path(CONFIG_DIR) / "scoring-v3.yaml").read_text().splitlines()
    body_v2 = v2[v2.index("version: scoring-v2") + 1:]
    start = v3.index("version: scoring-v3") + 1
    end = v3.index("hybrid:")
    assert v3[start:end] == body_v2
    assert V3.scoring.model_dump(exclude={"version", "hybrid"}) == V2.scoring.model_dump(
        exclude={"version", "hybrid"})
    h = V3.scoring.hybrid
    assert (h.b0_share, h.ca_share, h.objectives, h.b0_content) == (0.65, 0.35, ("AWARENESS",),
                                                                    "profile_only")
    assert V2.scoring.hybrid is None


def test_flag_switches_scoring_v2_only():
    assert with_hybrid(V2, False) is V2
    assert with_hybrid(V2, True).scoring.version == "scoring-v3"
    v1 = load_matching_config()
    assert with_hybrid(v1, True) is v1  # HY was validated on scoring-v2's weights only


CONTENT = ContentSignals(
    category_shares={"food_and_cooking": 0.8}, sponsored_share=0.1,
    clusters=[ClusterSignal(label="cooking", share=0.6, vector=te.vec(1.0, 0.0),
                            category_id="food_and_cooking", engagement={"lift": 2.0})],
    model_ids=["m"], intent_shares={"inform": 1.0}, intent_posts=10)


def _score(objective, config, content=None, alignment=None, reason=None):
    s = te.scoring(content=content, content_alignment=alignment, alignment_reason=reason)
    return te.score(c=te.campaign(objective=objective), s=s, config=config)


def test_hy_brand_side_for_awareness():
    align = ca.Alignment(0.42, {"sub": 0.4}, best_post_raw=0.8)
    hy = _score("AWARENESS", V3, alignment=align)
    b0 = _score("AWARENESS", V2)  # content off: the same B0 features
    weights = V2.scoring.brand_weights("AWARENESS")
    total = math.fsum(weights.values())
    assert [f.name for f in hy.components.brand] == [*weights, "content_alignment"]
    for f, g in zip(hy.components.brand[:-1], b0.components.brand, strict=True):
        assert f.value == g.value and f.weight == pytest.approx(0.65 * g.weight / total)
    last = hy.components.brand[-1]
    assert (last.value, last.weight, last.confidence) == (0.42, 0.35, 1.0)
    assert hy.brand_side_score == pytest.approx(0.65 * b0.brand_side_score / total + 0.35 * 0.42)
    assert hy.creator_side_score == b0.creator_side_score  # creator side unchanged
    assert hy.components.content["hy"]["applied"] is True


def test_b0_part_reads_content_models_off_even_when_they_are_active():
    align = ca.Alignment(0.3, {})
    on = _score("AWARENESS", V3, content=CONTENT, alignment=align)
    off = _score("AWARENESS", V3, content=None, alignment=align)
    assert [(f.name, f.value) for f in on.components.brand] == \
        [(f.name, f.value) for f in off.components.brand]
    assert on.brand_side_score == off.brand_side_score
    plain = _score("AWARENESS", V2, content=CONTENT)  # scoring-v2 itself does use the content
    assert te.feature(plain, "brand", "content_fit").value != te.feature(off, "brand", "content_fit").value


def test_other_objectives_and_missing_alignment_score_as_scoring_v2():
    for objective in ("SALES", "LAUNCH", "CONTENT"):
        a = _score(objective, V3, alignment=ca.Alignment(0.9, {}))
        b = _score(objective, V2)
        assert a.brand_side_score == b.brand_side_score
        assert "content_alignment" not in [f.name for f in a.components.brand]
    missing = _score("AWARENESS", V3, reason="no content requirements yet")
    assert missing.brand_side_score == _score("AWARENESS", V2).brand_side_score
    assert missing.components.content["hy"] == {"applied": False,
                                                "reason": "no content requirements yet"}


def test_no_posts_alignment_has_zero_confidence():
    r = _score("AWARENESS", V3, alignment=ca.Alignment(0.05, {}, no_posts=True, note="no usable posts"))
    last = r.components.brand[-1]
    assert last.value == 0.05 and last.confidence == 0.0 and last.note == "no usable posts"
