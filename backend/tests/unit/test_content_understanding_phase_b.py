"""Monastery Phase B data (D185, D186): taxonomy, map, walkthrough steps, pack selection.

Synthetic data only; the taxonomy, support policy and final report are committed files.
"""

import re

import pandas as pd
import pytest

from app.ml.training.content_understanding.experiments.phase10 import examples_pack as E
from app.ml.training.content_understanding.experiments.phase10 import phase_b as PB
from app.ml.training.content_understanding.experiments.phase10 import snapshot as S


def _feat(**kw) -> dict:
    base = {
        "links": [{"type": "affiliate", "domain": "amzn.to", "affiliate": True, "source": "list"}],
        "hashtags_content": ["streetfood"], "content_tags_segmented": ["street food"],
        "hashtags_generic": ["reels"], "hashtags_disclosure": ["ad"], "inline_tags": [],
        "trailing_tags": ["ad", "streetfood", "reels"], "mention_count": 1,
        "body_clean": "Best chaat in town thanks @user (affiliate link)",
        "tags_section": ["ad", "street food"], "links_section": ["affiliate link"],
        "truncated_256": False, "tokens_256": 30, "body_tokens": 12, "tags_kept_256": 2,
        "links_kept_256": 1, "model_input_256": "query: Best chaat in town | Tags: ad",
        "language_input": "Best chaat in town", "gate_unclear": False, "affiliate_flag": True,
    }  # fmt: skip
    return base | kw


def test_mask_hides_handles_emails_and_optionally_links():
    text = "thanks @chaat.king mail me@x.in see https://amzn.to/abc"
    assert PB.mask(text) == "thanks @user mail @user see https://amzn.to/abc"
    assert PB.mask(text, links=True) == "thanks @user mail @user see [link]"
    assert PB.mask("hi @user") == "hi @user"


def test_cut_point_finds_the_kept_prefix_and_dropped_tail():
    c = PB.cut_point("one two three four", "query: one two | Tags: x")
    assert c == {"kept_chars": 7, "body_chars": 18, "dropped": " three four"}


def test_walkthrough_steps_mask_text_and_report_the_cut():
    raw = "Best chaat @chaat.king https://amzn.to/x\nSubscribe!"
    removed = [{"rule": "subscribe_ask", "text": "Subscribe!"}]
    feat = _feat(truncated_256=True, body_clean="Best chaat in town today",
                 model_input_256="query: Best chaat in | Tags: ad")  # fmt: skip
    w = PB.walkthrough_steps(raw, feat, removed, links_masked=True)
    assert w["raw"] == "Best chaat @user [link]\nSubscribe!"
    assert w["removed_lines"] == [{"rule": "subscribe_ask", "text": "Subscribe!"}]
    assert w["cut"]["dropped"] == " town today" and w["budget"]["truncated"]
    assert w["hashtags"]["disclosure"] == ["ad"] and w["handles_masked"] == 1
    assert S.privacy_violations(w) == []
    assert PB.walkthrough_steps(raw, _feat(), [], links_masked=False)["cut"] is None


def test_taxonomy_section_lists_every_pinned_label_with_support_and_no_test_f1():
    per_label = {"category": {"system": "A", "primary": 0.9, "record_primary": 0.9,
                              "per_label": [{"label": "travel", "f1": 0.8}]}}  # fmt: skip
    t = PB.taxonomy_section(per_label)
    sizes = {d: len(v["labels"]) for d, v in t["dimensions"].items()}
    assert sizes == {"category": 15, "subcategory": 74, "subject_tags": 90, "editorial_format": 16,
                     "intent": 7, "commercial_intent": 4, "language": 5}  # fmt: skip
    rows = {r["id"]: r for r in t["dimensions"]["category"]["labels"]}
    assert rows["travel"]["f1_validation"] == 0.8 and rows["travel"]["measurable"]
    assert not rows["unclear"]["head_class"] and rows["unclear"]["train"] is None
    assert all(r["f1_test"] is None for v in t["dimensions"].values() for r in v["labels"])
    sub = t["dimensions"]["subcategory"]["labels"][0]
    assert sub["parent"] == "food_and_cooking" and sub["parent_name"]
    assert t["dimensions"]["subject_tags"]["labels"][0]["cues"]
    assert t["pin"]["sha256"] == PB.TAXONOMY_SHA256
    low = [r for v in t["dimensions"].values() for r in v["labels"] if r["low_support"]]
    assert low and not any(r["measurable"] for r in low)


def test_map_edges_are_valid_and_numbers_come_from_the_report():
    m = PB.pipeline_map()
    ids = {n["id"] for n in m["nodes"]}
    need = {"caption", "preprocess_v2", "B0", "Z", "A", "B", "B+", "C1", "C2", "rules",
            "calibration", "creator_profile", "matching"}  # fmt: skip
    assert need | set(PB.DIMENSION_TEXT) <= ids
    assert all(e["from"] in ids and e["to"] in ids for e in m["edges"])
    report = (PB.DOCS / "final_report.md").read_text()
    for n in m["nodes"]:
        for num in re.findall(r"[+−-]?\d+\.\d+%?|\d+(?:\.\d+)?%", n["text"]):
            assert num.replace("−", "-").lstrip("+-") in report.replace("−", "-"), (n["id"], num)


def test_pick_right_takes_all_right_posts_per_platform():
    posts = pd.DataFrame({"post_id": ["a", "b", "c", "d", "e"],
                          "platform": ["INSTAGRAM", "INSTAGRAM", "YOUTUBE", "YOUTUBE", "YOUTUBE"],
                          "data_provenance": ["PUBLIC_OBSERVABLE"] * 5})  # fmt: skip
    ok = {"a": True, "b": True, "c": False, "d": True, "e": True}
    results = {d: {p: {"right": ok[p]} for p in ok} for d in ("category", "intent")}
    got = E.pick_right(posts, results, chosen=["a"], n=2)
    assert set(got) <= {"b", "d", "e"} and len(got) == 2
    assert {posts.set_index("post_id").at[p, "platform"] for p in got} == {"INSTAGRAM", "YOUTUBE"}


def test_traits_and_greedy_walkthrough_cover_every_step():
    f = pd.Series(_feat(truncated_256=True))
    t = E.traits(f, [{"rule": "subscribe_ask"}])
    assert {"removed:subscribe_ask", "link:affiliate", "hashtag:disclosure", "handle_mask",
            "cut_256", "links_section", "hashtag:segmented"} <= t  # fmt: skip
    cands = pd.DataFrame({"post_id": list("pqrs"), "platform": ["YOUTUBE"] * 3 + ["INSTAGRAM"]})
    sets = {"p": {"x"}, "q": {"x", "y"}, "r": {"z"}, "s": set()}
    got = E.pick_walkthrough(cands, sets, n=3, quota={"YOUTUBE": 2, "INSTAGRAM": 1})
    assert got[:2] == ["q", "r"] and got[2] == "s"


@pytest.mark.skipif(not S.OUT.exists(), reason="snapshot not built")
def test_snapshot_v9_has_phase_b_sections():
    import json

    snap = json.loads(S.OUT.read_text())
    if S.VERSION < 9:
        pytest.skip("older snapshot")
    assert {"taxonomy", "map", "walkthrough"} <= set(snap)
    assert all(w["provenance"] == "SYNTHETIC" for w in snap["walkthrough"]["examples"])
