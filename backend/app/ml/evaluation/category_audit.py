"""Step 1: immutable-artifact audit and opt-in rescore, without training or DB access."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import precision_recall_fscore_support

from app.ml.evaluation.category_classification import evaluate
from app.ml.evaluation.category_diagnostics import nutrition_diagnostics, review_sample
from app.ml.evaluation.category_taxonomy import load_mapping, mapping_identity, rescore_predictions
from app.ml.inference.category_classification import load_artifact
from app.ml.training.category_classification.config import (
    METHOD,
    REPO,
    digest,
    file_hash,
    private_directory,
    provenance,
    write_json,
)
from app.ml.training.category_classification.dataset import load_dataset, template_key


def artifact_inventory(directories: dict[str, Path]) -> dict[str, str]:
    """Hash every original file, including reports not covered by an earlier manifest."""
    return {
        f"{label}/{p.relative_to(root)}": file_hash(p)
        for label, root in directories.items()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def markdown_table(frame: pd.DataFrame) -> str:
    """Aggregate-only tables without adding the optional tabulate dependency."""
    return (
        "| "
        + " | ".join(map(str, frame.columns))
        + " |\n| "
        + " | ".join(["---"] * len(frame.columns))
        + " |\n"
        + "\n".join(
            "| " + " | ".join(map(str, row)) + " |"
            for row in frame.itertuples(index=False, name=None)
        )
    )


def verify_run(
    run: Path, dataset: pd.DataFrame, metadata: dict[str, Any]
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Validate original evidence before computing new diagnostics from it."""
    manifest = json.loads((run / "manifest.json").read_text())
    config = json.loads((run / "config.json").read_text())
    metrics = json.loads((run / "metrics.json").read_text())
    if (
        manifest["method_id"] != METHOD
        or manifest["status"] != "complete"
        or manifest["evaluation_split"] != "Development"
        or manifest["refit_train_plus_development"]
    ):
        raise ValueError("Only complete Train-only method 01 Development runs may be audited")
    for name in ["dataset_hash", "split_hash"]:
        if manifest[name] != metadata[name]:
            raise ValueError("Run and dataset fingerprints differ")
    if config["cleaning"] != metadata["preparation_config"]["cleaning"]:
        raise ValueError("Run and dataset preprocessing differ")
    for name, expected in manifest["artifacts"].items():
        if Path(name).name != name or file_hash(run / name) != expected:
            raise ValueError(f"Saved run artifact fingerprint mismatch: {name}")
    p = pd.read_parquet(run / "predictions.parquet")
    dev = dataset[dataset.included & dataset.split.eq("Development")]
    if p.post_id.duplicated().any() or set(p.post_id) != set(dev.post_id):
        raise ValueError("Saved prediction membership differs from exact Development assignments")
    joined = p.merge(
        dev[
            [
                "post_id",
                "creator_id",
                "category",
                "original_caption",
                "processed_caption",
                "data_provenance",
                "label_provenance",
            ]
        ],
        on="post_id",
        suffixes=("", "_dataset"),
        validate="one_to_one",
    )
    for name in ["creator_id", "original_caption"]:
        if not joined[name].equals(joined[f"{name}_dataset"]):
            raise ValueError("Saved prediction data differs from dataset")
    if not joined.true_category.equals(joined.category):
        raise ValueError("Saved prediction truth differs from original labels")
    if not np.array_equal(joined.correctness, joined.true_category.eq(joined.predicted_category)):
        raise ValueError("Saved correctness flags differ")
    labels = sorted(dataset.loc[dataset.included, "category"].unique())
    actual, _, _ = evaluate(joined, joined.predicted_category.to_numpy(), labels)
    for name in ["macro_f1", "accuracy", "weighted_f1", "creator_average_accuracy"]:
        if not np.isclose(actual[name], metrics["selected"][name]):
            raise ValueError("Saved metrics do not reproduce from predictions")
    candidates = pd.read_csv(run / "tuning_results.csv")
    selected = candidates[candidates.candidate_id.eq(manifest["selected_candidate_id"])].iloc[0]
    settings = json.loads(selected.settings)
    return joined, {
        "run_id": run.name,
        "run_path": str(run),
        "command": manifest["command"],
        "dataset_hash": manifest["dataset_hash"],
        "split_hash": manifest["split_hash"],
        "config_sha256": file_hash(run / "config.json"),
        "pipeline_sha256": file_hash(run / "pipeline.joblib"),
        "predictions_sha256": file_hash(run / "predictions.parquet"),
        "selected_settings": settings,
        "metrics": actual,
        "artifacts_verified": True,
    }


