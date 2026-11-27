"""0018_matching_inputs: the value lists in the migration, the models and the API agree."""

import importlib.util
import json
from pathlib import Path

from app.models.brand_profile import ALLOWED_VERTICALS, BRAND_VERTICALS, TAXONOMY_VERTICALS
from app.schemas.campaign import Deliverable
from app.schemas.creator import CollaborationType

BACKEND = Path(__file__).resolve().parents[2]


def _migration():
    path = BACKEND / "alembic" / "versions" / "0018_matching_inputs.py"
    spec = importlib.util.spec_from_file_location("m0018", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_taxonomy_verticals_are_the_selectable_categories_of_the_shared_file():
    data = json.loads((BACKEND / "app/core/taxonomy/brandbridge_taxonomy.json").read_text())
    selectable = [
        t["id"]
        for t in data["terms"]
        if t["kind"] == "category" and (t.get("rules") or {}).get("selectable", True)
    ]
    assert list(TAXONOMY_VERTICALS) == selectable
    assert "unclear" not in TAXONOMY_VERTICALS


def test_migration_and_model_use_the_same_lists():
    m = _migration()
    assert m.revision == "0018_matching_inputs" and m.down_revision == "0017_rag_documents"
    assert m.LEGACY_VERTICALS == BRAND_VERTICALS
    assert m.TAXONOMY_CATEGORY_IDS == TAXONOMY_VERTICALS
    assert set(ALLOWED_VERTICALS) == set(BRAND_VERTICALS) | set(TAXONOMY_VERTICALS)
    assert len(ALLOWED_VERTICALS) == len(set(ALLOWED_VERTICALS))


def test_collaboration_models_follow_the_creator_vocabulary():
    models = set(_migration().COLLABORATION_MODELS)
    # Exactly CollaborationType: BARTER_PLUS_FEE is not supported.
    assert models == {c.value for c in CollaborationType}
    assert "BARTER_PLUS_FEE" not in models


def test_deliverable_content_types_are_platform_prefixed():
    # campaign_requirements.deliverables[].content_type uses the same values as content_types.
    for value in Deliverable:
        platform, _, kind = value.value.partition("_")
        assert platform in {"INSTAGRAM", "YOUTUBE", "BLUESKY"} and kind
