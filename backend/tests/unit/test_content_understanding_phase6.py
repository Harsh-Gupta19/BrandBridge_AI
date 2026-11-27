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
