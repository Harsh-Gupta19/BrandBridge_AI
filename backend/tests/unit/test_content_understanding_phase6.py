"""Phase 6: input variants (render), CPU embedding helpers, the boilerplate-off preprocess switch."""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app.ml.training.content_understanding.experiments.phase6 import embed_variants as EV
from app.ml.training.content_understanding.experiments.phase6 import render as RD

STAGED = (
    Path(__file__).resolve().parents[3]
    / ".local/output_01/runtime/AC/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98"
)


def test_raw_tags_keep_the_default_order_unsegmented():
    row = SimpleNamespace(
        trailing_tags=["Ad", "streetfood", "delhi", "viral"],
        hashtags_disclosure=["Ad"],
        hashtags_content=["streetfood", "delhi"],
    )
    assert RD.raw_tags(row) == ["ad", "streetfood", "delhi"]  # generic "viral" stays out


def test_pool_averages_windows_and_renormalises():
    ids = np.array(["b", "a", "a"])
    v = np.array([[1.0, 0.0], [1.0, 0.0], [0.0, 1.0]], dtype=np.float16)
    codes, out = EV.pool(ids, v)
    assert codes.tolist() == ["a", "b"]
    assert np.allclose(out[0].astype(float), [2**-0.5, 2**-0.5], atol=1e-3)
    assert np.allclose(out[1].astype(float), [1.0, 0.0])


def test_inputs_must_carry_the_query_prefix():
    EV.check_prefix(["query: hello", "query:"])
    with pytest.raises(ValueError):
        EV.check_prefix(["hello"])


def test_variant_registry_and_extra_ablation_file():
    assert set(RD.VARIANTS) == {
        "default", "len128", "len512", "chunk_pool", "tags_off", "tags_raw", "links_off",
        "separator", "boilerplate_off", "keep_chapter_titles", "keep_legal_lines",
    }  # fmt: skip
    extra = json.loads(RD.EXTRA.read_text())["ablations"]
    assert extra == {"boilerplate_off": {"line_rules_off": True}}
    assert RD.MAX_SEQ == {"len512": 512}


def test_boilerplate_off_keeps_every_line_and_default_is_unchanged():
    import yaml

    from app.ml.training.content_understanding.preprocess import CONFIG_FILE, DOMAINS_FILE
    from app.ml.training.content_understanding.preprocess.boilerplate import LineRules
    from app.ml.training.content_understanding.preprocess.links import LinkTyper

    cfg = json.loads(CONFIG_FILE.read_text())
    typer = LinkTyper(yaml.safe_load(DOMAINS_FILE.read_text()), cfg)
    lines = [
        "Great recipe today",
        "Subscribe to my channel for more!",
        "Subscribe to my channel for more!",
    ]
    default = LineRules(cfg, typer).decide(lines)
    off = LineRules({**cfg, "line_rules_off": True}, typer).decide(lines)
    assert any(d.rule for d in default)  # the frozen rules remove something here
    assert all(d.rule is None for d in off)
    assert "line_rules_off" not in cfg  # absent from the frozen config


@pytest.mark.skipif(not (STAGED / "tokenizer.json").exists(), reason="pinned tokenizer not staged")
def test_body_windows_cover_the_body_in_order():
    from app.ml.training.content_understanding.preprocess.tokenizer import PinnedTokenizer

    tok = PinnedTokenizer(STAGED)
    body = " ".join(f"word{i}" for i in range(400))
    windows = RD.body_windows(body, tok, budget=100)
    assert 2 <= len(windows) <= RD.MAX_CHUNKS
    assert all(tok.count(w) <= 101 for w in windows)
    assert windows[0].startswith("word0") and body.startswith(windows[0])
    assert RD.body_windows("short text", tok, budget=100) == ["short text"]


def test_cpu_and_gpu_vectors_go_to_separate_roots(tmp_path):
    assert EV.root_for("cpu") == "phase6" and EV.root_for("cuda") == "phase6_gpu"
    with pytest.raises(ValueError):  # a GPU run may not write into the CPU folder
        EV.embed_variant(tmp_path / "default.parquet", tmp_path, tmp_path / "phase6", device="cuda")
    with pytest.raises(ValueError):
        EV.embed_variant(tmp_path / "default.parquet", tmp_path, tmp_path / "other", device="cpu")


# ---------- Phase 6 analysis helpers ----------


