"""Explicit stage gates: ordinary actions never start full training or extraction."""

import argparse
import json
import math
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.encoder import (
    download_model,
)
from app.ml.training.category_classification.config import (
    file_hash,
    local_path,
    private_directory,
    provenance,
    write_json,
)
from app.ml.training.category_classification.data_contract import verified_captions

from .config import METHOD, REVISION, load_config
from .sampling import sample_triplets


def new_directory(config, purpose):
    directory = local_path(config.output_root) / (
        datetime.now(UTC).strftime("%Y-%m-%d_%H%M%S")
        + f"_{METHOD}_{purpose}_{uuid.uuid4().hex[:8]}"
    )
    private_directory(directory)
    write_json(directory / "config.json", config.model_dump())
    return directory


def archive_evidence(config):
    """Verify Method 02's actual saved manifest and pinned model/tokenizer identity."""
    archive = local_path(config.method02_archive)
    checks = {
        name: value
        for value, name in (
            line.split("  ", 1) for line in (archive / "CHECKSUMS.sha256").read_text().splitlines()
        )
    }

    def read(relative):
        path = (archive / relative).resolve()
        if not path.is_relative_to(archive.resolve()) or file_hash(path) != checks.get(relative):
            raise ValueError("Method 02 archive evidence checksum mismatch")
        return json.loads(path.read_text())

    manifest = read("archive_manifest.json")
    if (
        manifest["encoder_revision"] != REVISION
        or manifest["dataset_sha256"] != config.expected_dataset_hash
        or manifest["split_sha256"] != config.expected_split_hash
    ):
        raise ValueError("Archived Method 02 revision or dataset differs")
    base = str(Path(manifest["repository_copy"]) / manifest["runs"]["baseline"])
    run = read(base + "/manifest.json")
    if run["encoder"]["revision"] != REVISION or run["encoder"]["tokenizer_revision"] != REVISION:
        raise ValueError("Method 02 model/tokenizer revisions differ")
    return manifest, run, read(base + "/metrics.json")


def write_sampling(config, data, directory):
    started = time.perf_counter()
    triplets, outcomes, audit = sample_triplets(data[data.split.eq("Train")], config.seed, 0)
    audit.update(
        sampling_seconds=time.perf_counter() - started,
        dataset_hash=config.expected_dataset_hash,
        split_hash=config.expected_split_hash,
        serious_degeneracy_policy=f"valid_fraction < {config.minimum_valid_fraction} OR fewer than two represented categories/groups; never relax constraints",
    )
    audit["seriously_degenerate"] = (
        audit["valid_fraction"] < config.minimum_valid_fraction
        or outcomes.loc[outcomes.status.eq("valid"), "category"].nunique() < 2
        or audit["independent_groups_used"] < 3
    )
    triplets.to_parquet(directory / "triplets_epoch_000.parquet", index=False)
    outcomes.groupby(["category", "data_provenance", "status"]).agg(
        posts=("post_id", "size"), independent_groups=("group_id", "nunique")
    ).reset_index().to_csv(directory / "sampling_category_provenance_groups.csv", index=False)
    outcomes.to_parquet(directory / "anchor_outcomes.parquet", index=False)
    for fields, name in [
        (["category", "status"], "category"),
        (["data_provenance", "status"], "provenance"),
        (["group_id", "status"], "group"),
    ]:
        outcomes.groupby(fields).size().rename("anchors").reset_index().to_csv(
            directory / f"sampling_{name}.csv", index=False
        )
    for role in ["positive", "negative"]:
        triplets[f"{role}_id"].value_counts().rename_axis("post_id").rename("reuse_count").to_csv(
            directory / f"{role}_reuse.csv"
        )
    write_json(directory / "sampling_audit.json", audit)
    write_json(
        directory / "manifest.json",
        {
            "method_id": METHOD,
            "status": "sampling_complete",
            "test_access": False,
            "dataset_hash": config.expected_dataset_hash,
            "split_hash": config.expected_split_hash,
            **provenance(),
        },
    )
    return triplets, audit


