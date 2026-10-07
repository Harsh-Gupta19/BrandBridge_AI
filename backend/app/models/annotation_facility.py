"""Register utility mappings with Alembic's existing Base metadata."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.annotation_facility.models import (  # noqa: E402,F401
    Decision,
    Exposure,
    Item,
    Revision,
    Suggestion,
    Task,
)