def test_confusion_rows_are_normalised_and_top_pairs_sorted():
    import pandas as pd

    from app.ml.training.content_understanding.experiments.labels import spec
    from app.ml.training.content_understanding.experiments.phase6 import run as P6

    labels = list(spec("commercial_intent").labels)
    val = pd.DataFrame({
        "commercial_intent": ["organic", "organic", "affiliate_marketplace", "brand_sponsored"],
        "commercial_intent_state": ["labeled"] * 4,
        "sample_weight": [1.0, 1.0, 2.0, 1.0],
    })  # fmt: skip
    scores = np.zeros((4, len(labels)))
    for i, lab in enumerate(["organic", "affiliate_marketplace", "organic", "brand_sponsored"]):
        scores[i, labels.index(lab)] = 1.0
    out = P6.confusion("commercial_intent", val, scores)
    rows = np.array(out["row_normalised"])
    org, aff = labels.index("organic"), labels.index("affiliate_marketplace")
    assert rows[org, org] == 0.5 and rows[org, aff] == 0.5 and rows[aff, org] == 1.0
    assert out["top_confusions"][0] == {"gold": "affiliate_marketplace", "predicted": "organic",
                                        "share_of_gold": 1.0, "weight": 2.0}  # fmt: skip


def test_error_sample_fills_the_confusion_quota_then_balances_platforms():
    import pandas as pd

    from app.ml.training.content_understanding.experiments.phase6 import run as P6

    n = 200
    errs = pd.DataFrame({
        "post_id": [f"p{i:03d}" for i in range(n)],
        "platform": ["INSTAGRAM" if i % 2 else "YOUTUBE" for i in range(n)],
        "_gold": ["affiliate_marketplace" if i % 7 == 0 else "self_promotion" for i in range(n)],
        "_pred": ["organic" if i % 7 == 0 else "brand_sponsored" for i in range(n)],
    })  # fmt: skip
    got = P6.sample_errors("commercial_intent", errs)
    assert len(got) == P6.PER_HEAD and got.post_id.is_unique
    pair = got._gold.isin({"affiliate_marketplace", "organic"}) & got._pred.isin(
        {"affiliate_marketplace", "organic"}
    )
    assert pair.sum() >= 20
    assert abs(int((got.platform == "INSTAGRAM").sum()) - P6.PER_HEAD // 2) <= 3


def test_creator_size_buckets_and_codebook():
    import pandas as pd

    from app.ml.training.content_understanding.experiments.phase6 import run as P6

    f = pd.DataFrame({"creator_pid": ["a"] * 3 + ["b"] * 12 + ["c"] * 60, "post_id": range(75)})
    sizes = P6.creator_size(f)
    assert sizes.iloc[0] == "1-9" and sizes.iloc[3] == "10-49" and sizes.iloc[-1] == "50+"
    assert set(P6.CODEBOOK) == {"G1", "G2", "T1", "C1", "C2", "P1", "P2", "L1", "M1", "R1", "O"}


def test_adjusted_table_labels_effects_by_adjustment():
    from app.ml.training.content_understanding.experiments.phase6 import report as R6

    def c(diff, p):
        return {"diff": diff, "ci95": [diff - 0.01, diff + 0.01], "p_value": p}

    rows = [("a", c(0.02, 0.001)), ("b", c(0.01, 0.02)), ("c", c(0.005, 0.04)), ("d", c(0.0, 0.9))]
    text = "\n".join(R6.adjusted_table(rows, "t"))
    assert "| a |" in text and "confirmed" in text.split("| a |")[1].splitlines()[0]
    assert "exploratory" in text.split("| d |")[1].splitlines()[0]


def test_error_code_buckets():
    import pandas as pd

    from app.ml.training.content_understanding.experiments.phase6 import error_codes as EC

    assert EC.codes_of("G1; m1") == ["G1", "M1"]
    assert EC.bucket(["G1", "M1"], "") == "both wrong (G1 + M1)"
    assert EC.bucket(["O"], "Below threshold") == "O: below threshold"
    assert EC.bucket(["G2", "O"], "low threshold") == "O: low threshold"
    assert EC.bucket(["G2", "C1"], "") == "G2;C1"
    sheet = pd.DataFrame({
        "head": ["subject_tags", "subject_tags", "intent"],
        "platform": ["INSTAGRAM", "YOUTUBE", "YOUTUBE"],
        "codes": ["G1;M1", "O", "M1"],
        "notes": ["", "below threshold", ""],
    })  # fmt: skip
    res = EC.summarise(sheet)
    assert res["per_code"]["subject_tags"]["G1"] == 1 and res["per_code"]["intent"]["M1"] == 1
    assert res["per_bucket"]["subject_tags"] == {"O: below threshold": 1, "both wrong (G1 + M1)": 1}
    assert res["unknown_codes"] == []


def test_noise_credit_and_adjusted_accuracy():
    from app.ml.training.content_understanding.experiments.phase6 import error_codes as EC

    assert EC.model_correct_share(["G1"]) == 1.0
    assert EC.model_correct_share(["G1", "M1"]) == 0.0  # both wrong stays an error
    assert EC.model_correct_share(["G2"]) == 0.5 and EC.model_correct_share(["G2", "C1"]) == 0.5
    assert EC.model_correct_share(["O"]) == 0.0 and EC.model_correct_share(["M1"]) == 0.0
    acc, c = EC.adjusted_accuracy(np.array([1.0, 0.0]), np.array([3.0, 1.0]), E=100, n_val=1000)
    assert c == 0.75 and acc == 1 - 100 * 0.25 / 1000
