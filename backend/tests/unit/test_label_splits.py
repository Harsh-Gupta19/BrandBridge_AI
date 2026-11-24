from app.ml.labels.label_splits import LabelRow, plan_label_splits


def _r(i, src, cur, brand):
    return LabelRow(f"l{i}", src, cur, brand)


def test_existing_labels_go_to_test_and_new_ones_follow_their_brand():
    plan = plan_label_splits(
        [
            _r(1, "pairs-v1-human", None, "test"),
            _r(2, "pairs-v2-rubric", None, "test"),
            _r(3, "pairs-v4-ai-train", None, "train"),
            _r(4, "pairs-v4-ai-val", "validation", "validation"),
        ]
    )
    assert not plan.blocked
    assert plan.to_mark == {"train": ["l3"], "validation": [], "test": ["l1", "l2"]}
    assert plan.already_marked == 1
    assert plan.report()["by_label_source_and_split"]["pairs-v1-human"] == {"test": 1}


def test_an_existing_label_outside_test_blocks():
    plan = plan_label_splits([_r(1, "pairs-v2-human-adj", None, "train")])
    assert plan.blocked and plan.report()["existing_labels_outside_test"] == 1


def test_no_brand_split_or_a_different_mark_blocks():
    assert plan_label_splits([_r(1, "pairs-v4-ai-train", None, None)]).blocked
    plan = plan_label_splits([_r(1, "pairs-v4-ai-train", "validation", "train")])
    assert plan.blocked and plan.report()["labels_marked_differently"] == 1
