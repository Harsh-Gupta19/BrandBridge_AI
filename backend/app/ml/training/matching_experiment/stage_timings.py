"""Stage timings of the experiment's runs for the HPC report: seconds, items per second and peak RAM per
stage, read from each run folder's `timings.json` (and the feature cache's per-generation pairs per second)."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

UNITS = {"posts_export": "posts", "old_output01": "posts", "new_bundles": "posts", "old_aux": "posts",
         "oracle": "post labels", "db_inputs": "posts", "creator_content": "creators",
         "search_vectors_full": "documents", "creator_documents": "documents", "features_cache": "pairs",
         "phase7_facts": "pairs"}
STAMP = re.compile(r"_\d{8}T\d{6}Z_[0-9a-f]{8}(_\d+)?$")


def kind(folder: Path) -> str:
    """The run kind: the folder name without its time stamp and config hash."""
    return STAMP.sub("", Path(folder).name)


def machine(folder: Path) -> str:
    """'<os> <machine>' from the run's environment record."""
    env = json.loads((Path(folder) / "environment.json").read_text())
    return f"{env.get('platform', '?').split('-')[0]} {env.get('machine', '?')}"


def rows(folder: Path) -> list[dict[str, Any]]:
    """One row per timed stage of a run folder."""
    name = kind(folder)
    host = machine(folder)
    out = []
    for t in json.loads((Path(folder) / "timings.json").read_text()):
        out.append({"run": name, "stage": t["name"], "machine": host, "items": t["items"],
                    "unit": UNITS.get(name, "items"), "seconds": round(t["seconds"], 1),
                    "per_second": None if t["items_per_second"] is None else round(t["items_per_second"], 1),
                    "peak_rss_mb": round(t["peak_rss_mb"])})
    return out


def cache_rates(folder: Path) -> list[dict[str, Any]]:
    """The feature cache's scoring rate per generation and split (pairs per second)."""
    metrics = json.loads((Path(folder) / "metrics.json").read_text())
    return [{"stage": stage, "pairs_per_second": rate, "seconds": metrics["stage_seconds"].get(stage)}
            for stage, rate in sorted(metrics.get("pairs_per_second", {}).items())]


def table(folders: Sequence[Path]) -> dict[str, Any]:
    """Every stage of the given runs, and the feature caches' per-generation rates."""
    return {"stages": [r for f in folders for r in rows(f)],
            "feature_cache_rates": {Path(f).name.split("_")[2]: cache_rates(f) for f in folders
                                    if kind(f) == "features_cache"}}
