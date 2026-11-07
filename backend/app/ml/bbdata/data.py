"""Read-only loader for the BrandBridge freeze v1 Parquet export (model development only).

Not used by the API. The data lives outside the repo, in BB_DATA (default ``~/brandbridge_data``),
copied from the ``brandbridge-freeze:v1`` container::

    docker cp freeze:/opt/brandbridge/data/. ~/brandbridge_data/

Rules this module enforces:

* Train on ``train``, tune on ``validation``. The ``test`` split and ``eval/pair_labels.json`` are
  for the final evaluation only and need an explicit ``allow_test=True``.
* Every creator stays in the candidate pool; only ``creator_role == "pool"`` creators may appear in
  training or validation labels.
* Column names come from ``parquet/_schema.json``.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pandas as pd

IMAGE_TAG = "brandbridge-freeze:v1"
SPLITS = ("train", "validation", "test")
CREATOR_ROLES = ("pool", "test_only")
SPLIT_TABLES = {
    "campaigns": "campaigns",
    "campaign_requirements": "campaign_requirements",
    "brands": "brand_profiles",
}


class TestSplitAccessError(PermissionError):
    """Raised when test data is requested without ``allow_test=True``."""


class DataLeakError(AssertionError):
    """Raised when ids used for training also appear in validation / test."""


def data_dir() -> Path:
    """The freeze data folder: BB_DATA, or ~/brandbridge_data."""
    return Path(os.environ.get("BB_DATA") or Path.home() / "brandbridge_data").expanduser()


@lru_cache(maxsize=4)
def _schema(root: str) -> dict[str, Any]:
    path = Path(root) / "parquet" / "_schema.json"
    if not path.exists():
        raise FileNotFoundError(
            f"No freeze data at {root}: set BB_DATA or run "
            "'docker cp freeze:/opt/brandbridge/data/. ~/brandbridge_data/'."
        )
    return json.loads(path.read_text(encoding="utf-8"))


def schema() -> dict[str, Any]:
    """parquet/_schema.json: table -> columns, types, rows and split columns."""
    return _schema(str(data_dir()))


def tables() -> list[str]:
    return sorted(schema()["tables"])


def columns(name: str) -> list[str]:
    """Column names of one table, from _schema.json."""
    return [c["name"] for c in _table_schema(name)["columns"]]


def _table_schema(name: str) -> dict[str, Any]:
    known = schema()["tables"]
    if name not in known:
        raise KeyError(f"Unknown table {name!r}. Exported tables: {', '.join(sorted(known))}")
    return known[name]


def load_table(name: str, columns: Iterable[str] | None = None) -> pd.DataFrame:
    """Read parquet/<name>.parquet. Does NOT filter by split - prefer the split helpers below."""
    import pandas as pd

    meta = _table_schema(name)
    wanted = list(columns) if columns is not None else None
    if wanted is not None:
        unknown = sorted(set(wanted) - {c["name"] for c in meta["columns"]})
        if unknown:
            raise KeyError(f"{name} has no column(s) {unknown}")
    return pd.read_parquet(data_dir() / "parquet" / meta["file"], columns=wanted)


def _check_split(split: str, allow_test: bool) -> None:
    if split not in SPLITS:
        raise ValueError(f"split must be one of {SPLITS}, not {split!r}")
    if split == "test" and not allow_test:
        raise TestSplitAccessError(
            "The test split is for the final evaluation only. Train on 'train', tune on "
            "'validation', and pass allow_test=True once, for the final reported numbers."
        )


def _by_split(table: str, split: str, allow_test: bool) -> pd.DataFrame:
    _check_split(split, allow_test)
    meta = _table_schema(table)
    if "split" not in meta["split_columns"]:
        raise KeyError(f"{table} has no 'split' column in _schema.json")
    import pandas as pd

    path = data_dir() / "parquet" / meta["file"]
    return pd.read_parquet(path, filters=[("split", "==", split)]).reset_index(drop=True)


def campaigns(split: str, *, allow_test: bool = False) -> pd.DataFrame:
    return _by_split(SPLIT_TABLES["campaigns"], split, allow_test)


def campaign_requirements(split: str, *, allow_test: bool = False) -> pd.DataFrame:
    return _by_split(SPLIT_TABLES["campaign_requirements"], split, allow_test)


def brands(split: str, *, allow_test: bool = False) -> pd.DataFrame:
    return _by_split(SPLIT_TABLES["brands"], split, allow_test)


def creators(role: str | None = None) -> pd.DataFrame:
    """All creator profiles (the candidate pool for every split), or one creator_role.

    role="pool": may appear in training / validation labels.
    role="test_only": candidates only; never use them in training or validation labels.
    """
    df = load_table("creator_profiles")
    if role is None:
        return df
    if role not in CREATOR_ROLES:
        raise ValueError(f"role must be None or one of {CREATOR_ROLES}, not {role!r}")
    return df[df["creator_role"] == role].reset_index(drop=True)


def pair_labels(*, allow_test: bool = False) -> pd.DataFrame:
    """The 50 human-rated pairs on the frozen test campaigns (eval/pair_labels.json)."""
    if not allow_test:
        raise TestSplitAccessError(
            "eval/pair_labels.json labels the frozen test campaigns: final evaluation only. "
            "Pass allow_test=True."
        )
    import pandas as pd

    doc = json.loads((data_dir() / "eval" / "pair_labels.json").read_text(encoding="utf-8"))
    return pd.DataFrame(doc["pair_labels"])


def check_no_leak(train_ids: Iterable[Any], other_ids: Iterable[Any], what: str = "ids") -> None:
    """Raise DataLeakError when a training id also appears in validation / test."""
    overlap = {str(x) for x in train_ids} & {str(x) for x in other_ids}
    if overlap:
        sample = ", ".join(sorted(overlap)[:5])
        raise DataLeakError(f"{len(overlap)} {what} appear in both sets, e.g. {sample}")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def data_fingerprint() -> dict[str, Any]:
    """What every experiment log must record about the data it used."""
    splits_dir = data_dir() / "splits"
    recorded = (splits_dir / "splits_v1.json.sha256").read_text(encoding="utf-8").split()[0]
    actual = _sha256(splits_dir / "splits_v1.json")
    if actual != recorded:
        raise DataLeakError(f"splits_v1.json sha256 {actual} != splits_v1.json.sha256 {recorded}")
    doc = json.loads((splits_dir / "splits_v1.json").read_text(encoding="utf-8"))
    return {
        "image_tag": IMAGE_TAG,
        "splits_sha256": recorded,
        "t0": doc["t0"],
        "split_seed": doc["seed"],
        "split_rules_version": doc["rules_version"],
        "freeze_dump_sha256": doc["freeze_dump_sha256"],
    }
