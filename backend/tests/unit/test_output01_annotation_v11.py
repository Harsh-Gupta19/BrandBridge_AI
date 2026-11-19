"""Complete-within-detailed-finalized supervision and weighted-loss contract."""

import copy

import pytest
import torch
from experiments.output_01.annotation_v11.loss import weighted_bce
from experiments.output_01.annotation_v11.policy import HEADS, construct
from experiments.output_01.annotation_v11.verify_database import AI_RUN, verified_flag


@pytest.fixture
def fixture():
    labels = {
        "category": ["a", "b"],
        "subcategory": ["a1", "b1"],
        "intent": ["inform", "teach"],
        "subject_tags": ["a_yes", "a_no", "b_tag", "cross_yes", "cross_no"],
        "editorial_format": ["review", "story"],
    }
    parents = {
        "subcategory": {"a1": "a", "b1": "b"},
        "subject_tags": {
            "a_yes": "a",
            "a_no": "a",
            "b_tag": "b",
            "cross_yes": None,
            "cross_no": None,
        },
    }
    row = {
        "post_id": "p",
        "split": "train",
        "category_v1": "a",
        "subcategory_v1": "a1",
        "intent": "inform",
        "subject_tag_ids": ["a_yes", "cross_yes"],
        "editorial_format": ["review"],
        "gate_unclear": False,
        "reason": "",
        "raw_caption": "हिंदी + English 🪷",
    }
    for h in HEADS:
        row[h + "_cleaner_proxy_eligible"] = True
        row[h + "_human_eval_eligible"] = False
    completion = {
        "detailed_finalized": True,
        "run_id": "r",
        "category_id": "a",
        "subcategory_id": "a1",
        "intent_id": "inform",
        "subject_tag_ids": ["a_yes", "cross_yes"],
        "editorial_format_ids": ["review"],
    }
    return row, completion, labels, parents


def test_exact_tag_targets_scope_and_weights(fixture):
    row, completion, labels, parents = fixture
    originals = copy.deepcopy((row, completion))
    out = construct(*fixture)
    assert out["subject_tags_target"] == [1, 0, 0, 1, 0]
    assert out["subject_tags_element_mask"] == [True, True, False, True, True]
    assert out["subject_tags_training_cell_weights"] == [1, 1, 0, 1, 0.3]
    assert out["editorial_format_target"] == [1, 0]
    assert (row, completion) == originals
    assert out["raw_caption"] == row["raw_caption"]
    assert out["subject_tags_human_eval_eligible"] is False


def test_empty_multi_is_negative_but_empty_single_unknown(fixture):
    row, c, labels, parents = fixture
    row.update(subject_tag_ids=[], editorial_format=[], subcategory_v1=None, intent=None)
    c.update(subject_tag_ids=[], editorial_format_ids=[], subcategory_id=None, intent_id=None)
    out = construct(*fixture)
    assert out["subject_tags_target"] == [0] * 5
    assert out["subject_tags_training_cell_weights"] == [1, 1, 0, 0.3, 0.3]
    assert out["editorial_format_element_mask"] == [True] * 2
    assert out["editorial_format_observation_state"] == "known_empty"
    assert out["editorial_format_known"] is True
    assert out["intent_known"] is False
    assert out["subcategory_known"] is False


@pytest.mark.parametrize("split", ["train", "validation", "test"])
def test_all_detailed_heads_masked_outside_population_even_if_filled(fixture, split):
    row, c, labels, parents = fixture
    c["detailed_finalized"] = False
    row["split"] = split
    out = construct(*fixture)
    assert out["category_known"]
    for h in HEADS[1:]:
        assert not out[h + "_known"]
        assert not any(out[h + "_element_mask"])
        assert not any(out[h + "_training_cell_weights"])
        assert not out[h + "_train_eligible"]
        assert not out[h + "_eval_eligible"]
    assert out["subject_tag_ids"] == row["subject_tag_ids"]


@pytest.mark.parametrize("exclusion", ["gate", "conflict"])
def test_source_exclusions_apply_to_every_head(fixture, exclusion):
    row, c, labels, parents = fixture
    if exclusion == "gate":
        row["gate_unclear"] = True
    else:
        row["reason"] = "duplicate_label_conflict:subcategory"
    out = construct(*fixture)
    assert all(not any(out[h + "_element_mask"]) for h in HEADS)
    assert all(not out[h + "_train_eligible"] and not out[h + "_eval_eligible"] for h in HEADS)


@pytest.mark.parametrize("head", ["subcategory", "subject_tags"])
def test_parent_conflicts_fail_instead_of_vanishing(fixture, head):
    row, c, labels, parents = fixture
    if head == "subcategory":
        row["subcategory_v1"] = c["subcategory_id"] = "b1"
    else:
        row["subject_tag_ids"] = c["subject_tag_ids"] = ["b_tag"]
    with pytest.raises(ValueError, match="parent conflict"):
        construct(*fixture)


