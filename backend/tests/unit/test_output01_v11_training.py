"""Tiny synthetic fixtures only: policy-aware LR/MLP, safe resume and comparisons."""

import copy
import json
from pathlib import Path

import numpy as np
import pytest
import torch
from experiments.output_01.portable_v11.brandbridge_output01_v11.annotation_policy import (
    construct,
    taxonomy_maps,
)
from experiments.output_01.portable_v11.brandbridge_output01_v11.comparison import tag_scope_metrics
from experiments.output_01.portable_v11.brandbridge_output01_v11.head_baselines import (
    fit_baselines,
    fit_lr_head,
)
from experiments.output_01.portable_v11.brandbridge_output01_v11.head_data import prepare_targets
from experiments.output_01.portable_v11.brandbridge_output01_v11.head_hierarchy import constrain
from experiments.output_01.portable_v11.brandbridge_output01_v11.head_metrics import evaluate
from experiments.output_01.portable_v11.brandbridge_output01_v11.head_mlp import (
    MultiTaskMLP,
    masked_loss,
    tensor_batch,
    training_weights,
)
from experiments.output_01.portable_v11.brandbridge_output01_v11.head_training import (
    DEFAULT,
    RunStore,
    run_mlp,
    validate_config,
)

ROOT = Path(__file__).resolve().parents[3]
TAX = json.loads((ROOT / "experiments/output_01/taxonomies/user_taxonomy_v1_0.json").read_text())


@pytest.fixture
def data():
    labels, parents = taxonomy_maps(TAX)
    output = []
    for split in ("train", "validation"):
        rows = []
        for i in range(12):
            c = labels["category"][i % 2]
            sub = next(k for k, v in parents["subcategory"].items() if v == c)
            tag = next(k for k, v in parents["subject_tags"].items() if v == c)
            r = {
                "post_id": split + str(i),
                "creator_id": split + str(i),
                "identity_component_id": split + str(i),
                "input_hash": str(i),
                "split": split,
                "gate_unclear": False,
                "reason": "",
                "category_v1": c,
                "subcategory_v1": sub,
                "subject_tag_ids": [tag] if i % 3 else [],
                "editorial_format": [labels["editorial_format"][0]] if i % 3 else None,
                "intent": labels["intent"][i % 2],
                "label_provenance": json.dumps(
                    {h: {"reference_status": "provisional_proxy"} for h in labels}
                ),
                "language": "english",
                "word_bucket": "<=5",
                "original_hashtags_present": False,
                "platform": "INSTAGRAM",
                "record_provenance": "SYNTHETIC",
            }
            for h in labels:
                r[h + "_cleaner_proxy_eligible"] = False
                r[h + "_human_eval_eligible"] = False
            comp = {
                "detailed_finalized": i < 8,
                "run_id": "fixture",
                "category_id": c,
                "subcategory_id": sub,
                "subject_tag_ids": r["subject_tag_ids"],
                "editorial_format_ids": r["editorial_format"],
                "intent_id": r["intent"],
            }
            rows.append(construct(r, comp, labels, parents))
        d = prepare_targets(rows, TAX, split)
        x = np.random.default_rng(42).normal(size=(12, 384)).astype(np.float32)
        x /= np.linalg.norm(x, axis=1, keepdims=True)
        d["x"] = x
        output.append(d)
    torch.set_num_threads(1)
    return output


def test_detailed_only_and_empty_multi_negatives(data):
    train, val = data
    assert train["eligible"]["category"].sum() == 12
    for h in ("subcategory", "intent", "subject_tags", "editorial_format"):
        assert train["eligible"][h].sum() == 8
    assert not train["mask"]["subject_tags"][8:].any()
    assert train["mask"]["editorial_format"][0].all()
    assert not train["y"]["editorial_format"][0].any()


