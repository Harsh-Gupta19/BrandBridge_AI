"""Offline category experiment CLI. Run from the repository; no application imports."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

import yaml

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def main() -> int:
    from app.ml.training.category_classification.category_classification_method_01_TF_IDF.model import (
        candidates,
    )
    from app.ml.training.category_classification.config import load_config, local_path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "inspect",
            "audit",
            "prepare",
            "reuse",
            "baseline",
            "tune",
            "predict",
            "download",
            "token-audit",
            "smoke",
            "encode",
            "resume",
            "report",
            "compare",
            "plan",
            "train",
            "evaluate",
        ],
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(
            "experiments/category_classification/configs/category_classification_method_01_TF_IDF.yaml"
        ),
    )
    parser.add_argument(
        "--prompt-password",
        action="store_true",
        help="Private prompt; never stored in configuration",
    )
    parser.add_argument("--artifact", type=Path, help="Trusted local pipeline.joblib only")
    parser.add_argument("--bundle", type=Path, help="Method 02 trusted inference bundle manifest")
    parser.add_argument("--cache", type=Path, help="Explicit completed Method 02 embedding cache")
    parser.add_argument("--run-dir", type=Path, help="Completed run for report/compare")
    parser.add_argument("--caption-file", type=Path, help="Method 02 JSON list of new captions")
    parser.add_argument(
        "--caption",
        action="append",
        default=[],
        help="Caption to classify; repeat for multiple",
    )
    parser.add_argument(
        "--checkpoint",
        type=Path,
        help="Method 03 trusted resumable checkpoint directory",
    )
    parser.add_argument(
        "--benchmark",
        type=Path,
        help="Completed Method 03 benchmark.json for estimates",
    )
    parser.add_argument(
        "--device",
        choices=["auto", "cpu", "mps", "cuda"],
        help="Explicit Method 03 device selection",
    )
    parser.add_argument(
        "--allow-full-training",
        action="store_true",
        help="Explicitly launch future Method 03 baseline/resume/search; never implied by inspect/smoke",
    )
    args = parser.parse_args()
    try:
        raw = yaml.safe_load(args.config.read_text(encoding="utf-8"))
        if raw.get("method_id") == "category_classification_method_03_TRANSFORMER_FINE_TUNING":
            from app.ml.training.category_classification.category_classification_method_03_TRANSFORMER_FINE_TUNING.cli import (
                dispatch,
            )

            return dispatch(args)
        if raw.get("method_id") == "category_classification_method_02_FROZEN_EMBEDDINGS":
            from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.cli import (
                dispatch,
            )

            return dispatch(args)
        config = load_config(args.config)
        if args.action == "inspect":
            print(
                "No database access. Baseline candidates:",
                len(candidates(config, tune=False)),
            )
            grid = candidates(config, tune=True)
            print("Planned tuning candidates:", len(grid))
            print(json.dumps(grid, indent=2))
            print("Dataset:", local_path(config.dataset_dir))
            print("Output root:", local_path(config.output_root))
        elif args.action in {"audit", "prepare"}:
            from app.ml.training.category_classification.dataset import (
                prepare_frame,
                save_dataset,
            )
            from app.repositories.category_dataset_repo import read_frozen_pool

            if args.action == "prepare" and local_path(config.dataset_dir).exists():
                raise ValueError(
                    "Dataset already exists; use reuse/baseline/tune or explicitly choose a new version"
                )
            if args.prompt_password:
                os.environ[config.source.password_env] = getpass.getpass(
                    "Frozen trainer password: "
                )
            frame, source = read_frozen_pool(config.source)
            if args.action == "audit":
                _, audit = prepare_frame(frame, config)
                # Audit prints aggregates only; neither captions nor credentials.
                print(json.dumps({"source": source, "audit": audit}, indent=2))
            else:
                result = save_dataset(frame, local_path(config.dataset_dir), config, source)
                print("Saved dataset:", local_path(config.dataset_dir))
                print("Fingerprints:", result["dataset_hash"], result["split_hash"])
        elif args.action == "reuse":
            from app.ml.training.category_classification.dataset import load_dataset

            _, metadata, audit = load_dataset(local_path(config.dataset_dir))
            print(
                json.dumps(
                    {
                        "dataset_hash": metadata["dataset_hash"],
                        "split_hash": metadata["split_hash"],
                        "splits": audit["splits"],
                    },
                    indent=2,
                )
            )
        elif args.action in {"baseline", "tune"}:
            from app.ml.training.category_classification.runner import run_experiment

            run_experiment(config, tune=args.action == "tune", command=[sys.executable, *sys.argv])
        else:
            from app.ml.inference.category_classification import (
                load_artifact,
                predict_captions,
            )

            if args.artifact is None or not args.caption:
                raise ValueError(
                    "predict needs --artifact (trusted only) and at least one --caption"
                )
            print(
                json.dumps(
                    predict_captions(load_artifact(args.artifact), args.caption),
                    indent=2,
                    ensure_ascii=False,
                )
            )
    except (ValueError, FileNotFoundError, ImportError) as error:
        print(f"Category experiment: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
