"""Queries on a flag with a partial index must say "flag = true", never "flag IS true".

The partial indexes (uq_item_pred_current, the *_current, *_active and *_discoverable ones) are
declared WHERE flag = true. Postgres does not treat "flag IS true" as implying that predicate, so a
query written with .is_(True) cannot use the index. On Supabase the shadow backfill's per-post
lookup then read every row of the model version: 3.5 s instead of 0.03 ms at 98k rows.
"""

from __future__ import annotations

import re
from pathlib import Path
from uuid import uuid4

from sqlalchemy.dialects import postgresql

from app.repositories.content_intelligence_repo import ContentIntelligenceRepository

APP = Path(__file__).resolve().parents[2] / "app"


def test_no_query_compares_a_flag_with_is_true():
    offenders = [f"{path.relative_to(APP.parent)}:{n}"
                 for path in APP.rglob("*.py")
                 for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
                 if re.search(r"\.is_\(\s*(True|true\(\))\s*\)", line)]
    assert offenders == [], "use `column == true()` so Postgres can use the partial index"


def test_the_current_prediction_lookup_matches_the_partial_index():
    captured = {}

    class Capture:
        def scalar(self, statement):
            captured["sql"] = str(statement.compile(dialect=postgresql.dialect()))

    ContentIntelligenceRepository(Capture()).current_prediction(uuid4(), "OUTPUT01", uuid4())
    sql = captured["sql"]
    assert "content_item_predictions.is_current = true" in sql
    assert "IS true" not in sql
