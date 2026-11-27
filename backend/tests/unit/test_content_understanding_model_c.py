"""Model C: losses, inference, data determinism, LoRA wiring, train / resume / export on a tiny BERT."""

import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

torch = pytest.importorskip("torch")
transformers = pytest.importorskip("transformers")

from app.ml.training.content_understanding.experiments.approaches import _parent_matrix  # noqa: E402
from app.ml.training.content_understanding.experiments.data import Data  # noqa: E402
from app.ml.training.content_understanding.experiments.labels import spec  # noqa: E402
from app.ml.training.content_understanding.model_c import HEADS  # noqa: E402
from app.ml.training.content_understanding.model_c import dataset as ds  # noqa: E402
from app.ml.training.content_understanding.model_c import model as mm  # noqa: E402
from app.ml.training.content_understanding.model_c import train as tr  # noqa: E402
from app.ml.training.content_understanding.model_c.config import TrainConfig  # noqa: E402

STAGED = (
    Path(__file__).resolve().parents[3]
    / ".local/output_01/runtime/AC/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98"
)
needs_tokenizer = pytest.mark.skipif(
    not (STAGED / "tokenizer.json").exists(), reason="pinned tokenizer not staged"
)


# ---------- losses and inference ----------


def test_subcategory_loss_only_sees_the_gold_categorys_children():
    cm = mm.children_mask()
    cat = 0
    kids = cm[cat]
    logits = torch.zeros(1, cm.shape[1], requires_grad=True)
    y = torch.tensor([int(torch.nonzero(kids)[0, 0])])
    loss = mm.single_loss(logits, y, torch.ones(1), None, 0.05, kids[None])
    loss.backward()
    assert torch.isfinite(loss)
    assert torch.all(logits.grad[0, ~kids] == 0) and torch.any(logits.grad[0, kids] != 0)


def test_joint_subcategory_scores_sum_to_one_and_follow_the_category():
    n_cat, n_sub = len(spec("category").labels), len(spec("subcategory").labels)
    logits = {"category": torch.randn(5, n_cat), "subcategory": torch.randn(5, n_sub)}
    out = mm.head_scores(logits)
    assert np.allclose(out["subcategory"].sum(1), 1, atol=1e-5)
    P = _parent_matrix()
    cat_of_sub = P.argmax(1)
    marg = np.stack([out["subcategory"][:, cat_of_sub == c].sum(1) for c in range(n_cat)], 1)
    assert np.allclose(marg, out["category"], atol=1e-5)


def test_weak_negatives_and_loss_variants():
    lg = torch.zeros(2, 3)
    Y = torch.tensor([[1.0, 0, 0], [0, 1, 0]])
    rows, w = torch.tensor([True, True]), torch.ones(2)
    full = mm.multi_loss(lg, Y, rows, w, 1.0, "bce")
    weak = mm.multi_loss(lg, Y, rows, w, 0.1, "bce")
    assert float(full) == pytest.approx(
        float(weak)
    )  # equal per-element loss: weights only rebalance
    for kind in ("focal", "asymmetric"):
        assert torch.isfinite(mm.multi_loss(torch.randn(2, 3), Y, rows, w, 0.3, kind))
    assert float(mm.multi_loss(lg, Y, torch.tensor([False, False]), w, 0.3, "bce")) == 0


def test_class_weights_and_deterministic_dropout_and_batches():
    y, w = np.array([0, 0, 0, 1, -1]), np.ones(5, dtype=np.float32)
    cw = ds.class_weights(y, w, 2, "sqrt")
    assert cw[1] == pytest.approx(np.sqrt(3) * cw[0])
    tags = ["a", "b", "c", "d", "e", "f"]
    a = ds.dropped_tags(tags, 13, 0, "p1", 0.3)
    assert a == ds.dropped_tags(tags, 13, 0, "p1", 0.3) and a != ds.dropped_tags(
        tags, 13, 1, "p1", 0.9
    )
    idx, lengths = np.arange(500), np.random.default_rng(0).integers(5, 200, 500)
    b1, b2 = ds.batches(idx, lengths, 32, 13, 2), ds.batches(idx, lengths, 32, 13, 2)
    assert all((x == y).all() for x, y in zip(b1, b2, strict=True))
    assert sorted(np.concatenate(b1).tolist()) == idx.tolist()


