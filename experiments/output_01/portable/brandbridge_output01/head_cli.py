"""Explicit Train/validation head audit, LR and MLP commands. No Test command."""

import argparse
import json
from pathlib import Path

import yaml

from .head_data import load_training_data
from .head_training import DEFAULT, run_heads


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("audit-inputs", "train-lr", "train-mlp"))
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--train-cache", type=Path, required=True)
    parser.add_argument("--validation-cache", type=Path, required=True)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--local-root", type=Path)
    parser.add_argument("--save-root", type=Path)
    parser.add_argument("--resume-run-id")
    parser.add_argument("--execute-full-run", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "audit-inputs":
        train, val, _, refs = load_training_data(
            args.package, args.train_cache, args.validation_cache
        )
        print(
            json.dumps(
                {
                    "rows": {"train": len(train["x"]), "validation": len(val["x"])},
                    "per_head_train": {
                        h: int(v.sum()) for h, v in train["eligible"].items()
                    },
                    "per_head_validation": {
                        h: int(v.sum()) for h, v in val["eligible"].items()
                    },
                    "references": refs,
                    "encoder_loaded": False,
                    "test_accessed": False,
                }
            )
        )
        return
    config = yaml.safe_load(args.config.read_text()) if args.config else DEFAULT
    result = run_heads(
        "lr" if args.command == "train-lr" else "mlp",
        args.package,
        args.train_cache,
        args.validation_cache,
        args.local_root,
        args.save_root,
        config,
        execute=args.execute_full_run,
        resume_run_id=args.resume_run_id,
    )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
