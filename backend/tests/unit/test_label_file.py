"""Label files -> pair_labels rows: file kinds, integrity, every leakage refusal, ml_split, ids."""

import json
import uuid

import pytest

from app.ml.brand_split import sha256_file
from app.ml.labels import label_file as lf
from app.ml.labels import pair_cards as pc

CAMP_T, CAMP_V, CAMP_X = (str(uuid.uuid4()) for _ in range(3))
K1, K2, HELD = (str(uuid.uuid4()) for _ in range(3))
SPLITS = {CAMP_T: "train", CAMP_V: "validation", CAMP_X: "test"}
CREATORS = {K1, K2, HELD}


def _ai_files(tmp_path, labels, *, label_set="pairs-v4-ai-train", split="train",
              rater="claude-code:claude-opus-5-5", cards=None):
    cards = cards if cards is not None else [
        {"id": x["card_id"], "campaign_id": x["campaign_id"], "creator_id": x["creator_id"]}
        for x in labels
    ]
    card_path = tmp_path / "pair_set_v4_train.json"
    card_path.write_bytes(pc.dump({"pair_set": "v4-train", "pairs": cards}))
    doc = {"protocol": "ai-label-v1", "label_set": label_set, "split": split, "rater_id": rater,
           "rubric_version": "pair-rubric-v1", "card_file": card_path.name,
           "card_file_sha256": sha256_file(card_path), "labels": labels}
    path = tmp_path / "ai_labels_v4_train.json"
    path.write_bytes(pc.dump(doc))
    (tmp_path / "ai_labels_v4_train.manifest.json").write_bytes(pc.dump(
        {"sha256": sha256_file(path), "label_set": label_set, "split": split}
    ))
    return path


def _label(cid="t0001", camp=CAMP_T, creator=K1, b=2, c=3, unsure=False):
    return {"card_id": cid, "campaign_id": camp, "creator_id": creator, "brand_rating": b,
            "creator_rating": c, "unsure": unsure, "rationale": "fits"}


def _plan(path, name, held=(HELD,), **kw):
    ls = lf.label_set(name)
    f = lf.read(path, ls, **kw)
    return f, lf.plan(f, ls, campaign_split=SPLITS, creators=CREATORS, held_out=held)


def test_ai_file_loads_with_ml_split_stable_ids_and_unsure_marker(tmp_path):
    path = _ai_files(tmp_path, [_label(), _label("t0002", creator=K2, unsure=True)])
    f, p = _plan(path, "pairs-v4-ai-train")
    assert f.kind == "ai" and not p.blocked
    assert [r["ml_split"] for r in p.rows] == ["train", "train"]
    assert p.rows[0]["id"] == uuid.uuid5(lf.NAMESPACE, "pair-label:pairs-v4-ai-train:t0001")
    assert p.rows[0]["rubric_version"] == "pair-rubric-v1"
    assert p.rows[0]["rater_id"] == "claude-code:claude-opus-5-5"
    assert p.rows[1]["rationale"] == "[unsure] fits" and p.rows[0]["rationale"] == "fits"
    assert p.report()["by_ml_split"] == {"train": 2}


def test_leakage_and_bad_scores_are_refused_and_block_the_file(tmp_path):
    labels = [
        _label("t0001", camp=CAMP_V),                    # a validation campaign in the train set
        _label("t0002", camp=CAMP_X),                    # a test campaign
        _label("t0003", creator=HELD),                   # held-out creator
        _label("t0004", camp=str(uuid.uuid4())),         # unknown campaign
        _label("t0005", creator=str(uuid.uuid4())),      # unknown creator
        _label("t0006", b=4),
        _label("t0007", c=True),
        _label("t0008"),
    ]
    path = _ai_files(tmp_path, labels)
    _, p = _plan(path, "pairs-v4-ai-train")
    assert p.blocked and len(p.rows) == 1 and set(p.refused) == {f"t000{i}" for i in range(1, 8)}
    why = p.report()["refused_by_reason"]
    assert why["campaign split 'validation' is not 'train'"] == 1
    assert why["campaign split 'test' is not 'train'"] == 1
    assert why["held-out creator in a train / validation label"] == 1
    assert why["campaign not in the database"] == 1 and why["creator not in the database"] == 1
    assert why["brand_rating not an integer 0-3"] == 1
    assert why["creator_rating not an integer 0-3"] == 1


def test_a_pair_that_is_not_its_card_is_refused(tmp_path):
    cards = [{"id": "t0001", "campaign_id": CAMP_T, "creator_id": K2}]
    path = _ai_files(tmp_path, [_label()], cards=cards)
    _, p = _plan(path, "pairs-v4-ai-train")
    assert p.refused == {"t0001": ["unknown pair (not this card in the card file)"]}