# ---------- tiny encoder + synthetic posts ----------


@pytest.fixture(scope="module")
def tiny(tmp_path_factory):
    if not (STAGED / "tokenizer.json").exists():
        pytest.skip("pinned tokenizer not staged")
    from transformers import BertConfig, BertModel

    root = tmp_path_factory.mktemp("cu")
    enc = root / "encoder"
    torch.manual_seed(0)
    BertModel(
        BertConfig(
            vocab_size=250037,
            hidden_size=32,
            num_hidden_layers=2,
            num_attention_heads=2,
            intermediate_size=64,
            max_position_embeddings=512,
        )
    ).save_pretrained(enc)
    for f in (
        "tokenizer.json",
        "tokenizer_config.json",
        "special_tokens_map.json",
        "encoder_reference.json",
    ):
        shutil.copy2(STAGED / f, enc / f)
    cat, sub, P = spec("category"), spec("subcategory"), _parent_matrix()
    tags, fmts = spec("subject_tags").labels, spec("editorial_format").labels
    rows, feats = [], []
    for i in range(96):
        c = i % 14
        has_tag, has_fmt = i % 2 == 0, i % 3 != 0
        rows.append(
            {
                "post_id": f"p{i:03d}",
                "creator_pid": f"c{i % 12}",
                "platform": "INSTAGRAM" if i % 2 else "YOUTUBE",
                "split": "validation" if i >= 80 else "train",
                "holdout": 64 <= i < 80,
                "sample_weight": 1.0,
                "category": cat.labels[c],
                "category_state": "labeled",
                "subcategory": sub.labels[int(np.flatnonzero(P[:, c])[0])],
                "subcategory_state": "labeled",
                "subject_tags": [tags[i % 5]] if has_tag else [],
                "subject_tags_state": "labeled" if has_tag else "not_annotated",
                "editorial_format": [fmts[i % 3]] if has_fmt else [],
                "editorial_format_state": "labeled" if has_fmt else "not_annotated",
                "intent": spec("intent").labels[i % 6],
                "intent_state": "labeled",
                "commercial_intent": spec("commercial_intent").labels[i % 4],
                "commercial_intent_state": "labeled",
            }
        )
        body = f"post {i} about {cat.labels[c].replace('_', ' ')}"
        t = ["street food", "paneer"] if has_tag else []
        feats.append(
            {
                "post_id": f"p{i:03d}",
                "body_clean": body,
                "tags_section": t,
                "links_section": [],
                "model_input_256": f"query: {body}" + (f" | Tags: {', '.join(t)}" if t else ""),
            }
        )
    feat_dir = root / "features"
    feat_dir.mkdir()
    pd.DataFrame(feats).to_parquet(feat_dir / "features_trainval.parquet", index=False)
    data = Data(frame=pd.DataFrame(rows), prior=np.zeros((96, 14), np.float32), vectors={})
    prep = tr.Prepared(data, enc, feat_dir, root / "cache", verify=False)
    return root, enc, prep


def small(**kw) -> TrainConfig:
    base = {"max_epochs": 1, "batch_size": 16, "fp16": False, "patience": 1}
    return TrainConfig(**{**base, **kw})


def test_lora_targets_attention_only_and_base_frozen(tiny):
    pytest.importorskip("peft")
    _, enc, _ = tiny
    m = mm.MultiTaskModel(
        mm.load_encoder(enc, small(variant="C1", lora_rank=4), verify=False), small(variant="C1")
    )
    trainable = [n for n, p in m.encoder.named_parameters() if p.requires_grad]
    assert trainable and all("lora_" in n for n in trainable)
    assert {n.split(".lora_")[0].split(".")[-1] for n in trainable} == {
        "query",
        "key",
        "value",
        "dense",
    }
    assert not any(".output.dense.lora" in n and "attention" not in n for n in trainable)


def test_c2_unfreezes_only_the_top_layers(tiny):
    _, enc, _ = tiny
    e = mm.load_encoder(enc, small(variant="C2", unfreeze_top=1), verify=False)
    assert all(p.requires_grad for p in e.encoder.layer[-1].parameters())
    assert not any(p.requires_grad for p in e.encoder.layer[0].parameters())
    assert not any(p.requires_grad for p in e.embeddings.parameters())


