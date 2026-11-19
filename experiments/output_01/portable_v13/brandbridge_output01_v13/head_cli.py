"""Explicit v1.1 audit/fitting/comparison commands. Internal Test is absent."""

import argparse
import copy
import json
from pathlib import Path

import yaml

from .comparison import compare
from .head_data import load_training_data
from .head_training import DEFAULT, run_heads


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "command",
        choices=("audit-inputs", "train-lr", "train-mlp", "compare-validation"),
    )
    p.add_argument("--package", type=Path, required=True)
    p.add_argument("--train-cache", type=Path, required=True)
    p.add_argument("--validation-cache", type=Path, required=True)
    p.add_argument("--config", type=Path)
    p.add_argument("--local-root", type=Path)
    p.add_argument("--save-root", type=Path)
    p.add_argument("--resume-run-id")
    p.add_argument("--run-id")
    p.add_argument("--execute-full-run", action="store_true")
    for role in ("old-lr", "old-mlp", "new-lr", "new-mlp"):
        p.add_argument("--" + role, type=Path)
    a = p.parse_args(argv)
    config = (
        yaml.safe_load(a.config.read_text()) if a.config else copy.deepcopy(DEFAULT)
    )
    if a.command == "audit-inputs":
        train, val, _, refs = load_training_data(
            a.package, a.train_cache, a.validation_cache
        )
        result = {
            "rows": {d["split"]: len(d["x"]) for d in (train, val)},
            "per_head": {
                d["split"]: {h: int(v.sum()) for h, v in d["eligible"].items()}
                for d in (train, val)
            },
            "references": refs,
            "test_accessed": False,
            "encoder_loaded": False,
        }
    elif a.command == "compare-validation":
        runs = {
            role: getattr(a, role)
            for role in ("old_lr", "old_mlp", "new_lr", "new_mlp")
        }
        if any(v is None for v in runs.values()) or a.save_root is None:
            raise ValueError("four exact runs and explicit save root required")
        root = compare(
            a.package,
            a.train_cache,
            a.validation_cache,
            runs,
            a.save_root,
            device=config["device"],
        )
        result = {
            "comparison": str(root),
            "selected_bundle": str(root / "selected_v11_bundle"),
            "test_accessed": False,
        }
    else:
        result = run_heads(
            "lr" if a.command == "train-lr" else "mlp",
            a.package,
            a.train_cache,
            a.validation_cache,
            a.local_root,
            a.save_root,
            config,
            execute=a.execute_full_run,
            resume_run_id=a.resume_run_id,
            new_run_id=a.run_id,
        )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
