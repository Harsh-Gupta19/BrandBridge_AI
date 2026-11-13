"""Versioned caption snapshots with explicit exclusions and reusable group splits."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.ml.bbdata import check_no_leak
from app.ml.training.category_classification.config import (
    ExperimentConfig,
    digest,
    file_hash,
    private_directory,
    provenance,
    write_json,
)
from app.ml.training.category_classification.text import clean_caption

DATA_VERSION = "caption_primary_category_v1"
SPLIT_VERSION = "creator_identity_exact_duplicate_groups_v1"
LIMITATIONS = [
    "Labels are not assumed human-reviewed; provenance describes records, not label quality.",
    "Near-duplicate audit only removes hashtags, masks numbers and casefolds; no semantic deduplication.",
    "Cross-creator templates can remain; scores may reflect synthetic template recognition.",
    "Identity grouping uses supplied shared user IDs; unknown cross-profile identities are unresolved.",
    "No test_only captions, campaign test data or pair labels were exported or evaluated.",
]


class Groups:
    """Deterministic union-find for linked creators and exact duplicate text."""

    def __init__(self, creators: list[str]):
        self.parent = {c: c for c in creators}

    def root(self, creator: str) -> str:
        parent = self.parent[creator]
        if parent != creator:
            self.parent[creator] = self.root(parent)
        return self.parent[creator]

    def join(self, creators: list[str]) -> None:
        if not creators:
            return
        roots = [self.root(c) for c in creators]
        smallest = min(roots)
        for root in roots:
            self.parent[root] = smallest


def template_key(caption: str) -> str:
    """Cheap template screen, deliberately not a claim of semantic equivalence."""
    caption = re.sub(r"#[\w]+", " ", caption.casefold())
    return " ".join(re.sub(r"\d+", "<number>", caption).split())


def assign_splits(frame: pd.DataFrame, config: ExperimentConfig) -> pd.Series:
    """Search seeded creator-group holdouts for coverage before ratio closeness.

    No captions are independently randomly split. Category coverage takes priority
    over exact 80/20 proportions. Unsupported categories remain explicit in audits.
    """
    groups = sorted(frame["group_id"].unique())
    if len(groups) < 2:
        raise ValueError("Fewer than two independent groups; leakage-safe evaluation impossible")
    sizes = frame.groupby("group_id")["creator_id"].nunique().reindex(groups)
    group_categories = frame.groupby("group_id")["category"].agg(set).to_dict()
    categories = set(frame.category)
    coverable = {c for c in categories if sum(c in group_categories[g] for g in groups) >= 2}
    target = sizes.sum() * config.development_fraction
    random = np.random.default_rng(config.seed)
    best: tuple[Any, set[str]] | None = None
    for _ in range(config.split_trials):
        ordered = list(random.permutation(groups))
        cumulative = sizes.reindex(ordered).cumsum().to_numpy()
        k = min(range(1, len(groups)), key=lambda n: abs(cumulative[n - 1] - target))
        development = set(ordered[:k])
        train_labels = set().union(*(group_categories[g] for g in groups if g not in development))
        dev_labels = set().union(*(group_categories[g] for g in development))
        score = (
            len(categories - train_labels),
            len(coverable - dev_labels),
            abs(sizes.reindex(sorted(development)).sum() - target),
            tuple(sorted(development)),
        )
        if best is None or score < best[0]:
            best = (score, development)
    chosen = best[1]
    return frame.group_id.map(lambda g: "Development" if g in chosen else "Train")


def prepare_frame(
    raw: pd.DataFrame,
    config: ExperimentConfig,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Audit pool records and exclude conflicts/duplicates without changing raw captions."""
    required = {"post_id", "creator_id", "caption", "category", "creator_role", "data_provenance"}
    if not required <= set(raw.columns):
        raise ValueError(f"Missing dataset fields: {sorted(required - set(raw.columns))}")
    if raw.post_id.isna().any() or raw.creator_id.isna().any() or raw.post_id.duplicated().any():
        raise ValueError("Missing identities or repeated post IDs; source requires audit")
    if not raw.creator_role.isin(["pool", "test_only"]).all():
        raise ValueError("Unknown creator role; refusing preparation")
    # Do not retain protected captions even when a fixture/caller supplies mixed roles.
    protected_count = int((raw.creator_role != "pool").sum())
    frame = raw.loc[raw.creator_role == "pool"].copy().sort_values("post_id").reset_index(drop=True)
    for column in ["post_id", "creator_id"]:
        frame[column] = frame[column].astype(str)
    frame["original_caption"] = frame["caption"]
    frame["processed_caption"] = frame.caption.map(
        lambda x: clean_caption(x) if isinstance(x, str) else ""
    )
    frame["category"] = frame.category.map(lambda x: x.strip() if isinstance(x, str) else "")
    frame["label_provenance"] = frame.get(
        "label_provenance", pd.Series(index=frame.index, dtype=str)
    ).fillna("unknown")
    frame["data_provenance"] = frame.data_provenance.fillna("unknown").replace("", "unknown")
    frame["exclusion_reason"] = ""
    frame.loc[frame.processed_caption == "", "exclusion_reason"] = "missing_or_blank_caption"
    frame.loc[frame.category == "", "exclusion_reason"] += "|missing_or_blank_label"
    frame["exclusion_reason"] = frame.exclusion_reason.str.strip("|")
    frame["caption_hash"] = frame.processed_caption.map(digest)
    valid = frame.exclusion_reason == ""
    duplicate_groups = int((frame.loc[valid].groupby("caption_hash").size() > 1).sum())
    conflicts = frame.loc[valid].groupby("caption_hash").category.nunique()
    conflict_hashes = set(conflicts[conflicts > 1].index)
    frame.loc[valid & frame.caption_hash.isin(conflict_hashes), "exclusion_reason"] = (
        "conflicting_labels"
    )

    valid = frame.exclusion_reason == ""
    groups = Groups(sorted(frame.creator_id.unique()))
    if "identity_group" in frame:
        for _, group in frame.loc[frame.identity_group.notna()].groupby("identity_group"):
            groups.join(group.creator_id.unique().tolist())
    for _, group in frame.loc[valid].groupby("caption_hash"):
        groups.join(group.creator_id.unique().tolist())
    frame["group_id"] = frame.creator_id.map(groups.root)
    duplicate_mask = frame.loc[valid].duplicated("caption_hash", keep="first")
    duplicate_ids = frame.loc[valid].index[duplicate_mask]
    frame.loc[duplicate_ids, "exclusion_reason"] = "exact_duplicate"
    frame["included"] = frame.exclusion_reason == ""
    frame["split"] = "Excluded"
    eligible = frame.loc[frame.included]
    if eligible.empty:
        raise ValueError("No eligible labelled pool captions after exclusions")
    frame.loc[eligible.index, "split"] = assign_splits(eligible, config)
    eligible = frame.loc[frame.included]
    train = eligible[eligible.split == "Train"]
    development = eligible[eligible.split == "Development"]
    for key in ["creator_id", "group_id", "caption_hash"]:
        check_no_leak(train[key], development[key], what=key)
    frame["template_hash"] = frame.processed_caption.map(template_key).map(digest)
    overlap = set(frame.loc[train.index, "template_hash"]) & set(
        frame.loc[development.index, "template_hash"]
    )
    support = (
        eligible.groupby("category")
        .agg(
            posts=("post_id", "size"),
            creators=("creator_id", "nunique"),
            groups=("group_id", "nunique"),
        )
        .to_dict("index")
    )
    train_missing = sorted(set(eligible.category) - set(train.category))
    dev_missing = sorted(set(eligible.category) - set(development.category))
    audit = {
        "input_pool_posts": len(frame),
        "non_pool_records_not_retained": protected_count,
        "eligible_posts": len(eligible),
        "excluded_posts": int((~frame.included).sum()),
        "exclusion_counts": dict(Counter(frame.loc[~frame.included, "exclusion_reason"])),
        "category_vocabulary": sorted(eligible.category.unique()),
        "category_support": support,
        "provenance": frame.data_provenance.value_counts().to_dict(),
        "label_provenance": frame.label_provenance.value_counts().to_dict(),
        "conflicting_caption_groups": len(conflict_hashes),
        "exact_duplicate_caption_groups_before_conflict_exclusion": duplicate_groups,
        "template_overlap_groups": len(overlap),
        "semantic_deduplication": False,
        "missing_train_categories": train_missing,
        "missing_development_categories": dev_missing,
        "insufficient_independent_groups": [c for c, v in support.items() if v["groups"] < 2],
        "training_allowed": not train_missing and train.category.nunique() >= 2,
        "splits": {
            name: {
                "posts": len(group),
                "creators": group.creator_id.nunique(),
                "groups": group.group_id.nunique(),
                "categories": group.category.nunique(),
            }
            for name, group in eligible.groupby("split")
        },
        "limitations": LIMITATIONS,
    }
    return frame.drop(columns=["caption"]), audit