def test_actual_mlp_loss_uses_cell_weights(data):
    train, _ = data
    model = MultiTaskMLP({h: len(v) for h, v in train["labels"].items()}).eval()
    b = tensor_batch(train, np.array([0, 1]), "cpu")
    w, _ = training_weights(train)
    weights = {h: torch.tensor(v) for h, v in w.items()}
    parent = torch.tensor(train["parents"]["subcategory"])
    logits = model(b["x"])
    _, _, terms = masked_loss(logits, b, weights, parent)
    mask = b["mask"]["subject_tags"] & b["eligible"]["subject_tags"][:, None]
    raw = torch.nn.functional.binary_cross_entropy_with_logits(
        logits["subject_tags"],
        b["y"]["subject_tags"],
        pos_weight=weights["subject_tags"],
        reduction="none",
    )
    expected = (raw[mask] * b["cell_weights"]["subject_tags"][mask]).sum() / b["cell_weights"][
        "subject_tags"
    ][mask].sum()
    assert torch.allclose(terms["subject_tags"], expected)
    altered = copy.deepcopy(b)
    altered["cell_weights"]["subject_tags"][mask] = 1
    assert not torch.allclose(
        masked_loss(logits, altered, weights, parent)[2]["subject_tags"], expected
    )
    for h in train["labels"]:
        b["eligible"][h][:] = False
    loss, counts, _ = masked_loss(logits, b, weights, parent)
    assert loss.item() == 0 and sum(counts.values()) == 0


def test_lr_cross_negative_weight_not_cancelled_by_balancing():
    x = np.zeros((20, 2))
    y = np.array([0] * 10 + [1] * 10)
    config = DEFAULT["lr"]
    plain, _ = fit_lr_head(x, y, config)
    weighted, _ = fit_lr_head(x, y, config, np.where(y == 0, 0.3, 1.0))
    assert plain.predict_proba(x)[0, 1] == pytest.approx(0.5, abs=0.01)
    assert weighted.predict_proba(x)[0, 1] > 0.7


def test_lr_fit_preserves_taxonomy_and_drops_outside(data):
    train, _ = data
    b = fit_baselines(train, DEFAULT["lr"])
    assert b["labels"] == train["labels"]
    assert b["status"]["intent"]["observed"] == 8
    assert max(x["observed"] for x in b["status"]["editorial_format"]["labels"]) == 8


def test_metrics_ignore_training_weights_and_report_tag_scopes(data):
    _, val = data
    raw = {h: np.zeros((12, len(v))) for h, v in val["labels"].items()}
    available = {h: True for h in val["labels"]}
    p = constrain(raw, val["labels"], val["parents"], available, logits=True)
    before = evaluate(p, val, available, selection_population="all_eligible_reference")
    for h in val["cell_weights"]:
        val["cell_weights"][h][:] = 900
    assert evaluate(p, val, available, selection_population="all_eligible_reference") == before
    scopes = tag_scope_metrics(p, val, {})
    assert scopes["home"]["n_eval"] == 8 and scopes["cross_cutting"]["n_eval"] == 8


def test_policy_must_be_explicit_and_old_population_rejected():
    validate_config(DEFAULT)
    bad = copy.deepcopy(DEFAULT)
    bad["annotation_policy"] = "old"
    with pytest.raises(ValueError, match="policy"):
        validate_config(bad)


def test_resume_preserves_best_weights_and_saves_predictions(data, tmp_path):
    train, val = data
    c = copy.deepcopy(DEFAULT)
    c["mlp"].update(max_epochs=2, batch_size=4)
    whole = RunStore(tmp_path / "whole", tmp_path / "saved_whole", {"policy": "fixture"})
    one = run_mlp(train, val, c, whole)
    partial = RunStore(tmp_path / "partial", tmp_path / "saved_partial", {"policy": "fixture"})
    run_mlp(train, val, c, partial, stop_after_epoch=0)
    resumed = RunStore(
        tmp_path / "resumed", tmp_path / "saved_partial", {"policy": "fixture"}, resume=True
    )
    two = run_mlp(train, val, c, resumed, resume=True)
    assert one["post_threshold_score"] == two["post_threshold_score"]
    assert (resumed.local / "validation_predictions.parquet").is_file()
    assert two["annotation_policy"] == DEFAULT["annotation_policy"]
    with pytest.raises(ValueError, match="mismatch"):
        RunStore(tmp_path / "wrong", tmp_path / "saved_partial", {"policy": "changed"}, resume=True)


