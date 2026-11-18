"""Smoke test for the freeze v1 Parquet loader (app.ml.bbdata).

Skipped when pandas / pyarrow are missing or when the freeze data is not on this machine
(BB_DATA, default ~/brandbridge_data).
"""

import pytest

from app.ml import bbdata

pytest.importorskip("pandas")
pytest.importorskip("pyarrow")

needs_data = pytest.mark.skipif(
    not (bbdata.data_dir() / "parquet" / "_schema.json").exists(),
    reason="freeze v1 data not found (set BB_DATA or docker cp it to ~/brandbridge_data)",
)


def test_check_no_leak_raises_on_overlap() -> None:
    bbdata.check_no_leak(["a", "b"], ["c"])
    with pytest.raises(bbdata.DataLeakError):
        bbdata.check_no_leak(["a", "b"], ["b", "c"], what="campaign ids")


@needs_data
def test_campaign_and_brand_split_sizes() -> None:
    assert len(bbdata.campaigns("train")) == 397
    assert len(bbdata.campaigns("validation")) == 87
    assert len(bbdata.campaigns("test", allow_test=True)) == 164
    assert len(bbdata.brands("train")) == 231
    assert len(bbdata.brands("validation")) == 51
    assert len(bbdata.brands("test", allow_test=True)) == 44


def test_allow_test_is_off_by_default() -> None:
    import inspect

    for loader in (bbdata.campaigns, bbdata.campaign_requirements, bbdata.brands):
        assert inspect.signature(loader).parameters["allow_test"].default is False
    assert inspect.signature(bbdata.pair_labels).parameters["allow_test"].default is False


@needs_data
def test_train_requirements_and_label_creators() -> None:
    assert len(bbdata.campaign_requirements("train")) == 364
    # Only "pool" creators may appear in training / validation labels; all 1648 stay candidates.
    assert len(bbdata.creators("pool")) == 1475


@needs_data
def test_creator_roles() -> None:
    assert len(bbdata.creators()) == 1648
    assert len(bbdata.creators("pool")) == 1475
    assert len(bbdata.creators("test_only")) == 173


@needs_data
def test_no_id_in_two_splits() -> None:
    for loader in (bbdata.campaigns, bbdata.brands):
        ids = {s: set(loader(s, allow_test=True)["id"]) for s in bbdata.SPLITS}
        bbdata.check_no_leak(ids["train"], ids["validation"] | ids["test"])
        bbdata.check_no_leak(ids["validation"], ids["test"])


@needs_data
def test_test_split_needs_explicit_flag() -> None:
    for loader in (bbdata.campaigns, bbdata.campaign_requirements, bbdata.brands):
        with pytest.raises(bbdata.TestSplitAccessError, match="final evaluation"):
            loader("test")
    with pytest.raises(bbdata.TestSplitAccessError):
        bbdata.pair_labels()
    assert len(bbdata.pair_labels(allow_test=True)) == 50


@needs_data
def test_split_column_comes_from_schema() -> None:
    assert "split" in bbdata.columns("campaigns")
    assert "creator_role" in bbdata.columns("creator_profiles")
    with pytest.raises(KeyError):
        bbdata.load_table("campaigns", columns=["not_a_column"])


@needs_data
def test_data_fingerprint() -> None:
    fp = bbdata.data_fingerprint()
    assert fp["image_tag"] == "brandbridge-freeze:v1"
    assert fp["splits_sha256"] == "6a159db8ec6a5e874665e6468297567c2faf42d1510023ff723c065999d444e8"
    assert fp["t0"] == "2026-11-06T21:21:12Z"