@pytest.mark.parametrize("variant", ["C2", "C1"])
def test_train_one_epoch_writes_metrics_predictions_and_is_idempotent(tiny, variant):
    if variant == "C1":
        pytest.importorskip("peft")
    root, _, prep = tiny
    runs = root / f"runs_{variant}"
    run_id, metrics = tr.train_one(
        small(variant=variant, lora_rank=4), prep, runs, device="cpu", n_boot=10
    )
    assert set(metrics["dimensions"]) == set(HEADS) and 0 <= metrics["headline_mean_primary"] <= 1
    for h in HEADS:
        assert (runs / run_id / f"predictions_val_{h}.parquet").exists()
    assert json.loads((runs / run_id / "curves.json").read_text())[0]["epoch"] == 0
    assert (
        tr.train_one(small(variant=variant, lora_rank=4), prep, runs, device="cpu", n_boot=10)[0]
        == run_id
    )


def test_resume_after_a_disconnect(tiny, monkeypatch):
    root, _, prep = tiny
    runs = root / "runs_resume"
    real = tr.head_metric

    def disconnect(*a, crossfit, **k):
        if crossfit:  # validation stage: simulate the session dying after the epoch checkpoint
            raise KeyboardInterrupt
        return real(*a, crossfit=crossfit, **k)

    monkeypatch.setattr(tr, "head_metric", disconnect)
    with pytest.raises(KeyboardInterrupt):
        tr.train_one(small(variant="C2", seed=21), prep, runs, device="cpu", n_boot=10)
    folder = next(p for p in runs.iterdir() if p.is_dir() and (p / "last.pt").exists())
    assert (folder / "status").read_text().strip() == "running"
    monkeypatch.setattr(tr, "head_metric", real)
    run_id, _ = tr.train_one(small(variant="C2", seed=21), prep, runs, device="cpu", n_boot=10)
    assert run_id == folder.name and (folder / "status").read_text().strip() == "done"
    assert json.loads((folder / "env.json").read_text())["resumes"][0]["from_epoch"] == 1


def test_export_bundle_and_base_weight_guard(tiny, monkeypatch):
    from app.ml.training.content_understanding.model_c import export as ex

    root, enc, prep = tiny
    runs = root / "runs_C2"
    folder = next(p for p in runs.iterdir() if p.is_dir() and (p / "best.pt").exists())
    with pytest.raises(RuntimeError):
        ex.export(folder, enc, root / "bundle_refused", verify=False)
    monkeypatch.setattr(ex, "ENCODER_WEIGHTS_SHA256", ex._sha(enc / "model.safetensors"))
    out = ex.export(folder, enc, root / "bundle", verify=False)
    names = (root / "bundle" / "SHA256SUMS").read_text()
    assert "heads.safetensors" in names and "label_maps.json" in names and out["files"] >= 5


# ---------- structured features before chosen heads (D109, D111) ----------


def test_text_only_configs_keep_their_hashes():
    from app.ml.training.content_understanding.model_c import grid

    assert grid.base("C1")[0].hash() == "635d162c"  # as before structured_heads existed
    # C2's configs changed on purpose before any C2 trial ran (D126-D128); only C1's finished
    # trials must keep their hashes.
    assert "structured_heads" not in TrainConfig().to_dict()
    cfg = TrainConfig(structured_heads=("category", "commercial_intent"))
    assert TrainConfig.from_dict(cfg.to_dict()) == cfg
    assert cfg.hash() != TrainConfig().hash()
    assert cfg.structured_for("category") and not cfg.structured_for("intent")


def test_structured_heads_must_be_model_heads():
    with pytest.raises(ValueError):
        TrainConfig(heads=("category",), structured_heads=("intent",))
    with pytest.raises(ValueError):
        TrainConfig(use_structured=True, structured_heads=("category",))


