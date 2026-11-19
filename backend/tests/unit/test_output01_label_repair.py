"""Observation-policy and blind-pilot safeguards for annotation v1.1."""

import copy

import pytest
from experiments.output_01.label_repair.audit import (
    GROUPS,
    annotation_state,
    sample_pilot,
    tag_mask_proposal,
)
from experiments.output_01.label_repair.pages import encode, policy


def row(topics=True):
    return {
        "_tag_ids": ["home_yes", "home_no", "cross_yes", "cross_no"],
        "_cross_tag_ids": {"cross_yes", "cross_no"},
        "subject_tag_ids": ["home_yes", "cross_yes"],
        "subject_tags_element_mask": [True] * 4,
        "subject_tags_known": True,
        "has_topics": topics,
    }


def test_filled_labels_and_masks_protected():
    r = row()
    before = copy.deepcopy(r)
    assert tag_mask_proposal(r, {}) is None
    assert r == before
    assert tag_mask_proposal(row(False), {}) is None


@pytest.mark.parametrize(
    "finalized, expected", [(True, "reviewed_unknown"), (False, "unfilled"), (None, "unfilled")]
)
@pytest.mark.parametrize("value", [None, [], "", "  "])
def test_empty_annotation_states(value, finalized, expected):
    assert annotation_state(value, finalized) == expected


@pytest.mark.parametrize("direct", [False, True])
def test_empty_fields_override_historical_negative_masks(direct):
    r = row()
    r.update(subject_tag_ids=[], finalized=True)
    prov = {"subject_tags": {"source": "AI_DIRECT_SEMANTIC"}} if direct else {}
    proposal = tag_mask_proposal(r, prov)
    assert proposal["proposed_observed_indices"] == []
    assert proposal["proposed_known"] is False
    assert proposal["proposed_value"] is None
    assert proposal["annotation_state"] == "reviewed_unknown"


def test_already_unknown_needs_no_mask_proposal():
    r = row()
    r.update(subject_tag_ids=None, subject_tags_known=False, subject_tags_element_mask=[False] * 4)
    assert tag_mask_proposal(r, {}) is None


def test_pilot_is_deterministic_development_only_unique():
    pools = {
        g: [
            {
                "post_id": f"{g}-{i}",
                "creator_id": f"c{i}",
                "split": s,
                "platform": "Instagram",
                "provenance": "PUBLIC",
                "usable": True,
            }
            for i, s in enumerate(["test", "train", "validation"])
        ]
        for g in GROUPS
    }
    a = sample_pilot(pools, per_group=1)
    assert a == sample_pilot(pools, per_group=1)
    assert all(r["split"] != "test" for r in a)
    assert len({r["post_id"] for r in a}) == len(GROUPS)
    with pytest.raises(ValueError, match="insufficient"):
        sample_pilot({}, per_group=1)


def test_version_acceptance_and_test_policy():
    p = policy()
    assert p["taxonomy_version"] == "v1.0"
    assert p["annotation_version"] == "v1.1"
    assert p["pilot_acceptance"]["required_agreements_at_20"] == 18
    assert "no intent relabelling" in p["rules"]["review_to_inform"]
    assert "separate internal-Test label copy" in p["test_application"]
    assert "human" in p["pilot_acceptance"]["reviewer"]


def test_inline_json_does_not_execute_caption_markup():
    assert "</script>" not in encode({"caption": "</script><script>alert(1)</script>"})
