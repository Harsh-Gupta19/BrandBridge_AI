"""Make the repository's frozen `experiments/` packages importable, only when a model loads.

The Output01/02/03 inference code reuses frozen modules under `<repo>/experiments/`. They are not
part of the backend package, so the repository root is appended to `sys.path` (after the backend's
own entries, which keep precedence) right before they are imported. Nothing calls this at API
startup.
"""

import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]


def ensure_experiments_importable() -> None:
    root = str(REPOSITORY_ROOT)
    if root not in sys.path:
        sys.path.append(root)
