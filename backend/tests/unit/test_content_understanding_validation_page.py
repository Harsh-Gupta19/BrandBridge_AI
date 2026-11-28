"""Static validation page (phase10.validation_page): synthetic rows only, no real captions."""

import json

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments.labels import DIMENSIONS
from app.ml.training.content_understanding.experiments.phase10 import validation_page as VP


def _synthetic(n: int = 160):
    rng = np.random.default_rng(0)
    cats = [f"cat_{i}" for i in range(14)]
    posts = pd.DataFrame({
        "post_id": [f"p{i:03d}" for i in range(n)],
        "platform": ["INSTAGRAM" if i % 2 else "YOUTUBE" for i in range(n)],
        "data_provenance": ["PUBLIC_OBSERVABLE" if i % 3 else "SYNTHETIC" for i in range(n)],
        "category": [cats[i % 14] for i in range(n)],
        "commercial_intent": [["organic", "brand_sponsored", "affiliate_marketplace"][i % 3] for i in range(n)],
        "language": [["english", "hinglish", "hindi"][i % 3] for i in range(n)],
    })  # fmt: skip
    results = {
        d: {p: {"right": bool(rng.random() > 0.2)} for p in posts.post_id} for d in DIMENSIONS
    }
    return posts, results


def test_mask_hides_handles_and_emails():
    assert VP.mask("thanks @some.creator, write to a@b.com") == "thanks @user, write to @user"
    assert VP.mask(None) == ""


def test_pick_meets_the_quotas():
    posts, results = _synthetic()
    ids = VP.pick(posts, results)
    chosen = posts.set_index("post_id").loc[ids]
    assert len(ids) == VP.N_POSTS and len(set(ids)) == len(ids)
    assert chosen.platform.value_counts().to_dict() == {"INSTAGRAM": 25, "YOUTUBE": 25}
    assert chosen.category.nunique() >= 10
    for d in DIMENSIONS:  # at least one wrong prediction per dimension
        assert any(not results[d][p]["right"] for p in ids)
    assert VP.pick(posts, results) == ids  # fixed seed


def test_page_is_self_contained_with_banner_and_escaped_data():
    post = {"id": "p1", "platform": "youtube", "provenance": "public", "caption": "a </script> b",
            "body": "", "removed": [], "links": [], "tags": {"content": [], "generic": [], "disclosure": []},
            "model_input": "", "truncated": False, "tokens": 0, "body_tokens": 0, "language_input": "",
            "results": {d: None for d in DIMENSIONS}}  # fmt: skip
    mix = {"posts": 1, "platform": {"youtube": 1}, "wrong_cells": 3, "cells": 10}
    out = VP.page([post], mix)
    assert "Not an accuracy estimate" in out and "~30% of cells wrong" in out
    assert "</script> b" not in out  # data cannot close the script tag
    assert "http://" not in out and "https://" not in out  # no CDN or external loads
    data = out.split('type="application/json">', 1)[1].split("</script>", 1)[0]
    assert json.loads(data.replace("<\\/", "</"))[0]["caption"] == "a </script> b"