def test_structured_features_reach_only_their_heads(tiny):
    _, enc, _ = tiny
    cfg = small(variant="C2", structured_heads=("category", "commercial_intent"))
    model = mm.MultiTaskModel(mm.load_encoder(enc, cfg, verify=False), cfg, 5).eval()
    hidden = model.encoder.config.hidden_size
    assert model.heads["category"].in_features == hidden + 5
    assert model.heads["commercial_intent"].in_features == hidden + 5
    assert model.heads["intent"].in_features == hidden
    ids, mask = torch.ones(2, 6, dtype=torch.long), torch.ones(2, 6, dtype=torch.long)
    with torch.no_grad():
        a = model(ids, mask, torch.zeros(2, 5))
        b = model(ids, mask, torch.ones(2, 5))
    assert not torch.allclose(a["category"], b["category"])
    assert torch.equal(a["intent"], b["intent"])


def test_keep_verdict_has_the_phase3_shape():
    from app.ml.training.content_understanding.model_c import run as R

    def d(diff, sig):
        return {"subsets": {"pooled": {"diff": diff, "significant": sig}}}

    base = {"category": d(0.0, False), "commercial_intent": d(0.0, False), "intent": d(0.0, False)}
    assert not R.keep_verdict(base)
    assert R.keep_verdict({**base, "category": d(0.02, True)})
    assert R.keep_verdict({**base, "commercial_intent": d(0.03, True)})
    assert not R.keep_verdict(
        {**base, "category": d(0.02, True), "commercial_intent": d(-0.02, True)}
    )
    assert not R.keep_verdict({**base, "category": d(0.02, True), "intent": d(-0.01, True)})
    assert not R.keep_verdict({**base, "intent": d(0.05, True)})  # only the structured heads gain


def test_structured_mode_trains_one_trial_and_selects_by_the_check(tiny, monkeypatch):
    from app.ml.training.content_understanding.model_c import run as R

    root, enc, prep = tiny
    rng = np.random.default_rng(3)
    S = rng.normal(size=(len(prep.data.frame), 4)).astype(np.float32)
    monkeypatch.setattr(prep, "structured", lambda: S)
    ctx = R.Context(prep, root / "runs_structured", enc, "cpu", {})
    ctx.runs_root.mkdir()
    parent = R._train(ctx, small(variant="C2"))
    out = R.structured(ctx)
    check = json.loads((ctx.runs_root / out["run_id"] / R.STRUCTURED_CHECK).read_text())
    assert check["parent"] == parent["run_id"] and set(check["heads"]) == set(HEADS)
    assert check["keep"] == R.keep_verdict(check["heads"])
    cfg = R._config(ctx, out["run_id"])
    assert cfg.structured_heads == R.STRUCTURED_HEADS and cfg.lr_encoder == small().lr_encoder
    assert R.best(ctx, text_only=True)[1] == parent["run_id"]
    if not check["keep"]:
        assert R.best(ctx)[1] == parent["run_id"]
    # a second call reuses the finished trial (one trial only)
    assert R.structured(ctx)["run_id"] == out["run_id"]
    assert R._index(ctx).config_hash.nunique() == 2


def test_rng_state_restores_after_a_gpu_mapped_checkpoint(monkeypatch):
    """torch.load(map_location="cuda") moves the saved RNG ByteTensors to the GPU; restoring must
    move them back (a resume on Colab failed with "RNG state must be a torch.ByteTensor")."""
    state = tr._rng_state()

    class OnGpu:  # stands in for a cuda ByteTensor: only .cpu() gives back a usable state
        def __init__(self, t):
            self.t = t

        def cpu(self):
            return self.t

    torch.rand(3)
    expected = torch.rand(3)
    tr._set_rng({**state, "torch": OnGpu(state["torch"]), "cuda": None})
    torch.rand(3)
    assert torch.equal(torch.rand(3), expected)