def run_audit(
    dataset_dir: Path,
    baseline_run: Path,
    tuned_run: Path,
    mapping_file: Path,
    output_root: Path,
    prior_review: Path | None = None,
    seed: int = 42,
) -> Path:
    """Read immutable local inputs and write a new unique analysis directory only."""
    inputs = {"dataset": dataset_dir, "baseline": baseline_run, "tuned": tuned_run}
    before = artifact_inventory(inputs)
    frame, metadata, saved_audit = load_dataset(dataset_dir)
    eligible = frame[frame.included]
    train, dev = [eligible[eligible.split.eq(split)] for split in ["Train", "Development"]]
    if not frame.processed_caption.map(digest).equals(frame.caption_hash):
        raise ValueError("Saved exact caption hashes do not reproduce")
    if not frame.processed_caption.map(template_key).map(digest).equals(frame.template_hash):
        raise ValueError("Saved template hashes do not reproduce")
    assignments = pd.read_parquet(dataset_dir / "split_manifest.parquet")
    pd.testing.assert_frame_equal(frame[list(assignments.columns)], assignments)
    baseline_predictions, baseline = verify_run(baseline_run, frame, metadata)
    predictions, tuned = verify_run(tuned_run, frame, metadata)
    if set(baseline_predictions.post_id) != set(predictions.post_id):
        raise ValueError("Baseline and tuned Development memberships differ")
    mapping = load_mapping(mapping_file, list(saved_audit["category_vocabulary"]))
    mapped_predictions, taxonomy = rescore_predictions(predictions, mapping)
    # The record is explicitly a rescore; never append it to trained-model registers.
    taxonomy["source_run_id"] = tuned_run.name
    taxonomy["mapping_file"] = mapping_identity(mapping_file)
    source_check = None
    if prior_review:
        review = json.loads(prior_review.read_text())
        if (
            review["dataset_hash"] != metadata["dataset_hash"]
            or review["split_hash"] != metadata["split_hash"]
        ):
            raise ValueError("Earlier source reconciliation belongs to a different dataset")
        source_check = {
            "evidence_file": str(prior_review),
            "evidence_sha256": file_hash(prior_review),
            "query_result": review["pool_source_query"],
            "new_database_query": False,
            "conclusion": review["historical_count_reconciliation"],
        }
    pipeline_artifact = load_artifact(tuned_run / "pipeline.joblib")
    if (
        pipeline_artifact["dataset_hash"] != metadata["dataset_hash"]
        or pipeline_artifact["split_hash"] != metadata["split_hash"]
    ):
        raise ValueError("Selected model fingerprint differs from saved data")
    diagnostics, nutrition, coefficients, zeros = nutrition_diagnostics(
        pipeline_artifact["pipeline"], predictions, seed
    )
    per_category = (
        eligible.groupby(["category", "split"])
        .agg(
            posts=("post_id", "size"),
            creators=("creator_id", "nunique"),
            independent_groups=("group_id", "nunique"),
            known_identity_ids=("identity_group", "nunique"),
        )
        .reset_index()
    )
    records = eligible.assign(
        record_provenance=eligible.data_provenance.where(
            eligible.data_provenance.isin(["SYNTHETIC", "PUBLIC_OBSERVABLE"]), "unknown"
        )
    )
    provenance_counts = (
        records.groupby(["split", "category", "record_provenance"])
        .size()
        .rename("posts")
        .reset_index()
    )
    complete_index = pd.MultiIndex.from_product(
        [
            ["Train", "Development"],
            sorted(eligible.category.unique()),
            ["SYNTHETIC", "PUBLIC_OBSERVABLE", "unknown"],
        ],
        names=["split", "category", "record_provenance"],
    )
    provenance_counts = (
        provenance_counts.set_index(["split", "category", "record_provenance"])
        .reindex(complete_index, fill_value=0)
        .reset_index()
    )
    label_provenance = (
        eligible.groupby(["split", "category", "label_provenance"], dropna=False)
        .size()
        .rename("posts")
        .reset_index()
    )
    overlaps = {
        name: len(set(train[name].dropna()) & set(dev[name].dropna()))
        for name in [
            "post_id",
            "creator_id",
            "identity_group",
            "group_id",
            "processed_caption",
            "caption_hash",
            "template_hash",
        ]
    }
    template_keys = set(train.template_hash) & set(dev.template_hash)
    template_affected = (
        eligible[eligible.template_hash.isin(template_keys)]
        .groupby("split")
        .agg(posts=("post_id", "size"), creators=("creator_id", "nunique"))
        .reset_index()
        .to_dict("records")
    )
    false_positive = predictions.predicted_category.eq("nutrition") & predictions.true_category.ne(
        "nutrition"
    )
    fp_breakdown = (
        predictions[false_positive]
        .groupby("true_category")
        .size()
        .sort_values(ascending=False)
        .rename("false_positives")
        .reset_index()
    )
    correctness = (
        predictions.groupby(["data_provenance", "correctness"]).size().rename("posts").reset_index()
    )
    involved = predictions[
        predictions.true_category.eq("nutrition") | predictions.predicted_category.eq("nutrition")
    ].copy()
    involved["nutrition_status"] = np.select(
        [
            involved.true_category.eq("nutrition") & involved.predicted_category.eq("nutrition"),
            involved.predicted_category.eq("nutrition"),
        ],
        ["true_positive", "false_positive"],
        default="false_negative",
    )
    nutrition_provenance = (
        involved.groupby(["data_provenance", "nutrition_status"])
        .size()
        .rename("posts")
        .reset_index()
    )
    blind, companion = review_sample(predictions, train, seed)
    cleaning = metadata["preparation_config"]["cleaning"]
    feature_spec = {
        key: value
        for key, value in tuned["selected_settings"].items()
        if key not in {"C", "class_weight", "max_iter"}
    }
    fingerprints = {
        "dataset_sha256": metadata["dataset_hash"],
        "split_sha256": metadata["split_hash"],
        "saved_audit_sha256": metadata["audit_hash"],
        "cleaning_config_fingerprint": digest(cleaning),
        "preprocessing_implementation_sha256": file_hash(
            REPO / "backend/app/ml/training/category_classification/text.py"
        ),
        "feature_specification_fingerprint": digest(feature_spec),
        "original_taxonomy_fingerprint": taxonomy["original_taxonomy_fingerprint"],
        "candidate_taxonomy_fingerprint": taxonomy["candidate_taxonomy_fingerprint"],
        "mapping_file_sha256": file_hash(mapping_file),
        "audit_implementation_sha256": file_hash(Path(__file__)),
        "diagnostics_implementation_sha256": file_hash(Path(__file__).with_name("category_diagnostics.py")),
    }
    same_features = {
        k: v
        for k, v in baseline["selected_settings"].items()
        if k not in {"C", "class_weight", "max_iter"}
    } == feature_spec
    groups = (
        eligible.groupby(["split", "group_id"])
        .creator_id.nunique()
        .groupby(level=0)
        .value_counts()
        .rename("group_count")
        .reset_index()
    )
    groups.columns = ["split", "creators_per_group", "group_count"]
    precision, recall, f1, _ = precision_recall_fscore_support(
        predictions.true_category,
        predictions.predicted_category,
        labels=["nutrition"],
        zero_division=0,
    )
    nutrition.update(
        {
            "precision": float(precision[0]),
            "recall": float(recall[0]),
            "f1": float(f1[0]),
            "false_positives_by_true_category": fp_breakdown.to_dict("records"),
            "correctness_by_provenance": correctness.to_dict("records"),
            "nutrition_status_by_provenance": nutrition_provenance.to_dict("records"),
            "accuracy_by_provenance": predictions.groupby("data_provenance")
            .agg(
                posts=("post_id", "size"),
                correct=("correctness", "sum"),
                accuracy=("correctness", "mean"),
            )
            .reset_index()
            .to_dict("records"),
        }
    )
    analysis_id = (
        datetime.now(UTC).strftime("%Y-%m-%d_%H%M%S") + "_step01_audit_" + uuid.uuid4().hex[:8]
    )
    destination = output_root / analysis_id
    private_directory(destination)
    write_json(destination / "config.json", {
        "dataset_dir": str(dataset_dir), "baseline_run": str(baseline_run),
        "tuned_run": str(tuned_run), "mapping_file": str(mapping_file),
        "prior_review": str(prior_review) if prior_review else None,
        "seed": seed, "sample_per_review_stratum": 2, "sample_per_nutrition_status": 12,
    })
    audit = {
        "analysis_id": analysis_id,
        "analysis_type": "data_evaluation_audit",
        "method_id": METHOD,
        "trained": False,
        "test_evaluated": False,
        "splits_regenerated": False,
        "evaluation_split": "Development",
        "original_taxonomy_id": mapping["original_taxonomy_id"],
        "taxonomy_id_assignment": "retrospectively named from verified 23-label vocabulary; original runs did not record a taxonomy ID",
        "fingerprints": fingerprints,
        "cleaning_configuration": cleaning,
        "feature_specification": feature_spec,
        "baseline_run": baseline,
        "tuned_run": tuned,
        "same_dataset_split_cleaning_and_feature_spec": same_features,
        "split_counts": saved_audit["splits"],
        "per_category_counts": per_category.to_dict("records"),
        "record_provenance": provenance_counts.to_dict("records"),
        "label_provenance": label_provenance.to_dict("records"),
        "overlap_counts": overlaps,
        "reported_template_overlap": saved_audit["template_overlap_groups"],
        "verified_template_overlap": len(template_keys),
        "template_affected": template_affected,
        "group_size_distribution": groups.to_dict("records"),
        "source_reconciliation": source_check,
        "nutrition": nutrition,
        "blind_review_rows": len(blind),
        "sample_seed": seed,
        "sample_protocol": "up to 2 per true category x record provenance x correct/error stratum; hash(seed, post_id) order; not a representative evaluation set; no human labels filled",
        "score_status": "provisional Development results: substantial template overlap and unknown label quality",
        "runtime_environment": provenance(),
    }
    per_category.to_csv(destination / "per_category_split_counts.csv", index=False)
    provenance_counts.to_csv(destination / "provenance_breakdown.csv", index=False)
    label_provenance.to_csv(destination / "label_provenance_breakdown.csv", index=False)
    fp_breakdown.to_csv(destination / "nutrition_error_breakdown.csv", index=False)
    diagnostics.to_csv(destination / "nutrition_diagnostics.csv", index=False)
    coefficients.to_csv(destination / "nutrition_coefficients.csv", index=False)
    zeros.to_csv(destination / "zero_feature_counts.csv", index=False)
    nutrition_provenance.to_csv(destination / "nutrition_provenance_breakdown.csv", index=False)
    correctness.to_csv(destination / "development_correctness_by_provenance.csv", index=False)
    blind.to_csv(destination / "label_review_sample.csv", index=False)
    companion.to_csv(destination / "label_review_model_predictions.csv", index=False)
    mapped_predictions.to_parquet(destination / "taxonomy_rescore_predictions.parquet", index=False)
    write_json(destination / "taxonomy_rescore.json", taxonomy)
    write_json(destination / "original_artifact_inventory.json", before)
    after = artifact_inventory(inputs)
    if after != before:
        raise ValueError("Original evidence changed during audit; do not trust this analysis")
    audit["original_artifacts_unchanged"] = True
    audit["original_artifact_count"] = len(before)
    write_json(destination / "supplementary_audit.json", audit)
    (destination / "supplementary_audit.md").write_text(
        render_audit(audit, taxonomy, per_category, provenance_counts, fp_breakdown, groups),
        encoding="utf-8",
    )
    write_json(
        destination / "analysis_artifacts.json",
        {p.name: file_hash(p) for p in destination.iterdir() if p.is_file()},
    )
    return destination


