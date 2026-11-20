"""Explicit local READ ONLY coverage, source agreement and private review exports."""

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

import sqlalchemy as sa
from app.core.output01_shadow_config import dev_url
from app.services.output01_shadow import load_policy
from app.services.output02_03_audit import audit
from sqlalchemy.orm import Session


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--database-url", required=True)
    args = p.parse_args()
    os.umask(0o077)
    engine = sa.create_engine(dev_url(args.database_url), hide_parameters=True)
    try:
        with engine.connect() as c:
            c.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
            )
            if c.scalar(sa.text("SHOW transaction_read_only")) != "on":
                raise RuntimeError("READ ONLY required")
            with Session(c, expire_on_commit=False) as db:
                root = (
                    ROOT
                    / ".local/output02_03/reports"
                    / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
                )
                result = audit(db, load_policy(), root)
                print(
                    json.dumps(
                        {
                            "passed": result["passed"],
                            "path": str(root),
                            "counts": {
                                o: {
                                    "eligible": v["eligible"],
                                    "covered": v["covered"],
                                    "statuses": v["status_counts"],
                                }
                                for o, v in result["outputs"].items()
                            },
                        },
                        indent=2,
                    )
                )
                if not result["passed"]:
                    raise SystemExit(1)
            c.rollback()
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 — CLI boundary must redact private validation inputs.
        # Validation exceptions may contain private input values. Log only the type.
        print(json.dumps({"passed": False, "error_type": type(exc).__name__}))
        raise SystemExit(1) from None