def save_dataset(
    raw: pd.DataFrame,
    destination: Path,
    config: ExperimentConfig,
    source: dict[str, Any],
) -> dict[str, Any]:
    """Create an immutable data version; existing destinations must be explicitly reused."""
    private_directory(destination)
    write_json(destination / "preparation_status.json", {"status": "preparing"})
    frame, audit = prepare_frame(raw, config)
    frame.to_parquet(destination / "dataset.parquet", index=False)
    columns = [
        "post_id",
        "creator_id",
        "category",
        "group_id",
        "caption_hash",
        "split",
        "included",
        "exclusion_reason",
        "data_provenance",
        "label_provenance",
    ]
    manifest = frame[columns]
    manifest.to_parquet(destination / "split_manifest.parquet", index=False)
    manifest.to_csv(destination / "split_manifest.csv", index=False)
    frame.loc[~frame.included].to_parquet(destination / "excluded_records.parquet", index=False)
    write_json(destination / "data_audit.json", audit)
    files = {
        p.name: file_hash(p)
        for p in sorted(destination.iterdir())
        if p.suffix in {".parquet", ".csv"}
    }
    write_json(destination / "preparation_config.json", config.model_dump())
    metadata = {
        "dataset_version": DATA_VERSION,
        "split_version": SPLIT_VERSION,
        "source": source,
        "seed": config.seed,
        "preparation_config": {
            "cleaning": config.cleaning.model_dump(),
            "development_fraction": config.development_fraction,
            "split_trials": config.split_trials,
        },
        "files": files,
        "dataset_hash": files["dataset.parquet"],
        "split_hash": files["split_manifest.parquet"],
        "audit_hash": file_hash(destination / "data_audit.json"),
        "preparation_config_hash": file_hash(destination / "preparation_config.json"),
    }
    metadata["preparation_environment"] = provenance()
    write_json(destination / "dataset_manifest.json", metadata)
    (destination / "dataset_summary.md").write_text(
        "# Caption dataset audit\n\n"
        + json.dumps(audit, indent=2, ensure_ascii=False)
        + "\n\nExact assignments: split_manifest.csv. Original captions: dataset.parquet.\n",
        encoding="utf-8",
    )
    write_json(destination / "preparation_status.json", {"status": "complete"})
    return metadata