def compare(config, directory):
    manifest, _, baseline = archive_evidence(config)
    current = json.loads((directory / "manifest.json").read_text())
    if current["method_id"] != METHOD or current["status"] != "complete":
        raise ValueError("Comparison needs a completed Method 04 classifier run")
    if (
        current["dataset_hash"] != config.expected_dataset_hash
        or current["split_hash"] != config.expected_split_hash
    ):
        raise ValueError("Comparison fingerprints differ")
    metrics = json.loads((directory / "metrics.json").read_text())
    from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.evaluation import (
        archive_references,
    )

    archived = archive_references(config, metrics["selected"]["category_order"])
    archived.to_csv(directory / "verified_prior_methods.csv", index=False)
    rows = []
    for name, values in [
        ("Method02 frozen E5, fixed LR", baseline),
        ("Method04 adapted E5, " + current["run_type"], metrics),
    ]:
        rows.append(
            {
                "method": name,
                **values["selected"],
                **{"nutrition_" + k: v for k, v in values["nutrition"].items()},
                "dataset_hash": config.expected_dataset_hash,
                "split_hash": config.expected_split_hash,
            }
        )
    for row in archived.loc[archived.approach.eq("Method01")].to_dict("records"):
        rows.append({"method": "Method01 " + row["candidate"], **row})
    pd.DataFrame(rows).to_csv(directory / "method_comparison.csv", index=False)
    (directory / "comparison.html").write_text(
        '<!doctype html><meta charset="utf-8"><h1>Development comparison</h1>'
        + pd.DataFrame(rows).to_html(index=False, escape=True)
        + "<p>Fixed LR settings: C=1, balanced. Independently tuned runs have additional selection effort. "
        "No campaign-retrieval claim. Synthetic labels, template overlap and rare-category support limit interpretation.</p>"
    )
    write_json(
        directory / "comparison_reference.json",
        {
            "method02_archive": manifest["archive_id"],
            "method01_references": "verified_prior_methods.csv; existing archive checksum and taxonomy verification reused",
            "method03_reference": "Unavailable at previously recorded local artifact location; not fabricated or rerun",
        },
    )
    return directory / "comparison.html"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=METHOD)
    parser.add_argument(
        "action",
        choices=[
            "inspect",
            "audit",
            "download",
            "smoke",
            "train",
            "resume",
            "encode",
            "baseline",
            "tune",
            "report",
            "compare",
            "predict",
        ],
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(
            "experiments/category_classification/configs/category_classification_method_04_FINE_TUNED_EMBEDDINGS.yaml"
        ),
    )
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--caption", action="append", default=[])
    parser.add_argument("--device", choices=["cpu", "cuda", "mps"])
    parser.add_argument("--allow-full-training", action="store_true")
    parser.add_argument("--allow-full-encoding", action="store_true")
    parser.add_argument("--allow-classifier-fit", action="store_true")
    args = parser.parse_args(argv)
    config = load_config(args.config)
    if args.action in {"train", "resume"} and not args.allow_full_training:
        raise ValueError(
            "Full metric training requires --allow-full-training; smoke/audit never implies permission"
        )
    if args.action == "encode" and not args.allow_full_encoding:
        raise ValueError("Full extraction requires --allow-full-encoding")
    if args.action in {"baseline", "tune"} and not args.allow_classifier_fit:
        raise ValueError("Classifier fitting requires --allow-classifier-fit")
    if args.action == "baseline" and (config.C != 1.0 or config.class_weight != "balanced"):
        raise ValueError("Controlled baseline requires C=1.0 and balanced classifier weights")
    if args.action == "download":
        print(download_model(config.encoder.model_copy(update={"local_files_only": False})))
        return 0
    if args.action == "predict":
        from .stages import load_bundle, predict_captions

        if not args.bundle or not args.caption:
            raise ValueError("predict needs --bundle and --caption")
        classifier, encoder, _ = load_bundle(args.bundle, args.device)
        print(
            json.dumps(
                predict_captions(classifier, encoder, args.caption), ensure_ascii=False, indent=2
            )
        )
        return 0
    data, metadata, saved_audit = verified_captions(
        local_path(config.dataset_dir), config.expected_dataset_hash, config.expected_split_hash
    )
    if data.groupby("split").size().to_dict() != {"Train": 26708, "Development": 6986}:
        raise ValueError("Expected exact original Train/Development counts")
    archive, _, _ = archive_evidence(config)
    if archive["labels"] != saved_audit["category_vocabulary"]:
        raise ValueError("Archived Method 02 taxonomy differs from immutable dataset")
    if args.action == "inspect":
        print(
            json.dumps(
                {
                    "counts": saved_audit["splits"],
                    "dataset_hash": metadata["dataset_hash"],
                    "split_hash": metadata["split_hash"],
                    "model_tokenizer_revision": REVISION,
                    "full_execution": False,
                },
                indent=2,
            )
        )
    elif args.action in {"audit", "smoke", "train", "resume"}:
        directory = args.run_dir if args.action == "resume" else new_directory(config, args.action)
        if directory is None or (args.action == "resume" and not args.checkpoint):
            raise ValueError("resume requires original --run-dir and --checkpoint")
        if args.action == "resume":
            # Read and reconstruct without overwriting previous audit/manifests.
            triplets = pd.read_parquet(directory / "triplets_epoch_000.parquet")
            audit = json.loads((directory / "sampling_audit.json").read_text())
            regenerated, _, regenerated_audit = sample_triplets(
                data[data.split.eq("Train")], config.seed, 0
            )
            pd.testing.assert_frame_equal(triplets, regenerated)
            if audit["manifest_identity"] != regenerated_audit["manifest_identity"]:
                raise ValueError("Resume triplet identity differs")
        else:
            triplets, audit = write_sampling(config, data, directory)
        print(json.dumps({"output": str(directory), **audit}, indent=2), flush=True)
        if args.action != "audit":
            if audit["seriously_degenerate"]:
                raise ValueError(
                    "Seriously degenerate sampling; inspect audit rather than weaken constraints"
                )
            from .training import metric_train

            metric_train(
                config,
                data[data.split.eq("Train")],
                triplets,
                audit,
                directory,
                smoke=args.action == "smoke",
                checkpoint=args.checkpoint,
            )
        print("Output:", directory)
        print(
            "Planned full updates:",
            math.ceil(audit["valid_triplets"] / (config.microbatch * config.accumulation)),
        )
    elif args.action in {"encode", "baseline", "tune"}:
        from .stages import classify, encode

        if not args.run_dir:
            raise ValueError("Provide the completed encoder --run-dir")
        if args.action == "encode":
            print(encode(config, data, args.run_dir))
        else:
            if not args.cache:
                raise ValueError("Provide adapted --cache")
            directory = new_directory(config, args.action)
            classify(
                config,
                data,
                saved_audit,
                args.cache,
                args.run_dir,
                directory,
                tune=args.action == "tune",
            )
            print(compare(config, directory))
    else:
        if not args.run_dir:
            raise ValueError("Provide classifier --run-dir")
        print(
            compare(config, args.run_dir)
            if args.action == "compare"
            else args.run_dir / "report.html"
        )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, FileNotFoundError, ImportError) as error:
        print(f"Method 04: {error}", file=sys.stderr)
        raise SystemExit(1) from error
