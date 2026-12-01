"""The frozen pair labels (matching-pairs v1, M18) for the harness, hash-checked.

Train / validation: usable rows with their ratings (v5 rows flagged EXCLUDED by eligibility are
dropped and counted; M18). Test: keys only. A test row's rating columns are never parsed; the
ratings are read once, in Phase 8, by the locked script.
"""

from __future__ import annotations

import csv
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from app.ml.training.matching_experiment.runs import sha256_file

TRAIN_VALIDATION = ("train", "validation")
TEST = "test"


class LabelFileError(ValueError):
    """The label file is not the frozen one."""


@dataclass(frozen=True)
class RatedPair:
    """One usable train / validation label."""

    split: str
    label_source: str
    campaign_id: str
    creator_id: str
    brand_rating: float
    creator_rating: float

    @property
    def mutual_rating(self) -> float:
        """The lower of the two side ratings."""
        return min(self.brand_rating, self.creator_rating)


@dataclass(frozen=True)
class TestKey:
    """A labelled test pair, by keys only."""

    label_source: str
    campaign_id: str
    creator_id: str


@dataclass(frozen=True)
class FrozenLabels:
    """Rated train / validation pairs, test keys and the counts behind them."""

    rated: tuple[RatedPair, ...]
    test_keys: tuple[TestKey, ...]
    counts: dict[str, int]


def parse_rows(rows: Iterable[dict[str, str]], usable_flag: str) -> FrozenLabels:
    """Rated pairs and test keys from the export's rows (test ratings are never touched)."""
    rated, keys, counts = [], [], Counter()
    for row in rows:
        split, source = row["ml_split"], row["label_source"]
        if split == TEST:
            keys.append(TestKey(source, row["campaign_id"], row["creator_id"]))
            counts[f"test:{source}:keys"] += 1
            continue
        if split not in TRAIN_VALIDATION:
            raise LabelFileError(f"unknown split {split!r}")
        if row["use"] != usable_flag:
            counts[f"{split}:{source}:excluded"] += 1
            continue
        rated.append(RatedPair(split, source, row["campaign_id"], row["creator_id"],
                               float(row["brand_rating"]), float(row["creator_rating"])))
        counts[f"{split}:{source}:usable"] += 1
    return FrozenLabels(tuple(rated), tuple(keys), dict(sorted(counts.items())))


def load_frozen_labels(path: Path, expected_sha256: str, usable_flag: str) -> FrozenLabels:
    """The frozen export, refused unless its SHA-256 is the recorded one (M18)."""
    if sha256_file(path) != expected_sha256:
        raise LabelFileError("the label file differs from the frozen dataset v1 (M18)")
    with Path(path).open(newline="", encoding="utf-8") as handle:
        return parse_rows(csv.DictReader(handle), usable_flag)


def check_counts(labels: FrozenLabels, expected: dict[str, int]) -> list[str]:
    """Differences between the loaded counts and the expected ones (empty = as expected)."""
    return [f"{key}: {labels.counts.get(key, 0)} != {value}" for key, value in sorted(expected.items())
            if labels.counts.get(key, 0) != value]


def rated_for(labels: FrozenLabels, split: str, sources: Sequence[str] | None = None) -> list[RatedPair]:
    """The usable rated pairs of one split (optionally of some sources)."""
    return [r for r in labels.rated if r.split == split and (sources is None or r.label_source in sources)]


HUMAN_TEST_SOURCES = ("pairs-v1-human", "pairs-v2-human-adj")


def load_test_rows_m20(path: Path, expected_sha256: str, sources: Sequence[str] = HUMAN_TEST_SOURCES) -> list[dict]:
    """Human test label rows, for the two uses M20 allows before Phase 8 only: reproducing the reported
    baseline (E5 / E5b-brand) and label-only statistics (noise ceiling, rater leniency); in Phase 8 only
    through `phase8.run_test`, after the approved record's checks (M59). Never otherwise for scoring a
    candidate variant. Rows carry the fields `matching_evaluation.labels_for` reads."""
    if sha256_file(path) != expected_sha256:
        raise LabelFileError("the label file differs from the frozen dataset v1 (M18)")
    with Path(path).open(newline="", encoding="utf-8") as handle:
        return [{"id": r["label_id"], "ml_split": r["ml_split"], "label_source": r["label_source"],
                 "campaign_id": r["campaign_id"], "creator_id": r["creator_id"], "rater": r["rater"],
                 "brand_rating": float(r["brand_rating"]), "creator_rating": float(r["creator_rating"]),
                 "rationale": ""}
                for r in csv.DictReader(handle) if r["ml_split"] == TEST and r["label_source"] in sources]