def load_dataset(destination: Path) -> tuple[pd.DataFrame, dict[str, Any], dict[str, Any]]:
    """Verify saved data/assignment bytes and invariants; never regenerate assignments."""
    metadata = json.loads((destination / "dataset_manifest.json").read_text())
    for name, key in [
        ("data_audit.json", "audit_hash"),
        ("preparation_config.json", "preparation_config_hash"),
    ]:
        if file_hash(destination / name) != metadata[key]:
            raise ValueError("Dataset fingerprint mismatch; refusing reuse")
    for name, expected in metadata["files"].items():
        if Path(name).name != name or file_hash(destination / name) != expected:
            raise ValueError("Dataset fingerprint mismatch; refusing reuse")
    frame = pd.read_parquet(destination / "dataset.parquet")
    if not frame.creator_role.eq("pool").all():
        raise ValueError("Protected creator records in saved snapshot")
    included = frame[frame.included]
    if set(included.split) != {"Train", "Development"}:
        raise ValueError("Saved split must contain Train and Development only")
    train, dev = (included[included.split == s] for s in ["Train", "Development"])
    for column in ["post_id", "creator_id", "group_id", "caption_hash"]:
        check_no_leak(train[column], dev[column], column)
    return frame, metadata, json.loads((destination / "data_audit.json").read_text())
