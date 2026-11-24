"""Blind v4 pair cards (protocol ai-label-v1): ids, repeats, queue, checks, blind view, batch
refusals, self-agreement and freeze. No database (build's service is stubbed)."""

import json
from pathlib import Path

import pytest

from app.ml.brand_split import sha256_file
from app.ml.labels import pair_cards as pc
from app.services.pair_cards import BuiltCards, PairCardService
from scripts import pair_cards as cli

PS = pc.SETS["v4-val"]


def _card(i, campaign="c1", creator=None, deal="PAID", models=("PAID",)):
    return {
        "id": pc.card_id("v", i),
        "campaign_id": campaign,
        "creator_id": creator or f"k{i}",
        "eligibility_hint": "followers",
        "failing_rules": ["FOLLOWERS"],
        "kept_from_v1": False,
        "campaign": {"title": "Millet launch", "brand": "B", "compensation": deal,
                     "platforms": ["INSTAGRAM"], "age": [18, 30], "brief": "line 1\nline 2"},
        "creator": {"name": "Secret Name", "headline": "food creator", "categories": ["food"],
                    "preferred_models": list(models),
                    "instagram": {"handle": "secret_handle", "followers": 12000,
                                  "engagement_rate": 0.031, "posts_30d": 8, "real": True},
                    "rates": {"INSTAGRAM_REEL": 8000.0}},
    }


# ---- ids, repeats, queue -------------------------------------------------------------------
def test_order_is_seeded_and_mixes_a_campaigns_cards():
    pairs = [(f"c{c}", f"k{c}{i}") for c in range(10) for i in range(4)]
    a, b = pc.order_pairs(pairs, PS), pc.order_pairs(list(reversed(pairs)), PS)
    assert a == b and sorted(a) == sorted(pairs) and a != sorted(pairs)
    assert a != pc.order_pairs(pairs, pc.SETS["v4-train"])
    with pytest.raises(pc.PairCardError):
        pc.order_pairs(pairs + pairs[:1], PS)


def test_ten_percent_repeats_continue_the_numbering_and_come_later():
    ids = [pc.card_id("v", i) for i in range(1, 313)]
    reps = pc.pick_repeats(ids, PS)
    assert len(reps) == 32 and sorted(reps)[0] == "v0313" and sorted(reps)[-1] == "v0344"
    assert set(reps.values()) <= set(ids) and len(set(reps.values())) == 32
    assert reps == pc.pick_repeats(ids, PS)
    queue = pc.build_queue(ids, reps, PS)
    assert sorted(queue) == sorted(ids + list(reps)) and len(queue) == len(set(queue))
    for rep, orig in reps.items():
        gap = queue.index(rep) - queue.index(orig)
        assert gap > 0
        assert gap > pc.MIN_REPEAT_GAP or queue.index(rep) >= len(ids) - 1


# ---- checks --------------------------------------------------------------------------------
def test_checks_flag_every_leak_and_quota_problem():
    good = [_card(i, campaign="c1", creator=f"k{i}") for i in range(1, 5)]
    assert pc.checks_passed(pc.checks(good, PS, {"c1": "validation"}, [], set()))
    bad = good + [
        _card(5, campaign="c2", creator="held"),
        _card(6, campaign="c3", creator="k1", deal="BARTER_PLUS_FEE",
              models=("PAID", "BARTER_PLUS_FEE")),
        _card(7, campaign="c3", creator="k1"),
        _card(8, campaign="c3", creator="k1"),
    ]
    r = pc.checks(bad, PS, {"c1": "validation", "c2": "test", "c3": "validation"}, ["held"],
                  {("c1", "k2")})
    assert r["campaign_not_in_split"] == ["c2"]
    assert r["held_out_creator"] == ["held"]
    assert r["not_4_per_campaign"] == ["c2", "c3"]
    assert r["creator_used_over_3"] == ["k1"]
    assert r["already_labelled_pair"] == ["v0002"]
    assert r["deal_type_missing_or_legacy"] == ["v0006"]
    assert r["creator_legacy_deal"] == ["v0006"]


