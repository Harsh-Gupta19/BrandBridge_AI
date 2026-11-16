"""The fine-tune's pair builder (pure): grades filter, per-campaign cap, prefixes, chunk cap,
determinism; and the shared encode helpers with a fake model.

    pytest tests/unit/test_finetune_encoder.py
"""

from __future__ import annotations

from uuid import uuid4

import numpy as np

from app.ml.evaluation.weak_labels import campaign_need, creator_facts
from app.modeldev.encoder_eval import combine, encode_creators, evaluate_model, split_source
from app.modeldev.finetune_encoder import build_pairs, table
from app.modeldev.harness import CampaignRow, CreatorRow, Dataset
from app.services.representation import CHUNK_SEPARATOR, PROFILE_SEPARATOR


def _creator(categories, text):
    return CreatorRow(
        facts=creator_facts(uuid4(), categories=categories, rate_platforms=["INSTAGRAM"], languages=["hi"]),  # fmt: skip
        source_text=text,
        vector=np.zeros(4, dtype=np.float32),
        followers=1000.0,
    )


def _campaign(categories, text):
    return CampaignRow(
        need=campaign_need(uuid4(), category=categories[0], preferred_categories=categories[1:],
                           creator_categories=[], platforms=["INSTAGRAM"], languages=["hi"]),  # fmt: skip
        title=text,
        source_text=text,
        vector=None,
    )


class FakeModel:
    def encode(self, texts, **_):
        out = np.zeros((len(texts), 4), dtype=np.float32)
        for i, t in enumerate(texts):
            out[i, 0 if "food" in t else 1] = 1.0
        return out


def test_pairs_follow_grades_caps_and_prefixes():
    food = [_creator(["food"], f"foodie {i}{PROFILE_SEPARATOR}recipe a{CHUNK_SEPARATOR}recipe b{CHUNK_SEPARATOR}recipe c") for i in range(12)]  # fmt: skip
    fitness = [_creator(["fitness"], f"gym {i}{PROFILE_SEPARATOR}workout") for i in range(3)]
    data = Dataset(split="train", campaigns=[_campaign(["food"], "millet snack launch"), _campaign(["fitness"], "gym wear")],  # fmt: skip
                   creators=food + fitness)  # fmt: skip
    pairs = build_pairs(data, min_grade=1, max_per_campaign=5, max_chunks=2)
    by_campaign = {}
    for p in pairs:
        by_campaign.setdefault(p.campaign_id, set()).add(p.creator_id)
    assert all(len(ids) <= 5 for ids in by_campaign.values())
    assert all(p.query.startswith("query: ") and p.passage.startswith("passage: ") for p in pairs)
    # profile + at most two chunks per chosen creator
    food_pairs = [p for p in pairs if "millet" in p.query]
    assert len(food_pairs) == 5 * 3
    assert build_pairs(data, min_grade=1, max_per_campaign=5) == build_pairs(data, min_grade=1, max_per_campaign=5)  # fmt: skip
    # a grade threshold nobody reaches gives no pairs
    assert build_pairs(data, min_grade=99) == []


def test_encode_helpers_and_table():
    profile, chunks = split_source(f"me{PROFILE_SEPARATOR}a{CHUNK_SEPARATOR}b")
    assert profile == "me" and chunks == ["a", "b"]
    v = combine(np.array([1.0, 0.0]), np.array([[0.0, 1.0], [0.0, 1.0]]))
    assert abs(np.linalg.norm(v) - 1.0) < 1e-6 and v[0] > 0 and v[1] > 0
    data = Dataset(split="validation",
                   campaigns=[_campaign(["food"], "food campaign")],
                   creators=[_creator(["food"], "food profile"), _creator(["fitness"], "gym profile")])  # fmt: skip
    matrix = encode_creators(FakeModel(), "fake", data, 8)
    assert matrix.shape == (2, 4)
    evaluation, dims = evaluate_model(FakeModel(), "fake", data, k=1, top_n=2)
    assert dims == 4 and evaluation.summary["p@1"] == 1.0  # the food creator ranks first
    assert "| base |" in table({"base": evaluation.summary, "fine-tuned": evaluation.summary}, 1, 2)
