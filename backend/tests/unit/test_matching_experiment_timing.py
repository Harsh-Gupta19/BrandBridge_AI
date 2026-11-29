"""Stage timings and the free-disk floor."""

from __future__ import annotations

from itertools import count

import pytest

from app.ml.training.matching_experiment.timing import (
    BYTES_PER_GB,
    DiskSpaceError,
    require_free_disk,
    stage,
)


def test_a_stage_records_seconds_items_per_second_and_disk(tmp_path):
    ticks = count(start=10.0, step=2.0)
    timings = []
    with stage("encode", timings, disk_path=tmp_path, clock=lambda: next(ticks), free_gb=lambda _: 5.0) as t:
        t.items = 100
    (timing,) = timings
    assert timing.name == "encode" and timing.seconds == 2.0 and timing.items_per_second == 50.0
    assert timing.free_disk_gb_start == 5.0 and timing.free_disk_gb_end == 5.0
    assert timing.peak_rss_mb > 0


def test_a_failing_stage_is_still_recorded():
    timings = []
    with pytest.raises(RuntimeError), stage("boom", timings):
        raise RuntimeError("x")
    assert [t.name for t in timings] == ["boom"]


def test_no_items_gives_no_rate():
    timings = []
    with stage("load", timings):
        pass
    assert timings[0].items_per_second is None


def test_the_disk_floor_refuses_a_write_that_would_pass_it(tmp_path):
    assert require_free_disk(tmp_path, 3.0, free_gb=lambda _: 5.0) == 5.0
    with pytest.raises(DiskSpaceError):
        require_free_disk(tmp_path, 3.0, needed_bytes=int(2.5 * BYTES_PER_GB), free_gb=lambda _: 5.0)
    with pytest.raises(DiskSpaceError):
        require_free_disk(tmp_path, 3.0, free_gb=lambda _: 2.9)
