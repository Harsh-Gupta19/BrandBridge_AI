"""Run from backend/: python -m app.ingestion DATA.zip --report-dir reports/run1."""

import argparse
import sys
from pathlib import Path

from app.ingestion.export_reader import PROVENANCES, read_export
from app.ingestion.reporting import write_report


def main():
    """Run validation by default; connect to PostgreSQL only with --commit."""
    parser = argparse.ArgumentParser(
        description="Bulk creator ingestion; defaults to offline dry-run"
    )
    parser.add_argument("archive", type=Path)
    parser.add_argument("--report-dir", type=Path, required=True)
    parser.add_argument(
        "--commit", action="store_true", help="Write to configured PostgreSQL after validation"
    )
    parser.add_argument("--uploaded-by", help="Uploader name; required for database imports")
    parser.add_argument("--provenance", choices=sorted(PROVENANCES), default="PUBLIC_OBSERVABLE")
    args = parser.parse_args()
    try:
        report = read_export(args.archive, args.provenance)
        report["uploaded_by"] = (args.uploaded_by or "").strip() or None
        write_report(report, args.report_dir)
        if report["errors"]:
            print(
                f"Validation failed: {len(report['errors'])} errors. "
                "Nothing imported. See report.json."
            )
            return 1
        if args.commit:
            from app.database.session import SessionLocal
            from app.services.ingestion_service import import_report

            with SessionLocal() as db:
                report = import_report(db, report)
            write_report(report, args.report_dir)
        print(f"{report['mode']}: {report['summary']}")
        print(f"Database written: {report['database_written']}; reports: {args.report_dir}")
        return 0
    except Exception as exc:
        print(f"Import failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
