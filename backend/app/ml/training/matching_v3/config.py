"""Matching v3 settings (P0 / P1): inputs pinned by SHA-256, seeds, sample sizes, thresholds."""

from __future__ import annotations

from dataclasses import dataclass

V2 = ".local/evidence/matching_v2"
V1_RUNS = ".local/evidence/matching_experiment/content_rebuild/runs"


@dataclass(frozen=True)
class V3Config:
    evidence_dir: str = ".local/evidence/matching_v3"
    spec_file: str = "docs/ml/matching-v3/MATCHING_V3_PLAN_SPEC.md"
    spec_sha256: str = "a21bdcf7b037c07db9b87226b17fc67d9f498aa563bd7c6afc57fca9d1d7faa9"  # v1.1
    # Inputs (spec section 4)
    annotation_run: str = f"{V2}/campaign_annotation/runs/annotation_v2_1_20261201T071417Z_d02155fc"
    annotations_concat_sha256: str = "b314ba9c8da57bedf3d4e377fc9d25b22e920bccc210532329f34fac9a9838ba"
    gold_marks: str = f"{V2}/gold/sheets/sheet_gold_briefs_v1/imports/47ca6432fcbd_marks_by_ref.json"
    gold_marks_sha256: str = "7efddf706964a7e92de38e5552447878a2a818eac0c5ab3ea45ccd306e329d0e"
    predictions_file: str = f"{V1_RUNS}/new_bundles_20261129T150021Z_2b1b3364/predictions_new.parquet"
    predictions_sha256: str = "2a4bd095bf1aa2c922145ab3effd6d458abafcf755c8027e0f2692581213a3d2"
    encoder_dir: str = ".local/output_01/runtime/AC/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98"
    # Sample and split (spec section 4)
    seed: str = "20261202"
    sample_size: int = 100
    gold_in_sample: int = 50
    min_pool: int = 15
    validation: int = 40
    test: int = 60
    validation_gold: int = 20
    test_gold: int = 30
    min_confidence: float = 0.5  # derived values kept as in v2 (W_d)
