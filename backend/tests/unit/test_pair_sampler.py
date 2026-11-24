"""Pair sampling for rubric labels (the pairs-v2 recipe)."""

from app.ml.labels.pair_sampler import PoolCreator, Sampler, classify


def creator(cid, followers, rate, cats=("food",), langs=("en",), ig=True):
    snap = {
        "categories": list(cats),
        "languages": list(langs),
        "instagram": {"followers": followers} if ig else None,
        "youtube": None,
        "rates": {"INSTAGRAM_REEL": rate},
        "min_rate_inr": None,
    }
    return PoolCreator(cid, followers, snap)


CAMP = {
    "platforms": ["INSTAGRAM"],
    "content_types": ["REEL"],
    "creator_categories": ["food"],
    "languages": ["en"],
    "min_followers": 10_000,
    "tier": "micro",
    "max_rate_inr": 10_000,
}


def test_groups():
    assert classify(CAMP, creator("a", 20_000, 8_000))[0] == "fit"
    assert classify(CAMP, creator("b", 600_000, 8_000))[0] == "near_size"  # macro for a micro tier
    assert classify(CAMP, creator("c", 20_000, 25_000))[0] == "near_rate"  # 2.5x the cap
    assert classify(CAMP, creator("d", 20_000, 8_000, cats=("tech",)))[0] == "far"
    assert classify(CAMP, creator("e", 20_000, 8_000, ig=False))[0] == "far"


def pool():
    return (
        [creator(f"fit{i}", 20_000 + i, 8_000) for i in range(8)]
        + [creator(f"big{i}", 600_000 + i, 8_000) for i in range(2)]
        + [creator(f"pricey{i}", 20_000 + i, 25_000) for i in range(2)]
        + [creator(f"tech{i}", 20_000 + i, 8_000, cats=("tech",)) for i in range(4)]
    )


def test_quota_and_determinism():
    picks = Sampler().choose("camp-1", CAMP, pool())
    groups = [p.group for p in picks]
    assert len(picks) == 9
    assert groups.count("fit") == 5 and groups.count("near_size") == 1
    assert groups.count("near_rate") == 1 and groups.count("far") == 2
    again = Sampler().choose("camp-1", CAMP, list(reversed(pool())))
    assert [p.creator_id for p in picks] == [p.creator_id for p in again]


def test_short_groups_are_backfilled_and_creators_are_reused_at_most_max_use():
    small = [creator(f"fit{i}", 20_000 + i, 8_000) for i in range(3)]
    s = Sampler(max_use=2)
    first, second, third = (s.choose(f"c{i}", CAMP, small) for i in range(3))
    assert len(first) == 3 and len(second) == 3 and third == []
    assert all(v <= 2 for v in s.use.values())


def test_skip_excludes_creators():
    picks = Sampler().choose("camp-1", CAMP, pool(), skip={f"fit{i}" for i in range(8)})
    assert not any(p.creator_id.startswith("fit") for p in picks)


def test_data_studio_quota_takes_four_pairs_half_plausible():
    from app.ml.labels.pair_sampler import QUOTA_V4, PoolCreator, Sampler

    camp = {
        "platforms": ["INSTAGRAM"],
        "creator_categories": ["food"],
        "languages": ["en"],
        "min_followers": 10_000,
        "tier": "micro",
        "max_rate_inr": 10_000,
        "content_types": ["REEL"],
    }

    def cr(i, cat, rate):
        snap = {
            "categories": [cat],
            "languages": ["en"],
            "instagram": {"followers": 20_000},
            "youtube": None,
            "rates": {"INSTAGRAM_REEL": rate},
        }
        return PoolCreator(f"c{i:02d}", 20_000, snap)

    pool = [cr(i, "food", 8_000) for i in range(6)] + [cr(10 + i, "food", 20_000) for i in range(3)]
    pool += [cr(20 + i, "tech", 8_000) for i in range(4)]
    s = Sampler(per_campaign=4, quota=dict(QUOTA_V4))
    groups = [c.group for c in s.choose("camp1", camp, pool)]
    assert groups == ["fit", "fit", "near_rate", "far"]
