"""Thin offline Method 04 entry point; no application/database imports."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.ml.training.category_classification.category_classification_method_04_FINE_TUNED_EMBEDDINGS.cli import (
    main,
)

if __name__ == "__main__":
    raise SystemExit(main())
