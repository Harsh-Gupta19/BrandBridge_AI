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
class NewBundlesConfig:
    """How NEW (content bundles v1.1) is run, as the shadow catch-up runs it."""

    bundles_dir: str = "data/content_understanding/bundles_v1_1"
    encoder_dir: str = ".local/output_01/runtime/AC/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98"
    reference_pack: str = "data/content_understanding/bundles_v1_1/reference/reference_v1_1_validation.parquet"
    batch_size: int = 64
    part_size: int = 2048
    platforms: tuple[str, ...] = ("instagram", "youtube")
    torch_threads: int | None = None
    predictions_file: str = "predictions_new.parquet"
    max_peak_rss_mb: float = 2560.0


@dataclass(frozen=True)
class OldAuxConfig:
    """How OLD Output02 (commercial intent) and Output03 (language) are run, as the worker runs them."""

    batch_size: int = 64
    output02_bundle_dir: str = ".local/output_02/runs/output02_20261120T052014625384Z_f8b957a0/lr_full/bundle"
    output02_python: str = ".local/output_02/runtime_v1/bin/python"
    output03_bundle_dir: str = ".local/output_03/runs/language_20261119T192059324396Z_a9baca6a/bundle"
    output03_python: str = "/opt/anaconda3/envs/brandbridge/bin/python"
    predictions_file: str = "predictions_old_aux.parquet"


@dataclass(frozen=True)
class OracleConfig:
    """ORACLE: gold labels from the content-understanding dataset_v1 train / validation file only."""

    dataset_dir: str = "data/content_understanding/dataset_v1"
    splits: tuple[str, ...] = ("train", "validation")
    gold_score: float = 1.0
    gold_band: str = "high"
    predictions_file: str = "predictions_oracle.parquet"


@dataclass(frozen=True)
class CreatorContentConfig:
    """Summaries, clusters and centroids per generation (production functions, files only)."""

    computed_at: str = "2026-11-29T00:00:00+00:00"
    summaries_file: str = "summaries.jsonl"
    clusters_file: str = "clusters.jsonl"
    centroids_file: str = "centroids.npy"
    id_namespace: str = "matching-experiment-content-v1"


@dataclass(frozen=True)
class SearchVectorsConfig:
    """Full-coverage search vectors (M34): near-empty documents stay missing; parity with the production index."""

    min_text_chars: int = 20
    parity_min_cosine: float = 0.9999


REGIONAL_LANGUAGE_GROUP = "other_indian_languages_and_dialects"
# M36 (approved 2026-12-01): campaign ISO code -> Output03 language groups, for MQ8 option 2 only.
# "unclear" counts toward nothing; any code not listed contributes no share.
APPROVED_LANGUAGE_MAP: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("en", ("english", "hinglish")),
    ("hi", ("hindi", "hinglish")),
    *((code, (REGIONAL_LANGUAGE_GROUP,)) for code in ("mr", "kn", "ta", "bn", "te", "gu", "ml", "pa", "as", "or")),
)


@dataclass(frozen=True)
class HarnessConfig:
    """Phase 3 harness: frozen scoring config, frozen labels, pools, metrics and bootstrap settings."""

    scoring_name: str = "scoring-v2"
    labels_file: str = ".local/evidence/matching_experiment/dataset_v1/dataset_v1_frozen/pair_labels_v1.csv"
    labels_sha256: str = "9ccbc0779538628312d07f5af082aa6ff0089c609f5db0b1eba2f51849f3c317"
    usable_flag: str = "usable"
    splits_file: str = ".local/freeze_v2_data/splits/splits_v1.json"
    k: int = 5
    resamples_validation: int = 1000
    resamples_test: int = 2000
    weighted_mean_brand_share: float = 0.6
    measure_campaigns: int = 3
    pool_splits: tuple[str, ...] = ("validation", "test")
    # Generations built on gold-labelled posts only (M27): never on test (no gold there; M39).
    gold_generations: tuple[str, ...] = ("oracle", "new_on_gold", "old_on_gold")
    gold_splits: tuple[str, ...] = ("train", "validation")
    # MQ3: also write each content generation's summary-based category_fit (content_areas) to a side file.
    category_variants: bool = False
    # MQ5: creator-side features held at their current weight (they carry no information).
    fixed_creator_features: tuple[str, ...] = ("values_fit", "brand_pref")
    # MQ5 gate re-check (recommendation only).
    gate_thresholds: tuple[float, ...] = (0.40, 0.45, 0.50, 0.55, 0.60)
    # MQ6: brand share of the weighted mean, chosen on the tuning set (v4-val) as the trainer chooses L2.
    weighted_mean_shares: tuple[float, ...] = (0.3, 0.4, 0.5, 0.6, 0.7)
    # MQ7: LambdaMART grid (XGBoost rank:ndcg; 8 settings), deterministic.
    ranker_max_depth: tuple[int, ...] = (3, 5)
    ranker_n_estimators: tuple[int, ...] = (100, 300)
    ranker_learning_rate: tuple[float, ...] = (0.05, 0.1)
    ranker_seed: int = 13
    # M36: how eligibility R4 reads language shares with content on. "off" (MQ1-MQ7): as with content off
    # (the share check is not used); "production": shares as stored (the key mismatch, MQ8);
    # "mapped": shares re-keyed to ISO codes by `language_map` (MQ8, only with an approved map).
    r4_language_shares: str = "off"
    language_map: tuple[tuple[str, tuple[str, ...]], ...] = APPROVED_LANGUAGE_MAP