def test_filled_source_drift_fails(fixture):
    row, c, labels, parents = fixture
    c["intent_id"] = "teach"
    with pytest.raises(ValueError, match="label mismatch"):
        construct(*fixture)


def test_completion_not_workbook_flag_or_status_only():
    r = {
        "database_mapping_finalized": "false",
        "completion_state": None,
        "run_id": "r",
        "status": "model_prediction",
        "workbook_finalized": True,
    }
    assert verified_flag(r) is False
    assert verified_flag({**r, "database_mapping_finalized": "true"}) is True
    assert verified_flag({**r, "completion_state": "ai_finalized", "run_id": AI_RUN}) is True
    with pytest.raises(ValueError, match="unrecognized"):
        verified_flag({**r, "completion_state": "ai_finalized"})
    with pytest.raises(ValueError, match="unexpected"):
        verified_flag({**r, "database_mapping_finalized": "maybe"})


def test_weighted_bce_uses_weight_sum_not_cell_count():
    logits = torch.tensor([[0.0, 2.0, 8.0]], requires_grad=True)
    target = torch.tensor([[1.0, 0.0, float("nan")]])
    mask = torch.tensor([[True, True, False]])
    w = torch.tensor([[1.0, 0.3, 0.0]])
    loss = weighted_bce(logits, target, mask, w)
    expected = (
        torch.nn.functional.softplus(-logits[0, 0])
        + 0.3 * torch.nn.functional.softplus(logits[0, 1])
    ) / 1.3
    assert torch.allclose(loss, expected)
    loss.backward()
    assert logits.grad[0, 2] == 0


def test_empty_supervision_zero_and_no_nan():
    x = torch.tensor([[2.0, 3.0]], requires_grad=True)
    loss = weighted_bce(
        x, torch.zeros_like(x), torch.zeros_like(x, dtype=torch.bool), torch.zeros_like(x)
    )
    assert loss.item() == 0
    loss.backward()
    assert torch.isfinite(x.grad).all()
    with pytest.raises(ValueError, match="nonfinite"):
        weighted_bce(
            torch.tensor([[float("inf")]]),
            torch.zeros(1, 1),
            torch.ones(1, 1, dtype=torch.bool),
            torch.ones(1, 1),
        )


def test_parquet_roundtrip_policy_reader_unicode_and_test_guard(fixture, tmp_path):
    import json

    import pyarrow as pa
    import pyarrow.parquet as pq
    from experiments.output_01.annotation_v11.policy import POLICY
    from experiments.output_01.annotation_v11.reader import read_supervision

    row, completion, labels, parents = fixture
    row.update(creator_id="c", identity_component_id="g", input_hash="h")
    out = construct(*fixture)
    table = pa.Table.from_pylist([out]).replace_schema_metadata(
        {b"annotation_policy": POLICY.encode()}
    )
    path = tmp_path / "train.parquet"
    pq.write_table(table, path)
    (tmp_path / "annotation_contract.json").write_text(
        json.dumps(
            {"annotation_policy": POLICY, "evaluation_weights": False, "label_order": labels}
        )
    )
    data = read_supervision(path)
    assert data["post_ids"] == ["p"]
    assert data["training_cell_weights"]["subject_tags"][0, -1] == pytest.approx(0.3)
    assert (
        pq.read_table(path, columns=["raw_caption"]).to_pylist()[0]["raw_caption"]
        == "हिंदी + English 🪷"
    )
    row["split"] = "test"
    test = pa.Table.from_pylist([construct(*fixture)]).replace_schema_metadata(
        {b"annotation_policy": POLICY.encode()}
    )
    pq.write_table(test, path)
    with pytest.raises(ValueError, match="explicit opt-in"):
        read_supervision(path)
    assert read_supervision(path, allow_internal_test=True)["eval_eligible"]["category"].all()
    pq.write_table(test.replace_schema_metadata({}), path)
    with pytest.raises(ValueError, match="no legacy fallback"):
        read_supervision(path)


def test_counts_workbook_is_valid_xml_numeric_and_formula_safe(tmp_path):
    import xml.etree.ElementTree as ET
    from zipfile import ZipFile

    from experiments.output_01.annotation_v11.validate import counts_workbook

    p = tmp_path / "counts.xlsx"
    counts_workbook(
        p,
        [
            (
                "Counts",
                [
                    ["name", "count", "weight"],
                    ["हिंदी & English", "67276", "0.3"],
                    ["=BAD()", 0, 1.0],
                ],
            )
        ],
    )
    with ZipFile(p) as z:
        for name in z.namelist():
            ET.fromstring(z.read(name))
        text = z.read("xl/worksheets/sheet1.xml").decode()
        assert "<v>67276</v>" in text
        assert "<v>0.3</v>" in text
        assert "हिंदी &amp; English" in text
        assert "<f>" not in text
        assert "=BAD()" in text
