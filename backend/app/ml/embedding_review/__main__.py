"""Separate analysis CLI; generation remains in embedding_worker."""

import argparse
import json
from pathlib import Path
from uuid import UUID

from app.ml.embedding_models.base import DEFAULT_INSTRUCTION
from app.ml.embedding_worker.__main__ import positive
from app.ml.embedding_worker.reporting import write_json


def main():
    parser = argparse.ArgumentParser(description="Retrieve and review embedding evidence locally")
    commands = parser.add_subparsers(dest="command", required=True)
    search = commands.add_parser(
        "search", help="Use one or several configurations for the same query"
    )
    search.add_argument("--config", type=UUID, nargs="+", required=True)
    search.add_argument("--query", required=True)
    search.add_argument("--instruction", default=DEFAULT_INSTRUCTION)
    search.add_argument("--top-k", type=positive, default=10)
    search.add_argument("--unit", choices=["source", "creator"], default="source")
    search.add_argument("--device", choices=["cpu", "mps", "cuda"], default="cpu")
    search.add_argument("--offline", action="store_true")
    search.add_argument("--output", type=Path, required=True)
    metrics = commands.add_parser("metrics", help="Calculate metrics from saved human judgments")
    metrics.add_argument("--results", type=Path, required=True)
    metrics.add_argument("--judgments", type=Path, required=True)
    metrics.add_argument("--k", type=positive, default=10)
    metrics.add_argument(
        "--total-relevant",
        type=positive,
        help="Only supply a known exhaustive relevant count for this candidate universe",
    )
    metrics.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "search":
        if not args.query.strip():
            parser.error("--query must be nonempty")
        from app.database.session import SessionLocal
        from app.ml.embedding_review.reporting import export_review
        from app.ml.embedding_review.search import retrieve

        results = [
            retrieve(
                SessionLocal,
                config,
                args.query,
                instruction=args.instruction,
                top_k=args.top_k,
                device=args.device,
                offline=args.offline,
                unit=args.unit,
            )
            for config in dict.fromkeys(args.config)
        ]
        export_review(args.output, results)
        print(
            f"Open {args.output / 'review.html'}; results.json and results.csv are also available."
        )
    else:
        from app.ml.embedding_review.metrics import evaluate

        report = evaluate(
            json.loads(args.results.read_text(encoding="utf-8")),
            json.loads(args.judgments.read_text(encoding="utf-8")),
            k=args.k,
            total_relevant=args.total_relevant,
        )
        write_json(args.output, report)
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
