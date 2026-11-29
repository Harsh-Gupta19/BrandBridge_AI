"""Tunables of the matching experiment's content rebuild, as frozen dataclasses.

Every value a run depends on lives here (or in a YAML file loaded over these defaults) and is
hashed into the run record, so a run folder always says exactly how it was produced.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


class ConfigError(ValueError):
    """A config file names a section or key that does not exist, or has the wrong shape."""


@dataclass(frozen=True)
class DiskConfig:
    """Stop before free disk would drop below this floor."""

    min_free_gb: float = 3.0


@dataclass(frozen=True)
class PostsExportConfig:
    """The posts export that Colab reads (captions; private Drive only)."""

    version: str = "posts_v1"
    file_name: str = "posts_v1.parquet"
    compression: str = "zstd"
    compression_level: int = 9
    row_group_size: int = 16384


@dataclass(frozen=True)
class Output01RunConfig:
    """How OLD Output01 is run to produce its predictions and the base-e5 query vectors."""

    device: str = "cuda"
    batch_size: int = 64
    platforms: tuple[str, ...] = ("instagram", "youtube")
    vector_dim: int = 384
    vector_dtype: str = "float32"
    capture_limit: int = 4096
    predictions_file: str = "predictions_old_output01.parquet"
    vectors_file: str = "vectors_old_query.npy"
    vector_index_file: str = "vectors_index.parquet"


@dataclass(frozen=True)
class ParityConfig:
    """M22: Colab GPU vs Mac CPU on a seeded sample."""

    sample_size: int = 2000
    seed: str = "matching-parity-v1"
    min_cosine: float = 0.9999
    min_label_agreement: float = 0.999


@dataclass(frozen=True)
class RebuildConfig:
    """All sections of the content rebuild."""

    evidence_dir: str = ".local/evidence/matching_experiment/content_rebuild"
    disk: DiskConfig = field(default_factory=DiskConfig)
    posts_export: PostsExportConfig = field(default_factory=PostsExportConfig)
    output01: Output01RunConfig = field(default_factory=Output01RunConfig)
    parity: ParityConfig = field(default_factory=ParityConfig)


def to_dict(config: Any) -> dict[str, Any]:
    """The config as plain JSON-ready data (tuples become lists)."""
    return json.loads(json.dumps(dataclasses.asdict(config)))


def config_hash(config: Any) -> str:
    """SHA-256 of the config's canonical JSON (sorted keys, no whitespace)."""
    canonical = json.dumps(to_dict(config), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _override(instance: Any, values: dict[str, Any], where: str) -> Any:
    """A copy of a dataclass instance with `values` applied; unknown keys are refused."""
    if not isinstance(values, dict):
        raise ConfigError(f"{where}: expected a mapping")
    fields = {f.name: f for f in dataclasses.fields(instance)}
    unknown = sorted(set(values) - set(fields))
    if unknown:
        raise ConfigError(f"{where}: unknown keys {unknown}")
    changes: dict[str, Any] = {}
    for name, value in values.items():
        current = getattr(instance, name)
        if dataclasses.is_dataclass(current):
            changes[name] = _override(current, value, f"{where}.{name}")
        elif isinstance(current, tuple):
            changes[name] = tuple(value)
        else:
            changes[name] = value
    return dataclasses.replace(instance, **changes)


def from_mapping(values: dict[str, Any] | None) -> RebuildConfig:
    """The default RebuildConfig with `values` (nested sections) applied."""
    return _override(RebuildConfig(), values or {}, "config")


def load_config(path: Path | None) -> RebuildConfig:
    """Load a YAML file over the defaults; no file means the defaults."""
    if path is None:
        return RebuildConfig()
    return from_mapping(yaml.safe_load(Path(path).read_text(encoding="utf-8")))
