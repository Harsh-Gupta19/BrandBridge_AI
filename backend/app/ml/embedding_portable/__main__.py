"""Portable embedding commands; infer never imports the database session."""

import argparse
from pathlib import Path


def positive(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("Must be positive")
    return number


def main():
    parser = argparse.ArgumentParser(
        description="Export locally, infer locally/remotely, import locally"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export")
    export.add_argument("--output", type=Path, required=True)
    export.add_argument(
        "--types", nargs="+", choices=["caption", "bio"], default=["caption", "bio"]
    )
    export.add_argument("--include-synthetic", action="store_true")
    export.add_argument("--limit", type=positive)
    infer = commands.add_parser("infer")
    infer.add_argument("--bundle", type=Path, required=True)
    infer.add_argument("--output", type=Path, required=True)
    infer.add_argument("--model", choices=["bge", "e5", "qwen"], required=True)
    infer.add_argument("--revision", required=True)
    infer.add_argument("--device", choices=["cpu", "mps", "cuda"], default="cpu")
    infer.add_argument("--dimensions", type=positive)
    infer.add_argument("--chunk-tokens", type=positive, default=480)
    infer.add_argument("--batch-size", type=positive, default=2)
    infer.add_argument("--offline", action="store_true")
    importer = commands.add_parser("import")
    importer.add_argument("--bundle", type=Path, required=True)
    importer.add_argument("--results", type=Path, required=True)
    importer.add_argument("--operator", required=True)
    importer.add_argument(
        "--commit", action="store_true", help="Default is a rollback-only validation"
    )
    args = parser.parse_args()
    if args.command == "infer":
        from app.ml.embedding_portable.inference import infer as run_inference

        run_inference(
            args.bundle,
            args.output,
            model=args.model,
            revision=args.revision,
            device=args.device,
            dimensions=args.dimensions,
            chunk_tokens=args.chunk_tokens,
            batch_size=args.batch_size,
            offline=args.offline,
        )
    else:
        from app.database.session import SessionLocal, engine
        from app.ml.embedding_portable.database import export_sources, import_results

        if args.command == "export":
            export_sources(
                SessionLocal,
                args.output,
                kinds=list(dict.fromkeys(args.types)),
                include_synthetic=args.include_synthetic,
                limit=args.limit,
            )
        else:
            import_results(
                engine,
                SessionLocal,
                args.bundle,
                args.results,
                operator=args.operator,
                commit=args.commit,
            )


if __name__ == "__main__":
    main()
