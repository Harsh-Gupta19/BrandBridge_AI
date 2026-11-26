"""Content understanding experiment: caption classification into seven dimensions.

Research only (docs/ml/content-understanding/PLAN.md). Nothing here writes to application
tables or Supabase, and the application does not import this package.
"""

from pathlib import Path

from app.core.content_policy import ENCODER_NAME, ENCODER_REVISION

CONFIG_DIR = Path(__file__).with_name("config")
TAXONOMY_VERSION = "1.1-draft"

DIMENSIONS = (
    "category",
    "subcategory",
    "subject_tags",
    "editorial_format",
    "intent",
    "commercial_intent",
    "language",
)

__all__ = ["CONFIG_DIR", "DIMENSIONS", "ENCODER_NAME", "ENCODER_REVISION", "TAXONOMY_VERSION"]
