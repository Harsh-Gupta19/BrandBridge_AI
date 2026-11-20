"""Thin CPU commands: audit, Train/Validation experiment and offline prediction."""

import argparse
import json
from pathlib import Path

from .config import load_config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ["run", "audit"]:
        p = sub.add_parser(name)
        p.add_argument("--config", type=Path, required=True)
    p = sub.add_parser("predict")
    p.add_argument("--bundle", type=Path, required=True)
    p.add_argument(
        "--input",
        type=Path,
        required=True,
        help="JSONL with post_id, creator_id, caption, optional hashtags",
    )
    p.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command in ("run", "audit"):
        from .workflow import run

        print(run(load_config(args.config), audit_only=args.command == "audit"))
    else:
        from .artifacts import export_predictions
        from .config import ROOT
        from .inference import load_bundle

        target = args.output.resolve()
        if not target.is_relative_to(ROOT / ".local/output_03") or target.exists():
            raise ValueError("Use a new output directory under .local/output_03")
        with args.input.open() as f:
            records = [json.loads(line) for line in f if line.strip()]
        predictions = load_bundle(args.bundle).predict_batch(records)
        export_predictions(target, predictions)
        print(
            json.dumps(
                {
                    "rows": len(predictions),
                    "output": str(target),
                    "database_required": False,
                }
            )
        )
