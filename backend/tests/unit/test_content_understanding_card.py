"""Dataset card: support policy, counts and a render without captions."""

from datetime import UTC, datetime

import pandas as pd

from app.ml.training.content_understanding import card
from app.ml.training.content_understanding import dataset_rows as dr
from tests.unit.test_content_understanding_dataset import SALT, record

NOW = datetime(2026, 11, 26, tzinfo=UTC)


def frame():
    recs = []
    for i in range(6):
        split = ("train", "train", "train", "validation", "validation", "test")[i]
        recs.append(
            record(
                f"p{i}",
                split=split,
                creator=f"c{i % 3}",
                group=f"g{i}",
                caption=f"SECRET CAPTION {i}",
            )
        )
    return pd.DataFrame(dr.build_rows(recs, SALT, NOW))


def test_support_status_thresholds():
    ok = {
        "train": {"posts": 50, "creators": 10},
        "validation": {"posts": 20, "creators": 5},
        "test": {"posts": 20, "creators": 5},
    }
    assert card.support_status(ok) == {"trainable": True, "measurable": True}
    low = {**ok, "test": {"posts": 19, "creators": 5}}
    assert card.support_status(low) == {"trainable": True, "measurable": False}
    assert card.support_status({})["trainable"] is False


def test_label_counts_long_table():
    counts = card.label_counts(frame(), "subject_tags")
    train = counts[(counts["label"] == "breakfast") & (counts["split"] == "train")]
    assert int(train["posts"].sum()) == 3 and int(train["creators"].sum()) == 3


def test_card_has_counts_but_no_captions():
    f = frame()
    manifest = {
        "exported_at": NOW.isoformat(),
        "git_sha": "abc",
        "git_dirty": False,
        "source": "s",
        "split_source": "creator_profiles.ml_split",
        "field_state_version": "field_state_v1",
        "field_state_run_id": "r",
        "taxonomy_file": "t.json",
        "taxonomy_sha256": "0" * 64,
        "encoder": "e",
        "creator_ids": "pseudonymised",
        "files": {
            "a.parquet": {"rows": 5, "sha256": "1" * 64, "sealed": False},
            "b.parquet": {"rows": 1, "sha256": "2" * 64, "sealed": True},
        },
    }
    extras = {
        "test_creators_total": 3,
        "test_creators_with_posts": 3,
        "c041_status_changed": 0,
        "noise_rows": card.noise_rows(f, []),
        "notes": ["n1"],
    }
    text = card.build_card(f, manifest, extras)
    assert "SECRET CAPTION" not in text
    assert "## Support policy" in text and "(sealed)" in text and "- n1" in text
