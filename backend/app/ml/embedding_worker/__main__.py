"""Run from backend: python -m app.ml.embedding_worker --help."""

import argparse
import json
from pathlib import Path

import sqlalchemy as sa

from app.database.session import SessionLocal, engine
from app.ml.embedding_worker.sources import read_sources
from app.models.text_embedding import EmbeddingConfiguration, EmbeddingRun


def positive(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("Must be a positive integer")
    return number


def main():
    parser = argparse.ArgumentParser(
        description="Local text embeddings; existing creator IDs are reused"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    preview = commands.add_parser("preview", help="Read-only source counts; no model download")
    run = commands.add_parser("run", help="Generate/resume vectors in the configured database")
    for child in (preview, run):
        child.add_argument(
            "--types", nargs="+", choices=["caption", "bio"], default=["caption", "bio"]
        )
        child.add_argument("--include-synthetic", action="store_true")
        child.add_argument("--limit", type=positive)
    run.add_argument("--model", choices=["bge", "e5", "qwen", "all"], required=True)
    run.add_argument("--operator", required=True, help="Name saved in the database audit")
    run.add_argument(
        "--revision", default="main", help="HF revision; resolves to an immutable commit"
    )
    run.add_argument("--qwen-dimensions", type=positive, default=1024)
    run.add_argument("--chunk-tokens", type=positive, default=480)
    run.add_argument("--batch-size", type=positive, default=2)
    run.add_argument("--device", choices=["cpu", "mps", "cuda"], default="cpu")
    run.add_argument("--offline", action="store_true")
    run.add_argument("--report-dir", type=Path, default=Path("embedding_outputs/runs"))
    commands.add_parser("status", help="Read-only configurations and recent run audits")
    args = parser.parse_args()
    if args.command == "preview":
        with SessionLocal() as session:
            sources, counts = read_sources(
                session,
                kinds=list(dict.fromkeys(args.types)),
                include_synthetic=args.include_synthetic,
                limit=args.limit,
            )
        print(json.dumps(dict(selected=len(sources), coverage=counts), indent=2))
    elif args.command == "status":
        with SessionLocal() as session:
            configs = session.scalars(
                sa.select(EmbeddingConfiguration).order_by(EmbeddingConfiguration.created_at.desc())
            ).all()
            runs = session.scalars(
                sa.select(EmbeddingRun).order_by(EmbeddingRun.started_at.desc()).limit(20)
            ).all()
            print(
                json.dumps(
                    dict(
                        configurations=[
                            dict(
                                id=str(c.id),
                                model=c.model_key,
                                dimensions=c.dimensions,
                                revision=c.revision,
                                settings=c.settings,
                            )
                            for c in configs
                        ],
                        runs=[
                            dict(
                                id=str(r.id),
                                configuration_id=str(r.configuration_id),
                                operator=r.operator,
                                status=r.status,
                                counts=r.counts,
                                started_at=str(r.started_at),
                                error=r.error,
                            )
                            for r in runs
                        ],
                    ),
                    indent=2,
                )
            )
    else:
        if not args.operator.strip() or len(args.operator.strip()) > 160:
            parser.error("--operator must contain 1 to 160 nonblank characters")
        if args.model == "all" and args.revision != "main":
            parser.error("An immutable revision belongs to one model; run each model separately")
        from app.ml.embedding_models.registry import load_model
        from app.ml.embedding_worker.worker import release_model, run_model

        failed = False
        for key in ["bge", "e5", "qwen"] if args.model == "all" else [args.model]:
            print(f"Loading {key}; first run may download model weights.", flush=True)
            encoder = load_model(
                key,
                revision=args.revision,
                dimensions=args.qwen_dimensions if key == "qwen" else None,
                device=args.device,
                offline=args.offline,
                chunk_tokens=args.chunk_tokens,
            )
            try:
                report = run_model(
                    engine,
                    SessionLocal,
                    encoder,
                    operator=args.operator,
                    report_root=args.report_dir,
                    batch_size=args.batch_size,
                    kinds=list(dict.fromkeys(args.types)),
                    include_synthetic=args.include_synthetic,
                    limit=args.limit,
                )
                failed |= report["status"] != "COMPLETED"
            finally:
                release_model(encoder)
        if failed:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
