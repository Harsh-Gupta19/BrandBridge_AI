"""Matching v2 settings (P2: creator profiles, clusters, best-post index, arm C campaign texts)."""

from __future__ import annotations

from dataclasses import dataclass

V1_RUNS = ".local/evidence/matching_experiment/content_rebuild/runs"
V1_WORKING = ".local/evidence/matching_experiment/content_rebuild/working"


@dataclass(frozen=True)
class P2Config:
    """Inputs (v1 files, pinned by SHA-256) and the spec's section 5-6 constants."""

    evidence_dir: str = ".local/evidence/matching_v2"
    # NEW bundle v1.1 predictions over all posts (spec section 4).
    predictions_file: str = f"{V1_RUNS}/new_bundles_20261129T150021Z_2b1b3364/predictions_new.parquet"
    # Posts export (post -> pseudonymised creator) and the base-e5 query vectors of v1 (OLD Output01 run + fallback).
    posts_file: str = f"{V1_RUNS}/posts_export_20261129T143159Z_7e8ca10b/posts_v1.parquet"
    vectors_file: str = f"{V1_WORKING}/old_output01_20261129T150139Z_7e8ca10b/vectors_old_query.npy"
    vector_index_file: str = f"{V1_WORKING}/old_output01_20261129T150139Z_7e8ca10b/vectors_index.parquet"
    fallback_vectors_file: str = f"{V1_RUNS}/db_inputs_20261130T191104Z_b73a6649/fallback_vectors.npy"
    fallback_index_file: str = f"{V1_RUNS}/db_inputs_20261130T191104Z_b73a6649/fallback_index.parquet"
    # v1 category clusters of the NEW generation (production plan_clusters + centroid), reused as V1 / C clusters.
    v1_clusters_dir: str = f"{V1_RUNS}/creator_content_20261129T171131Z_3fae6280/new"
    # Campaign fields (N01) and the search encoder (v1 recipe, M34).
    annotation_run: str = ".local/evidence/matching_v2/campaign_annotation/runs/annotation_v2_1_20261201T071417Z_d02155fc"
    encoder_dir: str = ".local/output_01/runtime/AC/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98"
    # Snapshot date: the v1 content snapshot (CreatorContentConfig.computed_at), for the 90-day window and recency.
    snapshot_date: str = "2026-11-29T00:00:00+00:00"
    window_days: int = 90
    window_min_posts: int = 3
    half_life_days: float = 180.0
    # Kept dimensions after Gate 1 (N05, N06); the creator-side inputs of the dropped ones are not built.
    profile_dimensions: tuple[str, ...] = ("subcategory", "commercial_intent", "language")
    min_campaign_confidence: float = 0.5
    # V2a: a subcategory with fewer posts falls back to the v1 category cluster.
    v2a_min_posts: int = 5
    # V2b (spec section 6): within each category with >= 10 posts, k = min(4, floor(n / 10)), seed 13, merge < 5.
    v2b_min_posts: int = 10
    v2b_max_k: int = 4
    v2b_posts_per_k: int = 10
    v2b_seed: int = 13
    v2b_n_init: int = 10
    v2b_min_cluster: int = 5
    excluded_categories: tuple[str, ...] = ("unclear",)  # as production plan_clusters (policy.EXCLUDED_CATEGORIES)
    spot_check_creators: int = 20
    spot_check_seed: int = 13
