"""Thin explicit-path CLI. Normal commands cannot read Test partitions/caches."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from experiments.output_01.portable_v13.brandbridge_output01_v13.val_io import seal

from .artifacts import code_bundle, load_bundle
from .cache import Cache
from .config import load_config
from .data import membership
from .inference import predict, prepare_inference
from .reporting import report
from .schema import write_outputs
from .workflow import audit, evaluate_test, train, unique


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "command",
        choices=[
            "audit",
            "train",
            "report",
            "predict",
            "evaluate-test",
            "extend-cache",
            "package-code",
            "prepare-upload",
        ],
    )
    p.add_argument("--config", required=True, type=Path)
    p.add_argument("--output", type=Path)
    p.add_argument("--bundle", type=Path)
    p.add_argument("--run", type=Path)
    p.add_argument("--inputs", type=Path)
    p.add_argument("--test-package", type=Path)
    p.add_argument("--test-cache", type=Path)
    p.add_argument("--execute-test", action="store_true")
    p.add_argument("--encoder-root", type=Path)
    p.add_argument("--encoder-reference", type=Path)
    p.add_argument("--allow-encoding", action="store_true")
    p.add_argument("--device", choices=["cpu", "cuda"], default="cuda")
    args = p.parse_args(argv)
    config = load_config(args.config)
    if args.command == "audit":
        result = audit(config)
        if args.output:
            root = unique(args.output, "audit")
            (root / "audit.json").write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))
        return 0
    if args.command == "prepare-upload":
        if not args.output:
            p.error("--output ZIP required")
        from .transfer import prepare_upload

        print(prepare_upload(config, args.output, Path(__file__).resolve().parents[3]))
        return 0
    if args.command == "train":
        print(train(config))
        return 0
    if args.command == "package-code":
        if not args.output:
            p.error("--output ZIP required")
        code_bundle(Path(__file__).resolve().parents[3], args.output)
        print(args.output)
        return 0
    if args.command == "report":
        if not args.run or not args.output:
            p.error("--run candidate directory and --output required")
        from experiments.output_01.portable_v13.brandbridge_output01_v13.val_io import (
            verified,
        )

        verified(args.run)
        root = unique(args.output, "report")
        report(root, json.loads((args.run / "metrics.json").read_text()))
        print(root)
        return 0
    if args.command == "evaluate-test":
        if not args.run or not args.test_package or not args.test_cache:
            p.error("Explicit --run, --test-package, --test-cache required")
        print(
            evaluate_test(
                config,
                args.run,
                args.test_package,
                args.test_cache,
                execute=args.execute_test,
            )
        )
        return 0
    if not args.inputs or not args.output:
        p.error("Explicit --inputs JSONL and --output required")
    member = membership(config["inputs"]["membership_csv"])
    if args.command == "predict":
        if not args.bundle:
            p.error("--bundle required")
        bundle, asset = load_bundle(args.bundle)
        from .config import portable_config

        if portable_config(config) != bundle["config"]:
            raise ValueError("Inference config differs from frozen bundle")
    else:
        asset = json.loads(Path(config["inputs"]["preprocessing_asset"]).read_text())
    with args.inputs.open() as f:
        records = prepare_inference(
            [json.loads(line) for line in f], asset, config, member
        )
    needs_cache = args.command == "extend-cache" or (
        bundle["variant"] != "tabular"
        and any(r["_rule"].class_id is None for r in records)
    )
    cache = (
        Cache(
            {s: config["inputs"][s + "_cache"] for s in ("train", "validation")}, config
        )
        if needs_cache
        else None
    )
    if args.command == "extend-cache":
        if not args.encoder_root or not args.encoder_reference:
            p.error("--encoder-root and --encoder-reference required")
        from .extension import extend

        print(
            extend(
                records,
                cache,
                args.encoder_root,
                args.encoder_reference,
                args.output,
                device=args.device,
                allow_encoding=args.allow_encoding,
            )
        )
        return 0
    root = unique(args.output, "prediction")
    output = predict(bundle, records, cache)
    write_outputs(output, root)
    seal(
        root,
        {
            "bundle": str(args.bundle),
            "normal_inference": "explicit non-Test input only",
        },
    )
    print(root)
    return 0
