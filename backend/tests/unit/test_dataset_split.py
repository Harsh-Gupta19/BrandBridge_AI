"""app.ml.dataset_split: the creator-level 70 / 15 / 15 planner (pure functions)."""

from collections import Counter
from uuid import UUID, uuid5

import pytest

from app.ml import dataset_split as ds

NS = UUID("00000000-0000-0000-0000-000000000016")
PLATFORMS = [("INSTAGRAM", (30, 0)), ("YOUTUBE", (0, 60)), ("YOUTUBE", (5, 40))]
CATEGORIES = ["food", "tech", "beauty", "fitness", "travel", "music"]
BANDS = ["<10k", "10k-100k", "100k-1M", "1M+"]


def creators(n, *, start=0):
    out = []
    for i in range(start, start + n):
        _, (ig, yt) = PLATFORMS[i % len(PLATFORMS)]
        out.append(ds.CreatorFeatures(
            creator_id=str(uuid5(NS, str(i))), instagram_posts=ig, youtube_posts=yt,
            first_category=CATEGORIES[(i // 3) % len(CATEGORIES)],
            attributes={"followers_bucket": BANDS[(i // 7) % len(BANDS)],
                        "language_group": "en" if i % 2 else "hi"}))
    return out


@pytest.mark.parametrize("n,expected", [(100, (70, 15, 15)), (1579, (1105, 237, 237)),
                                        (41, (29, 6, 6))])
def test_exact_70_15_15_totals(n, expected):
    assignment = ds.plan(creators(n))
    counts = Counter(assignment.values())
    assert (counts["train"], counts["validation"], counts["test"]) == expected
    assert len(assignment) == n


def test_deterministic_and_salt_dependent():
    group = creators(400)
    first = ds.plan(group)
    assert ds.plan(list(reversed(group))) == first  # input order does not matter
    other = ds.plan(group, salt="another-salt")
    assert Counter(other.values()) == Counter(first.values()) and other != first


def test_forced_creators_always_go_to_test_and_count_towards_it():
    group = creators(200)
    forced = [c.creator_id for c in group[:20]]
    assignment = ds.plan(group, forced_test=forced + [str(uuid5(NS, "not-in-the-group"))])
    assert all(assignment[cid] == "test" for cid in forced)
    assert Counter(assignment.values())["test"] == 30
    with pytest.raises(ds.SplitError, match="exceed the test size"):
        ds.plan(group, forced_test=[c.creator_id for c in group[:31]])


def test_each_stratum_gets_its_share():
    group = creators(600)
    assignment = ds.plan(group)
    stratum = ds.strata(group)
    for key, size in Counter(stratum.values()).items():
        tests = sum(1 for c in group if stratum[c.creator_id] == key
                    and assignment[c.creator_id] == "test")
        assert abs(tests - 0.15 * size) <= 1.0, (key, size, tests)


def test_small_strata_fall_back_to_coarser_keys():
    group = creators(60)
    keys = ds.strata(group, min_stratum=7)
    assert all(Counter(keys.values())[k] >= 7 or k == "ANY" for k in keys.values())
    assert any(k.count("|") < 2 for k in keys.values())  # some fell back from the full key


def test_eligibility_and_duplicates():
    few = ds.CreatorFeatures("a", instagram_posts=6, youtube_posts=3)
    enough = ds.CreatorFeatures("b", instagram_posts=6, youtube_posts=4)
    assert [c.creator_id for c in ds.eligible([few, enough])] == ["b"]
    with pytest.raises(ds.SplitError, match="duplicate"):
        ds.plan([enough, enough])


def test_balance_report_gaps():
    group = creators(300)
    report = ds.balance(group, ds.plan(group), ["main_platform", "followers_bucket"])
    assert set(report) == {"main_platform", "followers_bucket"}
    assert report["main_platform"]["max_gap_pp"] < 5
    shares = report["followers_bucket"]["values"]
    assert set(shares["<10k"]) == {"overall", "train", "validation", "test"}
