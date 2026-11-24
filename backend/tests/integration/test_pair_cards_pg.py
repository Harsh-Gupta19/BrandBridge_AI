"""v4 pair cards and the label loader on PostgreSQL: cards from the database in the v2/v3 format,
build checks, and pair_labels_file loading with ml_split, leakage refusals, re-runs and remove.

Set TEST_DATABASE_URL to run; each test migrates its own schema and rolls back.
"""

import json
from contextlib import contextmanager
from pathlib import Path

from app.ml.brand_split import sha256_file
from app.ml.labels import pair_cards as pc
from app.models.pair_label import PairLabel
from scripts import pair_cards as cards_cli
from scripts import pair_labels_file as load_cli
from tests.integration import test_content_intelligence_cli_pg as base
from tests.integration.test_rubric_labelling_pg import _campaign, _creator

engine = base.engine
db = base.db
count = base.count


@contextmanager
def _session(db):
    yield db


def _card_deps(db):
    return cards_cli.Deps(session=lambda *a, **k: _session(db), out=lambda text: None,
                          now=lambda: "2026-11-24T10:00:00+00:00")


def _load_deps(db):
    return load_cli.Deps(session=lambda *a, **k: _session(db),
                         input=lambda prompt: prompt.split("'")[1], isatty=lambda: True,
                         out=lambda text: None)


def _splits(tmp_path, held):
    doc = {s: {"brand_ids": [], "campaign_ids": []} for s in ("train", "validation", "test")}
    doc["creators"] = {"test_only": [{"id": str(h.id), "reason": "held out"} for h in held],
                       "pool": []}
    path = tmp_path / "splits_v1.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return str(path), sha256_file(path)


def _plan(tmp_path, split, pairs, name="plan.json"):
    path = tmp_path / name
    path.write_text(json.dumps({
        "report": {"split": split},
        "labels": [{"campaign_id": str(c.id), "creator_id": str(k.id), "group": g,
                    "brand_rating": 3, "creator_rating": 3} for c, k, g in pairs],
    }))
    return str(path)


def _world(db):
    camp = _campaign(db, "train")
    other = _campaign(db, "train")
    test_camp = _campaign(db, "test")
    creators = [_creator(db, 20_000 + i, 8_000) for i in range(4)]
    held = _creator(db, 25_000, 7_000)
    db.commit()
    return camp, other, test_camp, creators, held


def _build(db, tmp_path, camp, creators, held, d="ai", extra=()):
    pairs = [(camp, k, g) for k, g in zip(creators, ("fit", "fit", "near_rate", "far"), strict=True)]
    splits, sha = _splits(tmp_path, [held])
    plan = _plan(tmp_path, "train", pairs + list(extra))
    out = str(tmp_path / d)
    report = cards_cli.main(["build", "--set", "v4-train", "--dir", out, "--plan", plan,
                             "--splits-file", splits, "--expected-sha256", sha,
                             "--as-of", "2026-11-24"], _card_deps(db))
    return report, Path(out), (splits, sha)


def test_cards_are_built_from_the_database_in_the_v2_format(db, tmp_path):
    camp, _, _, creators, held = _world(db)
    report, out, _ = _build(db, tmp_path, camp, creators, held)
    assert report["checks_passed"] is True and report["written"] == 4 and report["repeats"] == 1
    doc = json.loads((out / "pair_set_v4_train.json").read_text())
    assert doc["pair_set"] == "v4-train" and doc["card_version"] == "v4"
    assert doc["groups"] == {"far": 1, "fit": 2, "near_rate": 1}
    card = doc["pairs"][0]
    assert sorted(card) == ["campaign", "campaign_id", "creator", "creator_id", "eligibility_hint",
                            "failing_rules", "id", "kept_from_v1"]
    assert card["id"] == "t0001" and card["eligibility_hint"] != "unknown"
    c, k = card["campaign"], card["creator"]
    assert c["compensation"] == "PAID" and c["platforms"] == ["INSTAGRAM"]
    assert c["content_types"] == ["REEL"] and c["min_followers"] == 10_000
    assert c["max_rate_inr"] == 10_000.0 and c["gender"] == "all" and c["tier"] == "micro"
    assert k["instagram"]["followers"] >= 20_000 and k["instagram"]["real"] is True
    assert k["rates"] == {"INSTAGRAM_REEL": 8000.0} and k["preferred_models"] == ["PAID"]
    assert k["youtube"] is None and k["country"] == "IN"
    raw = (out / "pair_set_v4_train.json").read_text()
    assert "brand_rating" not in raw  # the plan's rubric ratings never reach a card
    assert count(db, "pair_labels") == 0


def test_build_refuses_test_campaigns_held_out_creators_quota_and_labelled_pairs(db, tmp_path):
    camp, other, test_camp, creators, held = _world(db)
    db.add(PairLabel(campaign_id=camp.id, creator_id=creators[0].id, rater_id="n-x",
                     brand_rating=2, creator_rating=2, label_source="pairs-v1-human",
                     rubric_version="pair-rubric-v1"))
    db.commit()
    extra = [(test_camp, creators[1], "fit"), (other, held, "fit")]
    report, out, _ = _build(db, tmp_path, camp, creators, held, extra=extra)
    assert report["checks_passed"] is False and report["written"] == 0
    assert report["checks"]["campaign_not_in_split"] == 1
    assert report["checks"]["held_out_creator"] == 1
    assert report["checks"]["not_4_per_campaign"] == 2
    assert report["checks"]["already_labelled_pair"] == 1
    assert not (out / "pair_set_v4_train.json").exists()


