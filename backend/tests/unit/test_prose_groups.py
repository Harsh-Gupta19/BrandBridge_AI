"""The caption training reader defaults to the creator profile split (no database needed)."""

import inspect

import pytest

from app.ml.training.prose_groups import caption_training_statement, load_caption_training_rows


def test_default_split_is_the_creator_profile_split():
    sql = str(caption_training_statement())
    assert "m.profile_split AS split" in sql
    assert "annotation." not in sql
    assert str(caption_training_statement("profile")) == sql


def test_loader_default_matches_statement_default():
    default = inspect.signature(load_caption_training_rows).parameters["split_source"].default
    assert default == "profile"


def test_annotation_membership_only_when_asked_for():
    sql = str(caption_training_statement("annotation"))
    assert "JOIN annotation.dataset_membership d ON d.post_id = p.id" in sql
    assert "d.partition AS split" in sql


def test_unknown_split_source_is_rejected():
    with pytest.raises(ValueError):
        caption_training_statement("unknown")
