"""hpc/t5/flows/workload_pin.json + workload_counts.load_pin: no database (Rule A)."""

import json
import re
from pathlib import Path

import pytest
from db.workload_counts import ids_sha256, load_pin

PIN = Path(__file__).resolve().parents[1] / "flows" / "workload_pin.json"
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def test_ids_sha256_ignores_order():
    assert ids_sha256(["b", "a"]) == ids_sha256(["a", "b"]) != ids_sha256(["a"])


def test_committed_pin_is_self_consistent_and_ids_only():
    pin = load_pin(PIN)
    assert pin["as_of_date"] == "2026-11-28"
    assert pin["campaign_count"] == len(pin["campaign_ids"]) == 46
    assert pin["creator_pool_size"] == 1382
    assert pin["pairs"] == 46 * 1382
    assert all(UUID.match(i) for i in pin["campaign_ids"])  # IDs only, no names
    assert "creator_ids" not in pin  # the pool is pinned by size + sha256 only


def test_load_pin_rejects_an_edited_list(tmp_path):
    pin = json.loads(PIN.read_text(encoding="utf-8"))
    pin["campaign_ids"] = pin["campaign_ids"][:-1]
    bad = tmp_path / "pin.json"
    bad.write_text(json.dumps(pin), encoding="utf-8")
    with pytest.raises(SystemExit):
        load_pin(bad)