@dataclass(frozen=True)
class Phase7Config:
    """MQ8 (descriptive, validation): the variants and thresholds studied."""

    # M35: creator documents with 0 / 10 / 30 newest captions; 10 is production's and must reproduce M34.
    document_captions: tuple[int, ...] = (0, 10, 30)
    production_captions: int = 10
    # Cosine rescale ranges from the observed profile cosines of the scored validation pairs (percentiles).
    rescale_percentiles: tuple[tuple[float, float], ...] = ((5.0, 95.0), (10.0, 90.0))
    # Authenticity's tolerated sponsored share (production default 0.35), content on.
    sponsored_tolerances: tuple[float, ...] = (0.25, 0.35, 0.50)
    production_sponsored_tolerance: float = 0.35
    gate_alternative: float = 0.55
    # R4 slices by the campaign's required languages (M36): en / hi only vs any regional code.
    en_hi_languages: tuple[str, ...] = ("en", "hi")


@dataclass(frozen=True)
class Phase8Config:
    """The one-time human test (M59): the selection record, the runs it is built from, and what it lists."""

    record_file: str = "config/matching_selection_record_v1.json"
    record_kind: str = "phase8_record"
    test_kind: str = "phase8_test"
    cache_run: str = "features_cache_20261130T200726Z_ca8e1a9d"  # content off, R4 off (M36, M38)
    baselines_run: str = "baselines_20261130T201835Z_ca8e1a9d"  # M38: the reproduced E5b-brand and noise ceiling
    phase5_run: str = "phase5_20261130T215711Z_736ff896"  # M46 learned creator weights (M48 run)
    phase6_run: str = "phase6_20261130T221237Z_0bb62829"  # M50 LambdaMART settings and importances
    baseline: str = "E5b-brand"
    # Descriptive candidates (M59): name -> training sources / Phase 5 variant.
    lambdamart: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("LambdaMART v4", ("pairs-v4-ai-train",)),
        ("LambdaMART v4+v5", ("pairs-v4-ai-train", "pairs-v5-ai-train")))
    creator_weights: tuple[tuple[str, str], ...] = (("Learned creator weights v4", "v4"),
                                                    ("Learned creator weights v4+v5", "v4+v5"))
    single_rater_source: str = "pairs-v1-human"
    noise_ceiling_mutual: float = 0.555  # M38


@dataclass(frozen=True)
class Phase9Config:
    """The Monastery matching snapshot (M06): the runs it summarises (aggregates only)."""

    snapshot_file: str = "docs/ml/matching-experiment/monastery_matching_snapshot_v1.json"
    decisions_file: str = "docs/ml/matching-experiment/DECISIONS_matching.md"
    manifest_file: str = "docs/ml/matching-experiment/dataset_manifest_v1.json"
    phase4_run: str = "phase4_20261130T203854Z_5170f59b"  # MQ1, MQ2
    mq3_run: str = "mq3_old_20261130T204015Z_5170f59b"
    on_off_run: str = "on_off_20261130T204318Z_5170f59b"  # M43
    creator_content_run: str = "creator_content_20261129T171131Z_3fae6280"  # profile accuracy
    phase7_run: str = "phase7_20261201T001738Z_537dcf2c"
    phase8_test_run: str = "phase8_test_20261201T035857Z_3b204e04"
    record_commit: str = "6499909"  # the selection record committed before the test (M59)
    results_commit: str = "9209743"  # M60, M61
    preregistration_sha256: str = "9533f835d2172d25699d7f249869f863a8872ac79773b7e0df4857b6732b0563"  # M19
    deviations: tuple[str, ...] = ("M20", "M35", "M48", "M59")


@dataclass(frozen=True)
class ParityConfig:
    """M22: Colab GPU vs Mac CPU on a seeded sample."""

    sample_size: int = 2000
    seed: str = "matching-parity-v1"
    min_cosine: float = 0.9999
    min_label_agreement: float = 0.999
    device: str = "cpu"
    bundle_dir: str = ".local/output_01/runtime/AC/bundle"
    encoder_dir: str = ".local/output_01/runtime/AC/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98"


@dataclass(frozen=True)
class RebuildConfig:
    """All sections of the content rebuild."""

    evidence_dir: str = ".local/evidence/matching_experiment/content_rebuild"
    disk: DiskConfig = field(default_factory=DiskConfig)
    posts_export: PostsExportConfig = field(default_factory=PostsExportConfig)
    output01: Output01RunConfig = field(default_factory=Output01RunConfig)
    new_bundles: NewBundlesConfig = field(default_factory=NewBundlesConfig)
    old_aux: OldAuxConfig = field(default_factory=OldAuxConfig)
    oracle: OracleConfig = field(default_factory=OracleConfig)
    creator_content: CreatorContentConfig = field(default_factory=CreatorContentConfig)
    search_vectors: SearchVectorsConfig = field(default_factory=SearchVectorsConfig)
    harness: HarnessConfig = field(default_factory=HarnessConfig)
    phase7: Phase7Config = field(default_factory=Phase7Config)
    phase8: Phase8Config = field(default_factory=Phase8Config)
    phase9: Phase9Config = field(default_factory=Phase9Config)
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
