"""Run only explicitly configured disposable local PostgreSQL tests; no DB fallback."""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--database-url", required=True)
    p.add_argument("--with-output01", action="store_true")
    a = p.parse_args()
    from sqlalchemy.engine import make_url

    u = make_url(a.database_url)
    if (
        u.host not in ("127.0.0.1", "localhost")
        or u.port != 55439
        or u.database != "bb_output01_phase2_test"
        or u.username != "bb_output01_test"
    ):
        raise SystemExit(
            "Only the dedicated localhost:55439 disposable Phase2 database is allowed."
        )
    os.environ["OUTPUT01_STORAGE_TEST_DATABASE_URL"] = a.database_url
    os.environ["TEST_DATABASE_URL"] = a.database_url
    import pytest

    args = [
        "backend/tests/integration/test_content_analysis.py",
        "backend/tests/unit/test_content_aggregate.py",
        "backend/tests/integration/test_output01_storage.py",
        "backend/tests/integration/test_output01_shadow.py",
        "backend/tests/integration/test_output02_03_storage.py",
        "backend/tests/integration/test_output02_03_shadow.py",
        "backend/tests/unit/test_output02_03_runtime.py",
        "backend/tests/unit/test_output02_03_audit.py",
        "backend/tests/integration/test_migrations.py",
        "backend/tests/unit/test_migration_contract.py",
        "-q",
    ]
    if a.with_output01:
        args.extend(
            str(p.relative_to(ROOT))
            for p in sorted((ROOT / "backend/tests/unit").glob("test_output01_*.py"))
        )
    raise SystemExit(pytest.main(args))


if __name__ == "__main__":
    main()
