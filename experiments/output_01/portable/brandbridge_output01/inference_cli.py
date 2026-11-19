"""Explicit portable packaging, model staging and exploratory prediction commands."""

import argparse
import json
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    package = sub.add_parser("package-inference")
    for name in ("selected-bundle", "training-package", "output-root"):
        package.add_argument("--" + name, type=Path, required=True)
    stage = sub.add_parser("stage-encoder")
    for name in ("bundle", "output-root"):
        stage.add_argument("--" + name, type=Path, required=True)
    stage.add_argument("--source-root", type=Path)
    stage.add_argument("--allow-download", action="store_true")
    predict = sub.add_parser("predict-batch")
    for name in ("bundle", "encoder-root", "input-jsonl", "output-root"):
        predict.add_argument("--" + name, type=Path, required=True)
    predict.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    predict.add_argument("--batch-size", type=int, default=64)
    predict.add_argument("--execute-inference", action="store_true")
    a = parser.parse_args(argv)
    if a.command == "package-inference":
        from .inference_bundle import package_bundle

        result = package_bundle(a.selected_bundle, a.training_package, a.output_root)
    elif a.command == "stage-encoder":
        from .inference_bundle import stage_encoder

        result = stage_encoder(
            a.bundle,
            a.output_root,
            source_root=a.source_root,
            allow_download=a.allow_download,
        )
    else:
        if not a.execute_inference:
            raise ValueError(
                "explicit --execute-inference required; no records/model opened"
            )
        from .inference_runtime import load_bundle, predict_batch
        from .inference_schema import write_outputs

        records = []
        with a.input_jsonl.open() as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    records.append(
                        None
                    )  # One invalid-input output, never silently discarded.
        loaded = load_bundle(
            a.bundle,
            encoder_root=a.encoder_root,
            device=a.device,
            batch_size=a.batch_size,
        )
        rows = predict_batch(loaded, records)
        result = write_outputs(
            rows,
            a.output_root / rows[0].prediction_run_id
            if rows
            else a.output_root / "empty_prediction_batch",
        )
    print(
        json.dumps(
            {
                "command": a.command,
                "directory": str(result),
                "database_used": False,
                "model_fitted": False,
            }
        )
    )


if __name__ == "__main__":
    main()
