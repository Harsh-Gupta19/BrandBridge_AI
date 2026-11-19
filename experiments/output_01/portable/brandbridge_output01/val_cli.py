"""CPU-only saved Validation recovery, reporting, paired comparison and selection."""

import argparse
import json
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    recovery = sub.add_parser("recover-predictions")
    for name in ("run", "package", "validation-cache", "local-root", "output-root"):
        recovery.add_argument("--" + name, type=Path, required=True)
    report = sub.add_parser("report-validation")
    for name in ("predictions", "local-root", "output-root"):
        report.add_argument("--" + name, type=Path, required=True)
    compare = sub.add_parser("compare-validation")
    for name in ("left-report", "right-report", "local-root", "output-root"):
        compare.add_argument("--" + name, type=Path, required=True)
    freeze = sub.add_parser("freeze-selected")
    for name in ("comparison", "local-root", "output-root"):
        freeze.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "recover-predictions":
        from .val_predictions import recover_validation

        result = recover_validation(
            args.run,
            args.package,
            args.validation_cache,
            args.local_root,
            args.output_root,
        )
    elif args.command == "report-validation":
        from .val_reports import generate_report

        result = generate_report(args.predictions, args.local_root, args.output_root)
    elif args.command == "compare-validation":
        from .val_compare import compare_reports

        result = compare_reports(
            args.left_report, args.right_report, args.local_root, args.output_root
        )
    else:
        from .val_compare import freeze_selected

        result = freeze_selected(args.comparison, args.local_root, args.output_root)
    print(
        json.dumps(
            {"directory": str(result), "cpu_only": True, "test_evaluated": False}
        )
    )


if __name__ == "__main__":
    main()