def test_c2_grid_is_trimmed_from_c1_results():
    from app.ml.training.content_understanding.model_c import grid

    c2 = grid.base("C2")
    assert len(c2) == 6 and {c.weak_neg for c in c2} == {0.1}
    assert {(c.lr_encoder, c.lr_heads) for c in c2} == {
        (lr, lh) for lr in (1e-5, 2e-5, 4e-5) for lh in (5e-4, 1e-3)
    }
    assert all(c.multi_loss == "bce" and c.variant == "C2" for c in c2)
    assert all(c.max_epochs == 10 and c.patience == 2 for c in c2)  # D127
    extra = grid.variants_for("C2", c2[0])
    assert [c.head_weighting for c in extra] == ["uncertainty"] and len(c2) + len(extra) == 7
    assert extra[0].multi_loss == "bce"  # D128: uncertainty weighting, not asymmetric
    ext = grid.extended(grid.base("C1")[0])
    assert ext.max_epochs == 10 and ext.hash() != grid.base("C1")[0].hash()
    assert len(grid.variants_for("C1", grid.base("C1")[0])) == 4  # C1 unchanged
    assert len(grid.base("C1")) == 12 and grid.base("C1")[0].hash() == "635d162c"


def test_c2_edge_trials_extend_the_best_corner():
    from app.ml.training.content_understanding.model_c import grid

    edge = grid.c2_edge()
    assert [(c.lr_encoder, c.lr_heads) for c in edge] == [(8e-5, 1e-3), (4e-5, 2e-3)]
    assert all(
        c.variant == "C2" and c.weak_neg == 0.1 and c.max_epochs == 10 and c.patience == 2
        and c.multi_loss == "bce" and c.head_weighting == "equal"
        for c in edge
    )  # fmt: skip
    assert not {c.hash() for c in edge} & {c.hash() for c in grid.base("C2")}


def test_edge_followup_only_when_an_edge_trial_beats_the_best_base():
    from app.ml.training.content_understanding.model_c import run as R

    base = [{"run_id": "b1", "mean_primary": 0.75}, {"run_id": "b6", "mean_primary": 0.7589}]
    assert R.edge_followup([{"run_id": "e1", "mean_primary": 0.7580}], base) is None
    win = R.edge_followup(
        [{"run_id": "e1", "mean_primary": 0.7601}, {"run_id": "e2", "mean_primary": 0.7550}], base
    )
    assert win["run_id"] == "e1"
    assert R.edge_followup([], base) is None


# ---------- input ablations on C (D140) ----------


def test_input_variant_keeps_default_hashes_and_is_validated():
    from app.ml.training.content_understanding.model_c import grid

    assert "input_variant" not in TrainConfig().to_dict()
    assert grid.base("C1")[0].hash() == "635d162c"
    cfg = TrainConfig(variant="C2", input_variant="tags_off")
    assert (
        TrainConfig.from_dict(cfg.to_dict()) == cfg
        and cfg.hash() != TrainConfig(variant="C2").hash()
    )
    with pytest.raises(ValueError):
        TrainConfig(input_variant="nonsense")


def test_c_ablation_trains_on_the_variant_input_and_refuses_a_mismatch(tiny, tmp_path):
    root, _, prep = tiny
    feats = pd.read_parquet(root / "features" / "features_trainval.parquet")
    frame = feats[["post_id", "body_clean", "links_section"]].assign(
        tags_section=[[] for _ in range(len(feats))],
        model_input_256=["query: " + b for b in feats.body_clean],
    )
    path = tmp_path / "tags_off.parquet"
    frame.to_parquet(path, index=False)
    runs = root / "runs_c_abl"
    cfg = small(variant="C2", input_variant="tags_off")
    with pytest.raises(ValueError):  # prepared input is still the default
        tr.train_one(cfg, prep, runs, device="cpu", n_boot=10)
    try:
        prep.use_input("tags_off", path)
        assert prep.active_input == "tags_off"
        default_len = prep._default[2]
        assert (prep.lengths <= default_len).all() and (prep.lengths < default_len).any()
        run_id, metrics = tr.train_one(cfg, prep, runs, device="cpu", n_boot=10)
        assert set(metrics["dimensions"]) == set(HEADS)
    finally:
        prep.use_input("default")
    assert prep.active_input == "default"


# ---------- C1 vs C2 choice and final configuration (D142-D144) ----------


def test_c1_long_config():
    from app.ml.training.content_understanding.model_c import grid

    cfg = grid.c1_long(TrainConfig(variant="C1", head_weighting="uncertainty", max_epochs=10))
    assert cfg.max_epochs == 15 and cfg.patience == 2 and cfg.head_weighting == "uncertainty"


