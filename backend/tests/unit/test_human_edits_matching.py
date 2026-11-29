"""Matching sees the creator's own category edits: shares rebalanced, removed clusters left out."""

from types import SimpleNamespace
from uuid import uuid4

from app.ml.content.human_edits import effective_summary
from app.repositories.content_intelligence_repo import CONTENT_TASKS
from app.services.pair_scoring import PairScoringService


def _cluster(category):
    return SimpleNamespace(id=uuid4(), label=category, share=0.5, embedding=[0.1, 0.2],
                           encoder_revision="r", category_id=category, engagement=None,
                           exemplar_item_ids=[])


def test_a_removed_category_is_not_matched_on():
    active = {task: SimpleNamespace(id=uuid4()) for task in CONTENT_TASKS}
    analysis = {
        "output01": {"category_shares": {"food": 0.6, "travel": 0.4},
                     "content_areas": ["food", "travel"], "sponsored_share": 0.0,
                     "model_versions": {t: str(m.id) for t, m in active.items()}},
        "human_edits": {"removed_categories": ["travel"]},
    }
    creator_id = uuid4()
    service = PairScoringService.__new__(PairScoringService)
    service._content = SimpleNamespace(active_models=lambda: active)
    service._matches = SimpleNamespace(current_clusters_for=lambda ids: {
        creator_id: [_cluster("food"), _cluster("travel")]})
    facts = SimpleNamespace(creator_id=creator_id, content_summary=effective_summary(analysis))
    content, _ = service._content_for([facts])[creator_id]
    assert content.category_shares == {"food": 1.0}
    assert [c.category_id for c in content.clusters] == ["food"]