def render_audit(
    audit: dict[str, Any],
    taxonomy: dict[str, Any],
    per_category: pd.DataFrame,
    provenance_counts: pd.DataFrame,
    errors: pd.DataFrame,
    groups: pd.DataFrame,
) -> str:
    """Readable aggregate findings; caption-bearing diagnostics stay in local CSVs."""
    nutrition = audit["nutrition"]
    correct = pd.DataFrame(nutrition["correctness_by_provenance"])
    provenance_totals = (
        provenance_counts.groupby(["split", "record_provenance"]).posts.sum().reset_index()
    )
    comparison = pd.DataFrame(
        [
            {
                "taxonomy": name,
                "categories": len(taxonomy[name]["category_order"]),
                "correct": taxonomy[name]["correct"],
                "incorrect": taxonomy[name]["incorrect"],
                "accuracy": taxonomy[name]["accuracy"],
                "macro_f1": taxonomy[name]["macro_f1"],
                "weighted_f1": taxonomy[name]["weighted_f1"],
            }
            for name in ["original", "merged"]
        ]
    )
    return f"""# Step 1 — data and evaluation audit

Analysis: `{audit["analysis_id"]}`. Source tuned run: `{audit["tuned_run"]["run_id"]}`.
No training, new splits, Test evaluation, database access or Train+Development refit.
All {audit["original_artifact_count"]} original dataset/baseline/tuned files are byte-for-byte unchanged.

## Confirmed evidence and fingerprints

```json
{json.dumps(audit["fingerprints"], indent=2)}
```

Baseline and tuned runs reference the same dataset/split, saved cleaner configuration
and feature specification: **{audit["same_dataset_split_cleaning_and_feature_spec"]}**.
Their stored artifact hashes and prediction-derived metrics reproduce. The taxonomy
IDs are retrospective explicit names, not metadata that existed in the original runs.
The preprocessing source hash identifies the current implementation that reproduced
the saved predictions; older dirty source bytes were not separately snapshotted.

## Category support (eligible rows)

{markdown_table(per_category)}

Creator/group counts are distinct within each row and not additive across categories.

## Record provenance

{markdown_table(provenance_totals)}

Full split/category/SYNTHETIC/PUBLIC_OBSERVABLE/unknown counts, including zeros, are in
`provenance_breakdown.csv`. Label provenance is separate and unknown throughout the
eligible dataset; see `label_provenance_breakdown.csv`. Public-observable records do
not establish human-reviewed category labels.

## Split isolation and template overlap

{markdown_table(pd.DataFrame([{"field": k, "shared_distinct_values": v} for k, v in audit["overlap_counts"].items()]))}

Exact-caption checks use saved case-sensitive NFC/whitespace/URL/mention cleaning,
not TF-IDF lowercasing. `identity_group` is the profile user ID. `group_id` denotes a
transitive connected creator component formed by known shared identity or same-label
exact-caption links before duplicate rows were removed. It is not a topic group or a
claim of statistical independence.

{markdown_table(groups)}

Train has 634 singleton components, one three-creator component and one 300-creator
component: 636 groups / 937 eligible creators. Development has 234 singleton groups.
The previous local review found zero user IDs joining different creators; shared exact
captions explain the multi-creator components in this snapshot.

`template_overlap_groups=1576` counts distinct template signatures present in BOTH
final eligible splits. Recomputed value: **{audit["verified_template_overlap"]}**.
Template signatures casefold cleaned captions, remove `#[\\w]+`, mask digit runs and
collapse whitespace. The signatures span 10,715 Train and 3,408 Development posts;
48.78% of Development captions share one with Train. This is a material template-leakage
risk. Exact duplicates are excluded/grouped, but templates were not used to group
the saved split. This heuristic is neither semantic deduplication nor full multilingual
hashtag handling: Python `\\w` can leave Devanagari combining-mark fragments.

## Source-count reconciliation

The prior saved, fingerprint-matched pool-only read-only verification is reused;
**no new database access** was needed. It found 35,102 category-labelled pool records,
35,102 with category AND topic, and zero category-only records. Category-only records
do not explain the earlier 34,807. The earlier source/role membership/query cannot be
reconstructed from retained historical evidence, so the precise cause remains unknown.
Evidence details and original query result are in the JSON's `source_reconciliation`.

## Nutrition diagnostics — existing selected model

- Actual positives: {nutrition["actual_positives"]}; predicted positives: {nutrition["predicted_positives"]}.
- TP: {nutrition["true_positives"]}; FP: {nutrition["false_positives"]}; FN: {nutrition["false_negatives"]}.
- Precision: {nutrition["precision"]:.6f}; recall: {nutrition["recall"]:.6f}; F1: {nutrition["f1"]:.6f}.
- Zero-feature Development captions: **{nutrition["zero_feature_captions"]}**.
- Saved probability names/order and numeric values match `model.classes_` and fresh
  frozen-model inference. Multinomial probabilities match softmax of class logits.

False positives by actual category:

{markdown_table(errors)}

All Development correct/error counts by record provenance:

{markdown_table(correct)}

Accuracy stratified by record provenance:

{markdown_table(pd.DataFrame(nutrition["accuracy_by_provenance"]))}

In this selected run, all 248 errors are on public-observable records: 221/469 correct
(47.12%) versus 6,517/6,517 synthetic records correct (100%). This confirmed source gap
is obscured by aggregate accuracy and is a stronger limitation than the headline score
suggests. Record provenance still does not certify source-label correctness.

Nutrition TP/FP/FN provenance is in `nutrition_provenance_breakdown.csv`.
`nutrition_diagnostics.csv` contains deterministic FP/FN/TP samples (up to 12 each),
original and processed text, named top-three probabilities/logits, recognised unigram
token counts/fractions, and additive contributions with intercepts. Recognised-token
fraction is occurrence-based, not unique-token coverage or semantic understanding.

Coverage by Nutrition outcome:

{markdown_table(pd.DataFrame(nutrition["coverage_summary"]))}

Leading positive Nutrition coefficients:

{markdown_table(pd.DataFrame(nutrition["leading_positive_coefficients"]))}

Nutrition intercept: **{nutrition["nutrition_intercept"]:.8f}**. Both positive and
negative leading coefficients are saved in `nutrition_coefficients.csv`. Each sample's
exact class logit is reconstructed as intercept + sum(TF-IDF * coefficient), with full
contribution sums and truncated top-feature lists. These describe **model contributions,
not causal explanations**. They do not prove that the true label is wrong or that
class weighting caused an error. Zero-feature counts by actual/predicted category,
including zero-count rows, are in `zero_feature_counts.csv`.

## Taxonomy sensitivity — separate result type

`analysis_type: taxonomy_rescore`; `retrained: false`. The original taxonomy remains
the default. Map food/nutrition to food_nutrition in truth and predictions only:

{markdown_table(comparison)}

Absorbed errors: **{taxonomy["errors_absorbed_by_mapping"]}**; same 6,986 Development posts.
This is not a better trained model. Macro-F1 across 23 and 22 categories has a different
denominator/task definition and must not be directly ranked as a model improvement.
Original and mapped labels are retained in `taxonomy_rescore_predictions.parquet`;
the separate `taxonomy_rescore.json` is not placed in trained-model leaderboards.

## Blind label-review sample

`label_review_sample.csv` has **{audit["blind_review_rows"]}** rows, up to two per true
category x provenance x correct/error stratum, selected by seed/post-ID hash (seed 42).
It covers common/rare categories and available provenance/outcome combinations; it is
not a population-representative accuracy sample. Original label/text are retained and
reviewer label, ambiguity, insufficient text, rationale and reviewer identity are blank.
Do not show reviewers `label_review_model_predictions.csv` until blind review is done.
This is model-blind, not source-label-blind; no human review or automatic relabelling
has been claimed or performed.

## Confirmed limitations, hypotheses and unavailable checks

**Confirmed:** creator/exact-text isolation holds, template signatures cross the split,
eligible data is predominantly synthetic, some Development categories have 1–3 posts,
and label provenance is unknown. Treat existing Development scores as **provisional**.
No zero-feature captions were found; empty feature vectors are not the explanation
for Nutrition false positives in this run.

**Hypotheses to test, not conclusions:** class balancing may favour rare labels;
overlapping food/health language, synthetic templates, sparse vocabulary coverage or
source-label ambiguity may contribute to Nutrition false positives. Contributions and
coverage describe model behavior but cannot establish the correct human label.

**Not established:** semantic duplicate isolation, unknown cross-profile identities,
human label correctness, historical source-count cause, multilingual subgroup benefits,
or final generalisation. No Test evidence was inspected.

**Proposed remedy, not applied:** preserve this version; if requested, create a separately
versioned template-disjoint grouping/sensitivity dataset, audit giant components and
rare-class coverage, and obtain independent human-reviewed labels. Do not silently
repair this split or use the review sample as unbiased evaluation data after tuning.

Steps 2–5 are documented in the follow-up protocol; none was run by this analysis.
"""
