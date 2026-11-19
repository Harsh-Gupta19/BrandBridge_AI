"""Prepare, validate and combine direct-Codex caption batches without an LLM API."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "init",
            "export-pool",
            "prepare",
            "complete",
            "status",
            "merge",
            "refresh",
            "publish-review",
            "checkpoint",
        ],
    )
    parser.add_argument(
        "--root", type=Path, required=True, help="Explicit private output directory"
    )
    parser.add_argument("--legacy-dir", type=Path)
    parser.add_argument("--calibration", action="store_true")
    parser.add_argument(
        "--size", type=int, help="Prepare default: 100; checkpoint next batch: 500"
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--batch-id")
    parser.add_argument("--annotations", type=Path)
    parser.add_argument("--quality-review", type=Path)
    args = parser.parse_args()
    from app.ml.training.caption_annotation import workspace

    try:
        if args.action == "init":
            result = workspace.init_workspace(args.root, legacy_dir=args.legacy_dir)
        elif args.action == "export-pool":
            from app.repositories.caption_annotation_repo import read_pool_from_docker

            records, metadata = read_pool_from_docker()
            result = workspace.register_snapshot(args.root, records, metadata)
        elif args.action == "prepare":
            result = workspace.prepare_batch(
                args.root,
                size=100 if args.size is None else args.size,
                calibration=args.calibration,
                seed=args.seed,
            )
        elif args.action == "complete":
            if not args.batch_id or not args.annotations:
                parser.error("complete requires --batch-id and --annotations")
            result = workspace.complete_batch(
                args.root, args.batch_id, args.annotations
            )
        elif args.action in {"merge", "refresh"}:
            result = workspace.merge(args.root, rolling=args.action == "refresh")
        elif args.action == "publish-review":
            from app.ml.training.caption_annotation.reporting import publish_review

            if not args.batch_id or not args.quality_review:
                parser.error("publish-review requires --batch-id and --quality-review")
            result = publish_review(args.root, args.batch_id, args.quality_review)
        elif args.action == "checkpoint":
            from app.ml.training.caption_annotation.execution import finish_checkpoint

            if not args.batch_id or not args.annotations or not args.quality_review:
                parser.error(
                    "checkpoint requires --batch-id, --annotations and --quality-review"
                )
            result = finish_checkpoint(
                args.root,
                args.batch_id,
                args.annotations,
                args.quality_review,
                next_size=500 if args.size is None else args.size,
                seed=args.seed,
            )
        else:
            result = workspace.status(args.root)
    except (ValueError, OSError) as error:
        parser.exit(2, f"Caption workflow stopped: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
