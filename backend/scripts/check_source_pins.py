"""Check the pinned experiment sources (experiments/output_0x/...) against their SHA-256 pins.

    python -m scripts.check_source_pins            # from backend/; exit 1 on any mismatch

The content runtimes verify these pins before loading a model; the worker image runs this at
build time so a bad copy (e.g. CRLF line endings from a Windows checkout) fails the build, not
the first job. Pins come from app/ml/inference/output01_ac_selection.json ("source_code_sha256")
and output02_03_selection.json ("source_hashes"). Standard library only; prints counts and the
relative paths that differ, never file contents.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SELECTIONS = ROOT / "backend" / "app" / "ml" / "inference"
FILES = ("output01_ac_selection.json", "output02_03_selection.json")
SHA256 = re.compile(r"[0-9a-f]{64}")


def pins(node: object) -> Iterator[tuple[str, str]]:
    """Every "experiments/...": "<sha256>" pair, at any depth."""
    if isinstance(node, dict):
        for key, value in node.items():
            if (isinstance(key, str) and key.startswith("experiments/")
                    and isinstance(value, str) and SHA256.fullmatch(value)):
                yield key, value
            else:
                yield from pins(value)
    elif isinstance(node, list):
        for item in node:
            yield from pins(item)


def check(root: Path = ROOT, selections: Path = SELECTIONS) -> tuple[int, list[str]]:
    expected: dict[str, str] = {}
    for name in FILES:
        expected.update(pins(json.loads((selections / name).read_text(encoding="utf-8"))))
    bad = []
    for relative, sha in sorted(expected.items()):
        path = root / relative
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            bad.append(relative)
    return len(expected), bad


def main() -> int:
    total, bad = check()
    print(json.dumps({"stage": "source_pins", "checked": total, "mismatched": bad}))
    return 1 if bad or not total else 0


if __name__ == "__main__":
    sys.exit(main())
