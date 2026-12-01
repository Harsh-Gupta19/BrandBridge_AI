"""HPC Topic 7 (C6): drift guards that run in CI on every push.

    python hpc/t7/check_drift.py            # exit 1 if any check fails

1. Exactly one Alembic head (two migrations descending from the same parent fork the schema;
   read from the migration scripts, no database needed).
2. No CRLF in files that must be byte-exact on every machine: Python, shell, SQL and the
   hash-pinned matching configs. A CRLF checkout (core.autocrlf=true on Windows) changes their
   bytes, so SHA-256 pins fail and bash breaks on $'\r'.
"""

from __future__ import annotations

import subprocess
import sys
from fnmatch import fnmatch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LF_ONLY = ("*.py", "*.sh", "*.sql", "backend/app/core/matching/config/*.yaml")


def alembic_heads() -> list[str]:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(ROOT / "backend" / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "backend" / "alembic"))
    return list(ScriptDirectory.from_config(config).get_heads())


def crlf_files() -> list[str]:
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files"], check=True, text=True,
                             capture_output=True).stdout.splitlines()
    bad = []
    for name in tracked:
        if any(fnmatch(name, p) or fnmatch(Path(name).name, p) for p in LF_ONLY):
            path = ROOT / name
            if path.is_file() and b"\r\n" in path.read_bytes():
                bad.append(name)
    return bad


def main() -> int:
    failed = False
    heads = alembic_heads()
    print(f"alembic heads: {len(heads)} {heads}")
    if len(heads) != 1:
        print("FAIL: the migrations have more than one head; merge them before release")
        failed = True
    bad = crlf_files()
    print(f"CRLF files among the LF-only patterns: {len(bad)}")
    for name in bad:
        print(f"FAIL: CRLF line endings in {name}")
    failed = failed or bool(bad)
    print("drift guards:", "FAILED" if failed else "passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
