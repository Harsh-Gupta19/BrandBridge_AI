"""pair_labels.ml_split (0018): which split a label belongs to.

A label's split is its campaign's brand split (brand_profiles.ml_split). Pure planning, no
database: ``plan_label_splits(rows)`` turns (label id, label_source, current ml_split, brand split)
rows into what to write and what blocks the write.

The labels that existed before 0018 (``EXISTING_LABEL_SETS``: the Data Studio human labels and the
507 rubric labels) are all on test campaigns of the freeze split, so they must all become 'test';
any other result blocks the write. The train / validation labels written later by
scripts/pair_labels_file.py carry their split from the start.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

SPLITS = ("train", "validation", "test")
EXISTING_LABEL_SETS = ("pairs-v1-human", "pairs-v2-human-adj", "pairs-v2-rubric")


@dataclass(frozen=True)
class LabelRow:
    label_id: str
    label_source: str
    ml_split: str | None
    brand_split: str | None


@dataclass
class LabelSplitPlan:
    to_mark: dict[str, list[str]] = field(default_factory=lambda: {s: [] for s in SPLITS})
    already_marked: int = 0
    by_source: dict[str, dict[str, int]] = field(default_factory=dict)
    no_brand_split: list[str] = field(default_factory=list)
    marked_differently: list[str] = field(default_factory=list)
    existing_outside_test: list[str] = field(default_factory=list)

    @property
    def blocked(self) -> bool:
        return bool(self.no_brand_split or self.marked_differently or self.existing_outside_test)

    def report(self) -> dict:
        return {
            "rule": "pair_labels.ml_split = the campaign's brand split; existing label sets -> test",
            "labels_to_mark": {s: len(v) for s, v in self.to_mark.items()},
            "already_marked": self.already_marked,
            "by_label_source_and_split": self.by_source,
            "labels_without_brand_split": len(self.no_brand_split),
            "labels_marked_differently": len(self.marked_differently),
            "existing_labels_outside_test": len(self.existing_outside_test),
            "blocked": self.blocked,
        }


def plan_label_splits(rows: list[LabelRow]) -> LabelSplitPlan:
    plan = LabelSplitPlan()
    by_source: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        target = r.brand_split
        by_source[r.label_source][target or "(no brand split)"] += 1
        if target is None:
            plan.no_brand_split.append(r.label_id)
            continue
        if r.label_source in EXISTING_LABEL_SETS and target != "test":
            plan.existing_outside_test.append(r.label_id)
            continue
        if r.ml_split is not None:
            if r.ml_split == target:
                plan.already_marked += 1
            else:
                plan.marked_differently.append(r.label_id)
            continue
        plan.to_mark[target].append(r.label_id)
    plan.by_source = {k: dict(sorted(v.items())) for k, v in sorted(by_source.items())}
    return plan