def _freeze(db, tmp_path, camp, creators, held):
    _, out, splits = _build(db, tmp_path, camp, creators, held)
    deps = _card_deps(db)
    args = ["--set", "v4-train", "--dir", str(out)]
    while batch := cards_cli.main(["next-batch", *args, "--size", "3"], deps)["batch"]:
        path = tmp_path / "batch.json"
        path.write_text(json.dumps([
            {"card_id": cid, "brand_rating": 2, "creator_rating": 2, "unsure": cid == "t0002",
             "rationale": "food creator, reel under the cap"} for cid in batch
        ]))
        assert cards_cli.main(["record", *args, "--file", str(path)], deps)["recorded"] == len(batch)
    frozen = cards_cli.main(["freeze", *args, "--rater-id", "claude-code:claude-opus-5-5"], deps)
    assert frozen["written"] == 4
    return out / "ai_labels_v4_train.json", splits


def test_ai_labels_load_with_ml_split_once_and_can_be_removed(db, tmp_path):
    camp, _, _, creators, held = _world(db)
    path, (splits, sha) = _freeze(db, tmp_path, camp, creators, held)
    args = ["--file", str(path), "--label-set", "pairs-v4-ai-train", "--splits-file", splits,
            "--expected-sha256", sha]
    deps = _load_deps(db)

    dry = load_cli.main(["load", *args], deps)
    assert dry["dry_run"] is True and dry["loadable"] == 4 and dry["blocked"] is False
    assert count(db, "pair_labels") == 0

    done = load_cli.main(["load", *args, "--apply"], deps)
    assert done["applied"] is True and done["written"] == 4
    assert done["after"] == {"pairs-v4-ai-train": {"train": 4}}
    row = db.query(PairLabel).filter(PairLabel.rationale.like("[unsure]%")).one()
    assert row.rater_id == "claude-code:claude-opus-5-5" and row.rubric_version == "pair-rubric-v1"
    assert row.ml_split == "train" and row.mutually_relevant is True

    assert load_cli.main(["load", *args, "--apply"], deps)["written"] == 0  # re-run adds nothing
    assert load_cli.main(["verify", *args], deps)["already_in_db"] == 4

    val = load_cli.main(["load", "--file", str(path), "--label-set", "pairs-v4-ai-val",
                         "--splits-file", splits, "--expected-sha256", sha, "--apply"], deps)
    assert val["blocked"] is True and val["written"] == 0
    human = load_cli.main(["load", "--file", str(path), "--label-set", "pairs-v1-human",
                           "--apply"], deps)
    assert any("cannot be loaded under the human set" in p for p in human["file_problems"])
    no_splits = load_cli.main(["load", "--file", str(path), "--label-set", "pairs-v4-ai-train"],
                              deps)
    assert "--splits-file is required" in no_splits["refused"]

    gone = load_cli.main(["remove", "--label-set", "pairs-v4-ai-train", "--apply"], deps)
    assert gone["removed"] == 4 and count(db, "pair_labels") == 0


def test_a_held_out_creator_blocks_the_ai_file(db, tmp_path):
    camp, _, _, creators, held = _world(db)
    path, _ = _freeze(db, tmp_path, camp, creators, held)
    splits, sha = _splits(tmp_path, [creators[0]])  # now creators[0] is held out
    r = load_cli.main(["load", "--file", str(path), "--label-set", "pairs-v4-ai-train",
                       "--splits-file", splits, "--expected-sha256", sha, "--apply"],
                      _load_deps(db))
    assert r["blocked"] is True and r["refused_by_reason"] == {
        "held-out creator in a train / validation label": 1
    }
    assert count(db, "pair_labels") == 0


def test_human_export_loads_into_test_only(db, tmp_path):
    camp, _, test_camp, creators, _ = _world(db)
    rows = [
        {"id": "h1", "campaign_id": str(test_camp.id), "creator_id": str(creators[0].id),
         "rater_id": "n-rater", "brand_rating": 3, "creator_rating": 2, "mutually_relevant": True,
         "rationale": "r", "label_source": "pairs-v1-human", "rubric_version": "pair-rubric-v1"},
    ]
    path = tmp_path / "pair_labels_v2.json"
    path.write_text(json.dumps({"pair_labels": rows}))
    args = ["--file", str(path), "--label-set", "pairs-v1-human", "--file-sha256",
            sha256_file(path)]
    done = load_cli.main(["load", *args, "--apply"], _load_deps(db))
    assert done["written"] == 1 and done["after"] == {"pairs-v1-human": {"test": 1}}
    rows[0]["campaign_id"] = str(camp.id)  # a train campaign under a test set
    path.write_text(json.dumps({"pair_labels": rows}))
    bad = load_cli.main(["load", "--file", str(path), "--label-set", "pairs-v1-human",
                         "--file-sha256", sha256_file(path), "--apply"], _load_deps(db))
    assert bad["blocked"] is True and count(db, "pair_labels") == 1
    assert pc.RATER_PREFIX not in rows[0]["rater_id"]