# ---- blind view ----------------------------------------------------------------------------
def test_compact_view_hides_hints_ids_name_and_handles():
    text = pc.compact("v0009", _card(1))
    assert text.startswith("=== v0009") and "food creator" in text and "₹8,000" in text
    for hidden in ("followers'", "FOLLOWERS", "eligibility", "Secret Name", "secret_handle",
                   "c1", "k1", "kept_from_v1"):
        assert hidden not in text
    assert "line 1 / line 2" in text and "12,000 followers" in text and "3.1%" in text


# ---- batches -------------------------------------------------------------------------------
def _item(cid="v0001", **kw):
    return {"card_id": cid, "brand_rating": 2, "creator_rating": 3, "unsure": False,
            "rationale": "food creator, reels under the cap, accepts PAID", **kw}


def test_a_valid_batch_is_accepted():
    assert pc.validate_batch([_item(), _item("v0002", unsure=True)], ["v0001", "v0002"], set()) == []


@pytest.mark.parametrize(
    "items, needle",
    [
        ([], "non-empty"),
        ({"card_id": "v0001"}, "non-empty"),
        ([_item("v0099")], "not in the current batch"),
        ([_item("v0002")], "already rated"),
        ([_item(), _item()], "twice"),
        ([_item(brand_rating=4)], "brand_rating must be"),
        ([_item(creator_rating=True)], "creator_rating must be"),
        ([_item(brand_rating="2")], "brand_rating must be"),
        ([_item(unsure="no")], "unsure"),
        ([_item(rationale="  ")], "rationale missing"),
        ([{k: v for k, v in _item().items() if k != "rationale"}], "rationale missing"),
        ([_item(rationale="x" * 241)], "longer than 240"),
        ([_item(rationale="fits, like @foodie said")], "@handle"),
        ([_item(rationale="see https://x.test/y")], "URL"),
        ([_item(rationale="rates on www.example.com")], "URL"),
        ([_item(rationale="mail a.b@example.com")], "email"),
        ([_item(score=1)], "unknown fields"),
    ],
)
def test_record_refusals(items, needle):
    errors = pc.validate_batch(items, ["v0001", "v0002"], {"v0002"})
    assert any(needle in e for e in errors), errors


# ---- agreement -----------------------------------------------------------------------------
def test_agreement_on_the_repeats():
    r = lambda b, c, u=False: {"brand_rating": b, "creator_rating": c, "unsure": u}  # noqa: E731
    ratings = {"v1": r(2, 2), "v2": r(0, 1, True), "v3": r(3, 3), "v4": r(2, 3), "v5": r(0, 0)}
    reps = {"v4": "v1", "v5": "v2", "v6": "v3"}  # v6 not rated yet
    a = pc.agreement(ratings, reps)
    assert a["repeats_rated"] == 2 and a["repeats_total"] == 3
    assert a["brand_rating"] == {"exact": 1.0, "within_1": 1.0}
    assert a["creator_rating"] == {"exact": 0.0, "within_1": 1.0}
    assert a["mutually_relevant"] == 1.0 and a["within_1_below_90"] is False
    assert a["labels"] == {"rated": 3, "brand_rating": {0: 1, 2: 1, 3: 1},
                           "creator_rating": {1: 1, 2: 1, 3: 1}, "mutually_relevant": 2,
                           "unsure": 1}
    far = pc.agreement({"v1": r(0, 0), "v2": r(3, 3)}, {"v2": "v1"})
    assert far["within_1_min"] == 0.0 and far["within_1_below_90"] is True


def test_rater_id_must_be_claude_code_and_fit_the_column():
    pc.check_rater_id("claude-code:claude-opus-5-5")
    for bad in ("claude-opus-5-5", "claude-code:", "claude-code:" + "x" * 40):
        with pytest.raises(pc.PairCardError):
            pc.check_rater_id(bad)


def test_sha256sums_lines_are_replaced_not_duplicated(tmp_path):
    sums = tmp_path / "SHA256SUMS"
    pc.update_sha256sums(sums, {"a.json": "1", "b.json": "2"})
    pc.update_sha256sums(sums, {"a.json": "3"})
    assert sums.read_text() == "3  a.json\n2  b.json\n"