def test_integrity_sha_mismatch_and_set_kind_mismatches(tmp_path):
    path = _ai_files(tmp_path, [_label()])
    path.write_bytes(path.read_bytes().replace(b'"fits"', b'"fits!"'))
    _, p = _plan(path, "pairs-v4-ai-train")
    assert "the file's SHA-256 differs from its manifest" in p.problems and p.blocked

    path = _ai_files(tmp_path, [_label()])
    _, p = _plan(path, "pairs-v4-ai-val")
    assert any("not 'pairs-v4-ai-val'" in x for x in p.problems)
    _, p = _plan(path, "pairs-v1-human")
    assert any("AI label file cannot be loaded under the human set" in x for x in p.problems)

    (tmp_path / "pair_set_v4_train.json").write_text("{}")
    _, p = _plan(path, "pairs-v4-ai-train")
    assert "the card file's SHA-256 differs from the label file" in p.problems

    path = _ai_files(tmp_path, [_label()], rater="opus")
    _, p = _plan(path, "pairs-v4-ai-train")
    assert p.refused["t0001"] == ["AI label without a claude-code rater id"]


def _human(tmp_path, rows):
    path = tmp_path / "pair_labels_v2.json"
    path.write_text(json.dumps({"count": len(rows), "pair_labels": rows}))
    return path, sha256_file(path)


def _h(rid, source="pairs-v1-human", camp=CAMP_X, b=2, c=2, mr=True, rater="n-rater"):
    return {"id": rid, "campaign_id": camp, "creator_id": K1, "rater_id": rater,
            "brand_rating": b, "creator_rating": c, "mutually_relevant": mr, "rationale": "r",
            "label_source": source, "rubric_version": "pair-rubric-v1"}


def test_human_export_loads_one_set_into_test_and_held_out_is_allowed_there(tmp_path):
    rows = [_h("a"), _h("b", source="pairs-v2-rubric"), _h("c")]
    rows[2]["creator_id"] = HELD
    path, sha = _human(tmp_path, rows)
    f, p = _plan(path, "pairs-v1-human", expected_sha256=sha)
    assert f.kind == "human" and f.other_sets == {"pairs-v2-rubric": 1}
    assert not p.blocked and [r["ml_split"] for r in p.rows] == ["test", "test"]
    assert p.rows[0]["rater_id"] == "n-rater" and p.rows[0]["rationale"] == "r"


def test_human_export_refusals(tmp_path):
    rows = [_h("a", camp=CAMP_T), _h("b", b=1, mr=True), _h("c", rater="claude-code:x"), _h("a")]
    path, sha = _human(tmp_path, rows)
    _, p = _plan(path, "pairs-v1-human", expected_sha256=sha)
    assert p.refused["a"] == ["campaign split 'train' is not 'test'"]
    assert p.refused["a#3"] == ["duplicate record id"]
    assert p.refused["b"] == ["mutually_relevant differs from the generated column"]
    assert p.refused["c"] == ["AI rater in a human label set"]
    _, p = _plan(path, "pairs-v1-human")  # the known export hash, not this file's
    assert "the file's SHA-256 differs from the known human export" in p.problems
    _, p = _plan(path, "pairs-v4-ai-train", expected_sha256=sha)
    assert any("human label file cannot be loaded under the AI set" in x for x in p.problems)
    _, p = _plan(path, "pairs-v2-human-adj", expected_sha256=sha)
    assert "no records for pairs-v2-human-adj in the file" in p.problems


def test_unknown_files_and_sets_are_refused(tmp_path):
    path = tmp_path / "x.json"
    path.write_text("[]")
    _, p = _plan(path, "pairs-v4-ai-train")
    assert any("neither" in x for x in p.problems)
    with pytest.raises(lf.LabelFileError):
        lf.label_set("pairs-v3-rubric-train")


def test_cli_exit_code_is_zero_unless_blocked_or_refused():
    from scripts.pair_labels_file import exit_code

    clean = {"refused": 0, "blocked": False, "written": 0}
    assert exit_code(clean) == 0  # verify
    assert exit_code({**clean, "applied": False, "dry_run": True}) == 0
    assert exit_code({**clean, "applied": True, "written": 4}) == 0
    assert exit_code({"label_set": "pairs-v4-ai-train", "rows": 4, "removed": 0}) == 0
    assert exit_code({**clean, "refused": 2, "blocked": True}) == 1  # verify of a blocked file
    assert exit_code({**clean, "refused": "confirmation did not match; nothing written"}) == 1
    assert exit_code({"refused": "--splits-file is required for the AI sets", "written": 0}) == 1