def write_sources(data, tmp_path):
    import hashlib

    import pyarrow as pa
    import pyarrow.parquet as pq
    from experiments.output_01.portable_v11.brandbridge_output01_v11.embedding_cache import (
        canonical,
    )
    from experiments.output_01.portable_v11.brandbridge_output01_v11.reader import digest
    from experiments.output_01.portable_v11.brandbridge_output01_v11.val_io import seal

    package = tmp_path / "package"
    package.mkdir()
    caches = {}
    for d in data:
        split = d["split"]
        rows = copy.deepcopy(d["rows"])
        for r in rows:
            r.update(raw_caption="Short fixture caption 🪷", hashtags=[], language_group="english")
        pq.write_table(pa.Table.from_pylist(rows), package / (split + ".parquet"))
        ordered = [(r["post_id"], r["input_hash"]) for r in rows]
        identity = {
            "fixture_only": True,
            "split": split,
            "ordered_input_hash": hashlib.sha256(canonical(ordered).encode()).hexdigest(),
            "settings": {
                "dimension": 384,
                "dtype": "float32",
                "pooling": "attention_mask_mean",
                "normalization": "l2",
                "max_length": 128,
            },
            "encoder": {
                "model_id": "intfloat/multilingual-e5-small",
                "encoder_revision": "fd1525a9fd15316a2d503bf26ab031a61d056e98",
                "tokenizer_revision": "fd1525a9fd15316a2d503bf26ab031a61d056e98",
            },
        }
        ident = hashlib.sha256(canonical(identity).encode()).hexdigest()
        root = tmp_path / "cache" / ident / split
        root.mkdir(parents=True)
        (root / "job.json").write_text(canonical(identity))
        np.save(root / "embeddings.npy", d["x"])
        (root / "index.jsonl").write_text(
            "".join(
                json.dumps(
                    {"post_id": r["post_id"], "input_hash": r["input_hash"], "embedding_index": i}
                )
                + "\n"
                for i, r in enumerate(rows)
            )
        )
        complete = {
            "identity": identity,
            "rows": len(rows),
            "files": {
                p.name: {"sha256": digest(p), "bytes": p.stat().st_size} for p in root.iterdir()
            },
        }
        (root / "complete.json").write_text(json.dumps(complete))
        caches[split] = root
    (package / "taxonomy.json").write_text(json.dumps(TAX))
    (package / "membership.csv").write_text("fixture membership")
    (package / "annotation_contract.json").write_text(
        json.dumps({"annotation_policy": DEFAULT["annotation_policy"], "evaluation_weights": False})
    )
    seal(package, {"annotation_policy": DEFAULT["annotation_policy"]})
    return package, caches


def test_cached_loader_rebinds_v11_labels_no_encoder_and_no_test(data, tmp_path):
    from experiments.output_01.portable_v11.brandbridge_output01_v11.head_data import (
        load_split,
        load_training_data,
    )

    package, caches = write_sources(data, tmp_path)
    train, val, tax, refs = load_training_data(package, caches["train"], caches["validation"])
    assert refs["annotation_policy"] == DEFAULT["annotation_policy"]
    assert train["eligible"]["subject_tags"].sum() == 8
    assert val["rows"][0]["word_bucket"] == "<=5"
    assert "raw_caption" not in val["rows"][0]
    with pytest.raises(ValueError, match="Test access"):
        load_split(package, caches["validation"], "test", tax)