# ---- the CLI loop on files (build's database part stubbed) ---------------------------------
def _splits(tmp_path, held=("held",)):
    path = tmp_path / "splits_v1.json"
    doc = {s: {"brand_ids": [], "campaign_ids": []} for s in ("train", "validation", "test")}
    path.write_text(json.dumps({**doc, "creators": {"test_only": list(held), "pool": []}}))
    return str(path), sha256_file(path)


@pytest.fixture
def built(tmp_path, monkeypatch):
    n = 40
    cards = [_card(i, campaign=f"c{(i - 1) // 4}") for i in range(1, n + 1)]
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({
        "report": {"split": "validation", "brand_ratings": {"2": 1}},
        "labels": [{"campaign_id": c["campaign_id"], "creator_id": c["creator_id"],
                    "group": "fit", "brand_rating": 3, "creator_rating": 3} for c in cards],
    }))

    def fake_build(self, rows, ps, held, as_of):
        return BuiltCards(cards=cards, checks=pc.checks(cards, ps, {c["campaign_id"]: "validation"
                                                                     for c in cards}, held, set()),
                          groups={"fit": n}, missing={"campaigns": [], "creators": []})

    monkeypatch.setattr(PairCardService, "__init__", lambda self, db: None)
    monkeypatch.setattr(PairCardService, "build", fake_build)
    printed = []
    deps = cli.Deps(session=_null_session, out=printed.append, now=lambda: "2026-11-24T10:00:00+00:00")
    splits, sha = _splits(tmp_path)
    d = str(tmp_path / "ai")
    report = cli.main(["build", "--set", "v4-val", "--dir", d, "--plan", str(plan),
                       "--splits-file", splits, "--expected-sha256", sha, "--as-of", "2026-11-24"],
                      deps)
    return {"dir": d, "deps": deps, "printed": printed, "report": report, "n": n,
            "tmp": tmp_path, "plan": plan, "splits": (splits, sha)}


class _null_session:  # noqa: N801  (a stand-in for connection_session)
    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return None

    def __exit__(self, *a):
        return False


def _run(b, *argv):
    b["printed"].clear()
    return cli.main([argv[0], "--set", "v4-val", "--dir", b["dir"], *argv[1:]], b["deps"])


def test_build_writes_v2_format_cards_queue_and_sums(built):
    r = built["report"]
    assert r["checks_passed"] is True and r["written"] == 40 and r["repeats"] == 4
    d = Path(built["dir"])
    doc = json.loads((d / "pair_set_v4_val.json").read_text())
    assert doc["pair_set"] == "v4-val" and doc["card_version"] == "v4" and doc["version"] == 4
    assert set(doc) >= {"generated", "seed", "held_out_campaign_ids", "groups", "rule", "pairs"}
    raw = (d / "pair_set_v4_val.json").read_text()
    assert "brand_rating" not in raw and "creator_rating" not in raw  # plan ratings never copied
    sums = (d / "SHA256SUMS").read_text()
    assert f"{r['card_file_sha256']}  pair_set_v4_val.json" in sums and "queue_v4_val.json" in sums
    assert "plan.json" in sums


def test_build_refuses_a_failed_check_and_a_plan_for_another_split(built, monkeypatch):
    plan = json.loads(built["plan"].read_text())
    plan["report"]["split"] = "train"
    other = built["tmp"] / "train_plan.json"
    other.write_text(json.dumps(plan))
    splits, sha = built["splits"]
    r = cli.main(["build", "--set", "v4-val", "--dir", str(built["tmp"] / "x"), "--plan", str(other),
                  "--splits-file", splits, "--expected-sha256", sha], built["deps"])
    assert "not 'validation'" in r["refused"] and r["written"] == 0
    (built["tmp"] / "held").mkdir()
    splits2, sha2 = _splits(built["tmp"] / "held", held=("k1",))
    r = cli.main(["build", "--set", "v4-val", "--dir", str(built["tmp"] / "y"),
                  "--plan", str(built["plan"]), "--splits-file", splits2,
                  "--expected-sha256", sha2], built["deps"])
    assert r["checks"]["held_out_creator"] == 1 and r["written"] == 0
    assert not (built["tmp"] / "y" / "pair_set_v4_val.json").exists()
    r = cli.main(["build", "--set", "v4-val", "--dir", built["dir"], "--plan", str(built["plan"]),
                  "--splits-file", splits, "--expected-sha256", "0" * 64], built["deps"])
    assert "sha256" in r["refused"]