def test_choice_rule_and_final_config_on_tiny(tiny):
    pytest.importorskip("peft")
    from app.ml.training.content_understanding.model_c import run as R

    root, enc, prep = tiny
    ctx = R.Context(prep, root / "runs_choice", enc, "cpu", {})
    ctx.runs_root.mkdir()
    c1 = R._train(ctx, small(variant="C1", lora_rank=4))
    c2 = R._train(ctx, small(variant="C2"))
    for row in (c1, c2):
        point, draws = R.mean_primary_boot(ctx, row["run_id"], n_boot=50)
        assert point == pytest.approx(row["mean_primary"], abs=1e-4) and draws.shape == (50,)
    out = R.choose_variant(ctx)
    lo, hi = out["c2_minus_c1"]["ci95"]
    assert out["chosen"] == ("C2" if lo > 0 else "C1")
    assert (ctx.runs_root / "c_choice.json").exists()
    cfg, run_id = R.final_config(ctx)
    assert cfg.variant == out["chosen"] and not cfg.structured_heads
    assert run_id == (c1 if out["chosen"] == "C1" else c2)["run_id"]


# ---------- Phase 8: hidden labels and vector extraction (D157) ----------


def test_hidden_labels_keep_default_hashes():
    from app.ml.training.content_understanding.model_c import grid

    assert "hidden_labels" not in TrainConfig().to_dict()
    assert grid.base("C1")[0].hash() == "635d162c"
    cfg = TrainConfig(variant="C2", hidden_labels=("street_food",))
    assert TrainConfig.from_dict(cfg.to_dict()) == cfg


def test_hidden_targets_switch_and_extraction(tiny):
    from app.ml.training.content_understanding.experiments.phase8 import hidden as HD
    from app.ml.training.content_understanding.model_c import run as R

    root, enc, prep = tiny
    ctx = R.Context(prep, root / "runs_p8", enc, "cpu", {})
    ctx.runs_root.mkdir()
    cfg = small(variant="C2", hidden_labels=tuple(HD.HIDDEN.values()))
    with pytest.raises(ValueError):  # targets are not hidden yet
        tr.train_one(cfg, prep, ctx.runs_root, device="cpu", n_boot=10)
    try:
        prep.hide_labels(True)
        assert prep.hidden_labels == tuple(HD.HIDDEN.values())
        row = R._train(ctx, cfg, "C-p8")
    finally:
        prep.hide_labels(False)
    assert prep.hidden_labels == ()
    out = R.c_extract(ctx, row["run_id"], batch_size=32)
    folder = ctx.runs_root / row["run_id"]
    vecs = np.load(folder / "c_vectors.npy")
    assert (
        vecs.shape == (len(prep.data.frame), out["dim"]) and np.isfinite(vecs.astype(float)).all()
    )
    defs = json.loads((folder / "c_definition_vectors.json").read_text())
    assert set(defs) == set(HD.HIDDEN) and len(defs["subject_tags"]) == out["dim"]


def test_bundle_reloads_to_the_same_predictions(tiny, monkeypatch, tmp_path):
    pytest.importorskip("peft")
    from app.ml.training.content_understanding.model_c import export as ex

    root, enc, prep = tiny
    runs = root / "runs_C1"
    folder = next(p for p in runs.iterdir() if p.is_dir() and (p / "best.pt").exists())
    monkeypatch.setattr(ex, "ENCODER_WEIGHTS_SHA256", ex._sha(enc / "model.safetensors"))
    ex.export(folder, enc, tmp_path / "bundle", verify=False)
    model, cfg = ex.load_bundle(tmp_path / "bundle", enc, verify=False)
    ref = mm.MultiTaskModel(mm.load_encoder(enc, cfg, verify=False), cfg)
    ref.load_state_dict(torch.load(folder / "best.pt", map_location="cpu"), strict=False)
    ref.eval()
    idx = np.flatnonzero(prep.data.validation)
    a = tr.predict(model, prep, idx, cfg, "cpu")
    b = tr.predict(ref, prep, idx, cfg, "cpu")
    assert all(np.allclose(a[h], b[h], atol=1e-6) for h in a)
    (tmp_path / "bundle" / "label_maps.json").write_text("{}")
    with pytest.raises(RuntimeError):
        ex.load_bundle(tmp_path / "bundle", enc, verify=False)
