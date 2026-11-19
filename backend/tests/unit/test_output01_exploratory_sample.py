"""Selection fixtures only; no live connection, held-out captions or labels."""

import json
from pathlib import Path

from experiments.output_01.portable.brandbridge_output01.preprocessing import prepare, sha
from scripts.prepare_output01_exploratory_sample import select_samples

ROOT = Path(__file__).resolve().parents[3]
ASSET = json.loads((ROOT / "experiments/output_01/configs/preprocessing_v1.json").read_text())


def candidates():
    return [
        {
            "post_id": platform + str(i),
            "creator_id": platform + "_creator_" + str(i),
            "platform": platform,
            "caption": platform + " synthetic fixture cooking " + str(i),
            "stored_hashtags": None,
        }
        for platform in ("INSTAGRAM", "YOUTUBE")
        for i in range(40)
    ]


def test_equal_platform_quotas_repeatable_and_creator_spread():
    rows, _ = select_samples(candidates(), set(), ASSET)
    assert len(rows) == 50 and len({r["creator_id"] for r in rows}) == 50
    assert sum(r["platform"] == "INSTAGRAM" for r in rows) == 25
    again, _ = select_samples(list(reversed(candidates())), set(), ASSET)
    assert [r["post_id"] for r in rows] == [r["post_id"] for r in again]


def test_known_model_inputs_and_invalid_hashtags_never_selected():
    data = candidates()
    forbidden = sha(prepare(data[0]["caption"], None, ASSET)["model_text"])
    data[1]["stored_hashtags"] = "malformed list"
    rows, _ = select_samples(data, {forbidden}, ASSET)
    assert len(rows) == 50 and not {data[0]["post_id"], data[1]["post_id"]} & {
        r["post_id"] for r in rows
    }
    assert forbidden not in {r["input_hash"] for r in rows}


def test_repeated_creators_only_after_distinct_creator_pass():
    data = candidates()
    for r in data:
        if r["platform"] == "INSTAGRAM":
            r["creator_id"] = "same_ig_creator"
    rows, _ = select_samples(data, set(), ASSET)
    assert len(rows) == 50 and len({r["input_hash"] for r in rows}) == 50
    assert len({r["creator_id"] for r in rows if r["platform"] == "YOUTUBE"}) == 25