def _rate(b, ids, **kw):
    path = b["tmp"] / "batch.json"
    path.write_text(json.dumps([_item(cid, **kw) for cid in ids]))
    return _run(b, "record", "--file", str(path))


def test_labelling_loop_status_batches_record_agreement_and_freeze(built):
    s = _run(built, "status")
    assert s["cards"] == 40 and s["queue"] == 44 and s["rated"] == 0 and s["frozen"] is False
    first = _run(built, "next-batch", "--size", "25")
    shown = built["printed"][0]
    assert len(first["batch"]) == 25 and "Secret Name" not in shown and "FOLLOWERS" not in shown
    again = _run(built, "next-batch", "--size", "25")
    assert again["batch"] == first["batch"]  # an unfinished batch is served again
    assert "not in the current batch" in json.dumps(_rate(built, ["v0044"]))
    assert _rate(built, first["batch"][:10])["recorded"] == 10
    assert "already rated" in json.dumps(_rate(built, first["batch"][:1]))
    assert _run(built, "next-batch")["batch"] == first["batch"][10:]
    assert "not rated yet" in _run(built, "freeze", "--rater-id", "claude-code:m")["refused"]
    _rate(built, first["batch"][10:])
    second = _run(built, "next-batch", "--size", "25")
    assert len(second["batch"]) == 19 and not set(second["batch"]) & set(first["batch"])
    _rate(built, second["batch"], brand_rating=3)
    assert _run(built, "next-batch")["batch"] == []
    a = _run(built, "agreement")
    assert a["repeats_rated"] == 4 and a["labels"]["rated"] == 40
    assert "rater id" in _run(built, "freeze", "--rater-id", "opus")["refused"]
    f = _run(built, "freeze", "--rater-id", "claude-code:claude-opus-5-5")
    assert f["written"] == 40
    d = Path(built["dir"])
    labels = json.loads((d / "ai_labels_v4_val.json").read_text())
    manifest = json.loads((d / "ai_labels_v4_val.manifest.json").read_text())
    assert manifest["sha256"] == sha256_file(d / "ai_labels_v4_val.json") == f["sha256"]
    assert manifest["label_set"] == "pairs-v4-ai-val" and manifest["model_id"] == "claude-opus-5-5"
    assert labels["protocol"] == "ai-label-v1" and len(labels["labels"]) == 40
    assert {x["card_id"] for x in labels["labels"]} == {pc.card_id("v", i) for i in range(1, 41)}
    assert "ai_labels_v4_val.json" in (d / "SHA256SUMS").read_text()
    assert "frozen" in _run(built, "freeze", "--rater-id", "claude-code:m")["refused"]
    assert "frozen" in _rate(built, ["v0001"])["refused"]


def test_a_changed_card_file_stops_every_command(built):
    path = Path(built["dir"]) / "pair_set_v4_val.json"
    path.write_text(path.read_text().replace("Millet", "Rice", 1))
    for cmd in ("status", "next-batch", "agreement"):
        assert "changed since build" in _run(built, cmd)["refused"]


def test_build_refuses_once_ratings_exist(built):
    _run(built, "next-batch", "--size", "2")
    batch = json.loads((Path(built["dir"]) / "batch_v4_val.json").read_text())["batch"]
    _rate(built, batch)
    splits, sha = built["splits"]
    r = cli.main(["build", "--set", "v4-val", "--dir", built["dir"], "--plan", str(built["plan"]),
                  "--splits-file", splits, "--expected-sha256", sha], built["deps"])
    assert "already has ratings" in r["refused"]