def test_fixture_end_to_end_training_comparison_and_selection(data, tmp_path, monkeypatch):
    from experiments.output_01.portable_v11.brandbridge_output01_v11 import comparison
    from experiments.output_01.portable_v11.brandbridge_output01_v11.head_training import run_heads
    from experiments.output_01.portable_v11.brandbridge_output01_v11.val_io import verified

    package, caches = write_sources(data, tmp_path)
    c = copy.deepcopy(DEFAULT)
    c["mlp"].update(max_epochs=1, batch_size=4)
    results = {}
    for kind in ("lr", "mlp"):
        r = run_heads(
            kind,
            package,
            caches["train"],
            caches["validation"],
            tmp_path / "local",
            tmp_path / "runs",
            c,
            execute=True,
            fixture_smoke=True,
            new_run_id=kind + "_fixture",
        )
        assert r["selection_complete"]
        results[kind] = r["save_directory"]
    # All four slots use fixture models; comparison must not refit any of them.
    monkeypatch.setattr(
        "experiments.output_01.portable_v11.brandbridge_output01_v11.head_baselines.fit_baselines",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("fit during comparison")),
    )
    root = comparison.compare(
        package,
        caches["train"],
        caches["validation"],
        {
            "old_lr": results["lr"],
            "old_mlp": results["mlp"],
            "new_lr": results["lr"],
            "new_mlp": results["mlp"],
        },
        tmp_path / "reports",
    )
    report = json.loads((root / "comparison.json").read_text())
    assert report["test_accessed"] is False
    assert report["historical_selection_unchanged"] is True
    assert len(report["summary"]) == 4
    assert report["runs"]["old_lr"]["metrics"]["heads"]["subject_tags"]["n_eval"] == 8
    assert (root / "selected_v11_bundle/manifest.json").is_file()
    assert verified(root)["metadata"]["annotation_policy"] == DEFAULT["annotation_policy"]
    assert (root / "per_label.csv").is_file()


def test_release_notebook_compiles_and_bundle_imports_without_repo(data, tmp_path, monkeypatch):
    import subprocess
    import sys
    from zipfile import ZipFile

    from experiments.output_01.annotation_v11 import training_release

    package, caches = write_sources(data, tmp_path)
    # Builder output guard remains scoped to a disposable private-style root.
    monkeypatch.setattr(training_release, "ROOT", tmp_path)
    (tmp_path / "notebooks/model_experiments").mkdir(parents=True)
    original_run = subprocess.run

    def fixture_run(args, **kwargs):
        if args[0] == "git":
            kwargs["cwd"] = ROOT
        return original_run(args, **kwargs)

    monkeypatch.setattr(training_release.subprocess, "run", fixture_run)
    root = tmp_path / ".local/output_01/annotation_v11"
    result = training_release.build_release(package, root)
    release = Path(result["release"])
    nb = json.loads((release / "BrandBridge_Output01_Annotation_v11_Training.ipynb").read_text())
    for cell in nb["cells"]:
        if cell["cell_type"] == "code":
            compile("".join(cell["source"]), "<cell>", "exec")
    assert "Restart the kernel" not in json.dumps(nb)
    with ZipFile(release / "training_v11.zip") as z:
        assert not any("internal_test" in n or ".env" in n for n in z.namelist())
    code = tmp_path / "standalone"
    with ZipFile(release / "code_bundle.zip") as z:
        assert not any(".env" in n or "/backend/" in n for n in z.namelist())
        z.extractall(code)
    program = "import sys; from brandbridge_output01_v11.head_training import DEFAULT; from brandbridge_output01.head_baselines import ConstantBinary; assert 'transformers' not in sys.modules; assert DEFAULT['annotation_policy']=='complete_within_detailed_finalized_v1.1'"
    import os

    subprocess.run(
        [sys.executable, "-c", program],
        cwd=code,
        env={**os.environ, "PYTHONPATH": str(code)},
        check=True,
        capture_output=True,
        text=True,
    )
