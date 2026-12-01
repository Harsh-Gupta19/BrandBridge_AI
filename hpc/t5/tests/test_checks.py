"""hpc/t5/checks: compare logic, tamper demo, frozen date, capture hook. No database (Rule A).

Needs pandas + pyarrow + freezegun (backend/.venv with hpc/t5/requirements-t5-app.txt); skipped
in hpc/t5/.venv, which has none of them.
"""

import sys
import time
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

pd = pytest.importorskip("pandas")
pytest.importorskip("pyarrow")
pytest.importorskip("freezegun")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "checks"))

from common import (  # noqa: E402
    Spec,
    compare_frames,
    creator_key,
    frozen_date,
    read_dump,
    read_only_url,
    subset,
    tamper,
    write_dump,
)

SPEC = Spec(name="t", keys=("campaign_id", "creator_key"), floats=("sr",), tol=5e-6)


def frame():
    return pd.DataFrame({"campaign_id": ["c1", "c1", "c2"], "creator_key": ["a", "b", "a"],
                         "sr": [0.61234, None, 0.5], "status": ["ELIGIBLE", "EXCLUDED", "REVIEW"],
                         "rank": pd.array([1, None, 1], dtype="Int64")})


def test_old_vs_old_passes():
    result = compare_frames(frame(), frame(), SPEC)
    assert result["ok"] and result["mismatches"] == {} and result["missing"] == 0


def test_one_tampered_value_fails_and_is_reported():
    bad, where = tamper(frame(), SPEC)
    result = compare_frames(frame(), bad, SPEC)
    assert not result["ok"]
    assert result["mismatches"] == {"sr": 1} and where["column"] == "sr"
    assert result["examples"][0]["campaign_id"] == "c1"


def test_change_within_tolerance_passes_and_beyond_fails():
    near, far = frame(), frame()
    near.loc[0, "sr"] += 4e-6
    far.loc[0, "sr"] += 1e-5  # one unit in the 5th decimal place
    assert compare_frames(frame(), near, SPEC)["ok"]
    assert compare_frames(frame(), far, SPEC)["mismatches"] == {"sr": 1}


def test_missing_extra_and_categorical_changes_fail():
    fewer = frame().iloc[:2]
    assert compare_frames(frame(), fewer, SPEC)["missing"] == 1
    assert compare_frames(fewer, frame(), SPEC)["extra"] == 1
    moved = frame()
    moved.loc[2, "status"] = "ELIGIBLE"
    assert compare_frames(frame(), moved, SPEC)["mismatches"] == {"status": 1}
    nulls = frame()
    nulls.loc[1, "sr"] = 0.0  # a null that becomes a number
    assert not compare_frames(frame(), nulls, SPEC)["ok"]


def test_tamper_without_floats_marks_a_text_column():
    spec = Spec(name="t", keys=("campaign_id", "creator_key"))
    bad, where = tamper(frame().drop(columns=["sr"]), spec)
    assert where["column"] == "status"
    assert not compare_frames(frame().drop(columns=["sr"]), bad, spec)["ok"]


def test_dump_round_trip_keeps_metadata(tmp_path):
    info = write_dump(frame(), SPEC, tmp_path / "t.parquet", {"git_sha": "abc"})
    df, meta = read_dump(tmp_path / "t.parquet")
    assert meta["git_sha"] == "abc" and meta["rows"] == 3 == info["rows"]
    assert compare_frames(frame(), df, SPEC)["ok"]
    assert (tmp_path / "t.json").exists()


def test_creator_key_is_stable_and_hides_the_id():
    uid = "00000000-0000-4000-8000-000000000001"
    assert creator_key(uid) == creator_key(uid) and uid not in creator_key(uid)
    assert len(creator_key(uid)) == 16


def test_subset_is_fixed_and_order_independent():
    pin = {"campaign_ids": ["x", "y", "z", "w"]}
    assert subset(pin, 2) == subset({"campaign_ids": ["w", "z", "y", "x"]}, 2)
    assert len(subset(pin, 3)) == 3


def test_frozen_date_freezes_the_date_but_not_the_timers():
    real_pc, real_mono = time.perf_counter, time.monotonic
    with frozen_date(date(2026, 11, 28)):
        assert datetime.now(UTC).date() == date(2026, 11, 28)
        assert date.today() == date(2026, 11, 28)
        assert time.perf_counter is real_pc and time.monotonic is real_mono
        t0 = datetime.now(UTC)
        time.sleep(0.02)
        assert (datetime.now(UTC) - t0).total_seconds() > 0.01  # ticks
    with frozen_date("2030-01-02"):
        assert datetime.now(UTC).date() == date(2030, 1, 2)
    assert datetime.now(UTC).year < 2030


def test_read_only_url_adds_the_option():
    url = read_only_url("postgresql+psycopg://u:p@127.0.0.1:1/db")
    assert url.endswith("?options=-c%20default_transaction_read_only%3Don")
    assert read_only_url("postgresql://h/db?sslmode=disable").count("?") == 1


def test_capture_wraps_and_restores_the_scoring_service():
    pytest.importorskip("app.services.pair_scoring")
    from app.services import pair_scoring
    from capture import capture

    cls = pair_scoring.PairScoringService
    before = (cls.score_campaign, cls.score_creator)
    with capture() as cap:
        assert cls.score_campaign is not before[0]
        assert cap.campaign_sets == [] and cap.creator_sets == []
    assert (cls.score_campaign, cls.score_creator) == before


def test_frozen_date_does_not_import_lazy_library_attributes_under_the_frozen_clock():
    pytest.importorskip("langchain_core")
    import importlib

    for name in [m for m in list(sys.modules) if m.startswith("langchain_core.messages")]:
        del sys.modules[name]
    importlib.import_module("langchain_core.messages")  # lazy __getattr__ attributes
    with frozen_date("2026-11-28"):
        assert datetime.now(UTC).date() == date(2026, 11, 28)
