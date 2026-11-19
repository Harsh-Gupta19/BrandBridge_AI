"""Only tiny synthetic frozen-vector fixtures. No real caption model fitting."""

import copy
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest
import torch
from experiments.output_01.portable.brandbridge_output01.head_baselines import (
    ConstantBinary,
    baseline_probabilities,
    fit_baselines,
)
from experiments.output_01.portable.brandbridge_output01.head_data import (
    prepare_targets,
    taxonomy_info,
)
from experiments.output_01.portable.brandbridge_output01.head_hierarchy import (
    constrain,
    style_predictions,
)
from experiments.output_01.portable.brandbridge_output01.head_metrics import (
    evaluate,
    tune_thresholds,
)
from experiments.output_01.portable.brandbridge_output01.head_mlp import (
    MultiTaskMLP,
    masked_loss,
    tensor_batch,
    training_weights,
)
from experiments.output_01.portable.brandbridge_output01.head_training import (
    DEFAULT,
    RunStore,
    run_lr,
    run_mlp,
)
from experiments.output_01.portable.brandbridge_output01.schema import HEADS

ROOT = Path(__file__).resolve().parents[3]
TAX = json.loads((ROOT / "experiments/output_01/taxonomies/user_taxonomy_v1_0.json").read_text())


@pytest.fixture
def data():
    labels, parents = taxonomy_info(TAX)
    result = []
    for split in ("train", "validation"):
        rows = []
        for i in range(12):
            c = i % 2
            sub = int(np.flatnonzero(parents["subcategory"] == c)[0])
            tags = np.flatnonzero((parents["subject_tags"] == c) | (parents["subject_tags"] < 0))
            r = {
                "post_id": split + str(i),
                "creator_id": split + str(i),
                "identity_component_id": split + str(i),
                "split": split,
                "gate_unclear": False,
                "reason": "",
                "category_v1": labels["category"][c],
                "subcategory_v1": labels["subcategory"][sub],
                "subject_tag_ids": [labels["subject_tags"][tags[0]]] if i % 3 else [],
                "editorial_format": [labels["editorial_format"][0]] if i % 3 else [],
                "intent": labels["intent"][i % 2],
                "label_provenance": json.dumps(
                    {
                        h: {
                            "reference_status": "provisional_weak_reference"
                            if h in ("editorial_format", "subject_tags")
                            else "provisional_proxy"
                        }
                        for h in HEADS
                    }
                ),
            }
            for h in HEADS:
                r[h + "_known"] = True
                r[h + "_train_eligible"] = split == "train"
                r[h + "_eval_eligible"] = split == "validation"
                r[h + "_human_eval_eligible"] = False
                r[h + "_cleaner_proxy_eligible"] = split == "validation"
                r[h + "_element_mask"] = (
                    ((parents[h] < 0) | (parents[h] == c)).tolist()
                    if h in parents
                    else [True] * len(labels[h])
                )
            rows.append(r)
        dataset = prepare_targets(rows, TAX, split)
        rng = np.random.default_rng(11)
        x = rng.normal(size=(12, 384)).astype(np.float32)
        x /= np.linalg.norm(x, axis=1, keepdims=True)
        dataset["x"] = x
        result.append(dataset)
    torch.set_num_threads(1)
    return result


def test_model_shapes_and_finite_masked_losses(data):
    train, _ = data
    model = MultiTaskMLP({h: len(train["labels"][h]) for h in HEADS})
    batch = tensor_batch(train, np.arange(4), "cpu")
    w, _ = training_weights(train)
    logits = model(batch["x"])
    assert [v.shape[1] for v in logits.values()] == [14, 74, 90, 16, 7]
    loss, counts, _ = masked_loss(
        logits,
        batch,
        {h: torch.tensor(v) for h, v in w.items()},
        torch.tensor(train["parents"]["subcategory"]),
    )
    assert torch.isfinite(loss) and counts["category"] == 4
    loss.backward()
    assert all(p.grad is None or torch.isfinite(p.grad).all() for p in model.parameters())
    for h in HEADS:
        batch["eligible"][h][:] = False
    loss, counts, _ = masked_loss(
        model(batch["x"]),
        batch,
        {h: torch.tensor(v) for h, v in w.items()},
        torch.tensor(train["parents"]["subcategory"]),
    )
    assert loss.item() == 0 and sum(counts.values()) == 0


def test_unobserved_negative_does_not_change_loss(data):
    train, _ = data
    batch = tensor_batch(train, np.array([0]), "cpu")
    model = MultiTaskMLP({h: len(train["labels"][h]) for h in HEADS})
    model.eval()
    logits = model(batch["x"])
    weights, _ = training_weights(train)
    w = {h: torch.tensor(v) for h, v in weights.items()}
    parent = torch.tensor(train["parents"]["subcategory"])
    base = masked_loss(logits, batch, w, parent)[0]
    unknown = ~batch["mask"]["subject_tags"]
    changed = {h: v.clone() for h, v in logits.items()}
    changed["subject_tags"][unknown] = 10000
    assert torch.allclose(base, masked_loss(changed, batch, w, parent)[0])
    changed["subject_tags"][0, 0] = float("nan")
    with pytest.raises(ValueError, match="nonfinite"):
        masked_loss(changed, batch, w, parent)


def test_true_parent_conflicts_fail(data):
    train, _ = data
    rows = copy.deepcopy(train["rows"])
    parents = train["parents"]["subject_tags"]
    wrong = np.flatnonzero(parents == 1)[0]
    rows[0]["subject_tag_ids"] = [train["labels"]["subject_tags"][wrong]]
    with pytest.raises(ValueError, match="parent"):
        prepare_targets(rows, TAX, "train")
    rows = copy.deepcopy(train["rows"])
    rows[0]["category_v1"] = None
    rows[0]["category_known"] = False
    rows[0]["category_train_eligible"] = False
    rows[0]["category_element_mask"] = [False] * 14
    with pytest.raises(ValueError, match="parent"):
        prepare_targets(rows, TAX, "train")


def test_train_only_weights_and_lr_constants_mapping(data):
    train, val = data
    with pytest.raises(ValueError):
        training_weights(val)
    with pytest.raises(ValueError):
        fit_baselines(val, DEFAULT["lr"])
    bundle = fit_baselines(train, {**DEFAULT["lr"], "max_iter": 200})
    raw = baseline_probabilities(bundle, val["x"])
    assert all(raw[h].shape == (12, len(train["labels"][h])) for h in HEADS)
    assert np.all(raw["category"][:, 2:] == 0)
    assert any(isinstance(e, ConstantBinary) for e in bundle["estimators"]["subject_tags"])
    assert bundle["status"]["category"]["unsupported_labels"]
    train["eligible"]["intent"][:] = False
    bundle = fit_baselines(train, DEFAULT["lr"])
    assert not bundle["status"]["intent"]["available"]


def test_predicted_parent_applied_and_oracle_separate(data):
    train, val = data
    raw = {h: np.zeros((12, len(train["labels"][h]))) for h in HEADS}
    raw["category"][:, 1] = 1
    raw["subcategory"][:] = 1
    raw["subject_tags"][:] = 0.9
    available = {h: True for h in HEADS}
    p = constrain(raw, train["labels"], train["parents"], available)
    assert np.all(p["subject_tags"][:, train["parents"]["subject_tags"] == 0] == 0)
    assert np.all(p["subcategory"][:, train["parents"]["subcategory"] != 1] == 0)
    oracle = constrain(
        raw, train["labels"], train["parents"], available, oracle_parent=val["y"]["category"]
    )
    assert not np.array_equal(p["subcategory"], oracle["subcategory"])


def test_style_cap_tie_and_threshold_grid(data):
    train, val = data
    ids = ["z", "a", "b"]
    assert style_predictions(np.array([[0.9, 0.9, 0.9]]), np.array([0.5] * 3), ids).tolist() == [
        [False, True, True]
    ]
    p = {h: np.full((12, len(train["labels"][h])), 0.8) for h in HEADS}
    thresholds, details = tune_thresholds(p, val, {h: True for h in HEADS})
    assert all(t == 0.5 for values in thresholds.values() for t in values)
    # Explicit 24 eligible positives and a flat optimum across thresholds <=.8.
    expanded = copy.deepcopy(val)
    for key in ("y", "mask", "eligible", "human", "cleaner", "weak"):
        for h in HEADS:
            expanded[key][h] = np.concatenate([val[key][h]] * 3, axis=0)
    expanded["y"]["editorial_format"][:, 0] = 1
    p = {h: np.full((36, len(train["labels"][h])), 0.8) for h in HEADS}
    thresholds, _ = tune_thresholds(p, expanded, {h: True for h in HEADS})
    assert thresholds["editorial_format"][0] == 0.8
    with pytest.raises(ValueError):
        tune_thresholds(p, train, {h: True for h in HEADS})


def test_primary_missing_unavailable_and_provenance_strata(data):
    train, val = data
    p = {h: np.full((12, len(train["labels"][h])), 0.1) for h in HEADS}
    available = {h: True for h in HEADS}
    metrics = evaluate(p, val, available)
    assert metrics["strata"]["human_reviewed"]["heads"]["category"]["n_eval"] == 0
    assert metrics["primary"]["combined_score"] is not None
    available["intent"] = False
    assert evaluate(p, val, available)["primary"]["combined_score"] is None
    val["human"]["category"][0] = True
    assert evaluate(p, val, available)["primary"]["heads"]["category"]["n_eval"] == 11


def test_checkpoint_generations_and_binding_refusal(tmp_path):
    store = RunStore(tmp_path / "local", tmp_path / "drive", {"key": "fixture"})
    (store.local / "state.txt").write_text("first")
    store.commit(["state.txt"], {"stage": "working"})
    (store.remote / "generations/000002").mkdir()
    (store.remote / "generations/000002/partial").write_text("interrupted")
    restored = RunStore(tmp_path / "restored", store.remote, {"key": "fixture"}, resume=True)
    assert restored.restored("state.txt").read_text() == "first"
    (restored.local / "state.txt").write_text("second")
    restored.commit(["state.txt"], {"stage": "complete"})
    assert restored.generation == 3
    with pytest.raises(ValueError, match="mismatch"):
        RunStore(tmp_path / "wrong", store.remote, {"key": "other"}, resume=True)


def test_mlp_exact_epoch_resume(data, tmp_path):
    train, val = data
    config = copy.deepcopy(DEFAULT)
    config["mlp"].update(max_epochs=2, patience=5, batch_size=4)
    full = RunStore(tmp_path / "full", tmp_path / "full_remote", {"fixture": "same"})
    run_mlp(train, val, config, full)
    part = RunStore(tmp_path / "part", tmp_path / "part_remote", {"fixture": "same"})
    run_mlp(train, val, config, part, stop_after_epoch=0)
    resumed = RunStore(tmp_path / "restored", part.remote, {"fixture": "same"}, resume=True)
    run_mlp(train, val, config, resumed, resume=True)
    a = torch.load(full.restored("mlp_checkpoint.pt"), weights_only=False, map_location="cpu")
    b = torch.load(resumed.restored("mlp_checkpoint.pt"), weights_only=False, map_location="cpu")
    assert a["history"] == b["history"]
    assert all(torch.equal(a["model"][k], b["model"][k]) for k in a["model"])
    manifest = json.loads(resumed.restored("selection.json").read_text())
    assert manifest["primary_parent_policy"] == "predicted"


def test_all_unsupervised_batches_skip_optimizer(data, tmp_path):
    train, val = data
    for h in HEADS:
        train["eligible"][h][:] = False
    config = copy.deepcopy(DEFAULT)
    config["mlp"].update(max_epochs=1, batch_size=4)
    store = RunStore(tmp_path / "local", tmp_path / "remote", {"fixture": True})
    result = run_mlp(train, val, config, store)
    history = json.loads(store.restored("history.json").read_text())
    assert history[0]["optimizer_steps"] == 0 and history[0]["skipped_unsupervised_batches"] == 3
    assert result["combined_score"] is None


def test_lr_bundle_output_validity(data, tmp_path):
    from experiments.output_01.portable.brandbridge_output01.head_predict import predict_lr

    train, val = data
    store = RunStore(tmp_path / "local", tmp_path / "remote", {"fixture": True})
    result = run_lr(train, val, DEFAULT, store)
    import joblib

    bundle = joblib.load(store.restored("lr_bundle.joblib"))
    rows, p = predict_lr(bundle, val["x"])
    assert len(rows) == 12 and all(len(row["editorial_format"]) <= 2 for row in rows)
    for row in rows:
        for h, value in row.items():
            assert (
                all(v in train["labels"][h] for v in value)
                if isinstance(value, list)
                else value is None or value in train["labels"][h]
            )
    assert result["checkpoint_fixed_0_5_score"] is not None
    assert result["oracle_parent_secondary"]["parent_policy"].startswith("oracle")


def write_fixture_sources(data, tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq
    from experiments.output_01.audit import canonical, digest

    train, val = data
    package = tmp_path / "package"
    package.mkdir()
    caches = {}
    for dataset in (train, val):
        split = dataset["split"]
        rows = copy.deepcopy(dataset["rows"])
        for row in rows:
            row["input_hash"] = hashlib.sha256(row["post_id"].encode()).hexdigest()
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
        cacheid = hashlib.sha256(canonical(identity).encode()).hexdigest()
        root = tmp_path / "cache" / cacheid / split
        root.mkdir(parents=True)
        (root / "job.json").write_text(canonical(identity))
        np.save(root / "embeddings.npy", dataset["x"])
        with (root / "index.jsonl").open("w") as f:
            for i, row in enumerate(rows):
                f.write(
                    json.dumps(
                        {
                            "post_id": row["post_id"],
                            "input_hash": row["input_hash"],
                            "embedding_index": i,
                        }
                    )
                    + "\n"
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
    (package / "membership_train_validation.csv").write_text("fixture membership")
    (package / "manifest.json").write_text(
        json.dumps(
            {
                "files": {
                    p.name: {"sha256": digest(p), "bytes": p.stat().st_size}
                    for p in package.iterdir()
                }
            }
        )
    )
    return package, caches


def test_cached_loader_and_full_fixture_cli(data, tmp_path):
    from experiments.output_01.portable.brandbridge_output01.head_data import load_training_data
    from experiments.output_01.portable.brandbridge_output01.head_training import run_heads

    package, caches = write_fixture_sources(data, tmp_path)
    train, val, _, refs = load_training_data(package, caches["train"], caches["validation"])
    assert len(train["x"]) == len(val["x"]) == 12 and refs["train"]["max_length"] == 128
    with pytest.raises(ValueError, match="explicit"):
        run_heads(
            "lr",
            package,
            caches["train"],
            caches["validation"],
            tmp_path / "stage",
            tmp_path / "save",
        )
    result = run_heads(
        "lr",
        package,
        caches["train"],
        caches["validation"],
        tmp_path / "stage",
        tmp_path / "save",
        execute=True,
        fixture_smoke=True,
    )
    assert result["selection_complete"] and not result["test_evaluated"]
    repeated = run_heads(
        "lr",
        package,
        caches["train"],
        caches["validation"],
        tmp_path / "stage2",
        tmp_path / "save",
        execute=True,
        resume_run_id=result["run_id"],
        fixture_smoke=True,
    )
    assert repeated["resumed_complete"]
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/train_output_01_heads.py"),
            "audit-inputs",
            "--package",
            str(package),
            "--train-cache",
            str(caches["train"]),
            "--validation-cache",
            str(caches["validation"]),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(proc.stdout)["rows"] == {"train": 12, "validation": 12}


def test_order_mismatch_even_when_file_checksum_updated(data, tmp_path):
    from experiments.output_01.audit import digest
    from experiments.output_01.portable.brandbridge_output01.head_data import load_training_data

    package, caches = write_fixture_sources(data, tmp_path)
    root = caches["train"]
    index = (root / "index.jsonl").read_text().splitlines()
    (root / "index.jsonl").write_text("\n".join(reversed(index)) + "\n")
    complete = json.loads((root / "complete.json").read_text())
    complete["files"]["index.jsonl"]["sha256"] = digest(root / "index.jsonl")
    (root / "complete.json").write_text(json.dumps(complete))
    with pytest.raises(ValueError, match="order"):
        load_training_data(package, caches["train"], caches["validation"])


def test_heads_release_has_no_encoder_and_portable_custom_classes(data, tmp_path, monkeypatch):
    import yaml
    from experiments.output_01.audit import digest
    from experiments.output_01.step5.release import FILES, run

    package, _ = write_fixture_sources(data, tmp_path)
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "step5": {
                    "training_package": str(package),
                    "training_manifest_sha256": digest(package / "manifest.json"),
                    "output_env": "HEADS_TEST_RELEASE",
                }
            }
        )
    )
    monkeypatch.setenv("HEADS_TEST_RELEASE", str(tmp_path / "release"))
    out, passed = run(config)
    assert passed
    manifest = json.loads((out / "manifest.json").read_text())
    assert (
        manifest["isolated_import_and_custom_serialization_passed"]
        and not manifest["encoder_imported_in_smoke"]
    )
    with zipfile.ZipFile(out / "code_bundle.zip") as z:
        assert set(z.namelist()) == {"brandbridge_output01/" + n for n in FILES}
        assert not any(n.endswith(("embedding_runtime.py", "embeddings.py")) for n in z.namelist())
    notebook = json.loads((out / "BrandBridge_Output01_Heads_Training.ipynb").read_text())
    for cell in notebook["cells"]:
        if cell["cell_type"] == "code":
            compile("".join(cell["source"]), "<heads>", "exec")
            assert cell["execution_count"] is None and not cell["outputs"]


def test_constant_single_class_and_convergence_record(data):
    train, _ = data
    train["eligible"]["category"][1:] = False
    bundle = fit_baselines(train, {**DEFAULT["lr"], "max_iter": 1, "tol": 1e-15})
    probabilities = baseline_probabilities(bundle, train["x"])
    assert bundle["status"]["category"]["constant"]
    assert np.all(probabilities["category"][:, 0] == 1)
    assert np.all(probabilities["category"][:, 1:] == 0)
    assert bundle["warnings"] and all("message" in row for row in bundle["warnings"])


def test_large_finite_unsupervised_logits_return_safe_zero(data):
    train, _ = data
    batch = tensor_batch(train, np.arange(4), "cpu")
    w, _ = training_weights(train)
    for h in HEADS:
        batch["eligible"][h][:] = False
    logits = {h: torch.full((4, len(train["labels"][h])), 3e38, requires_grad=True) for h in HEADS}
    loss, counts, _ = masked_loss(
        logits,
        batch,
        {h: torch.tensor(v) for h, v in w.items()},
        torch.tensor(train["parents"]["subcategory"]),
    )
    assert torch.isfinite(loss) and loss.item() == 0 and sum(counts.values()) == 0


def test_unknown_parent_preserves_complete_cross_cutting_supervision(data):
    train, _ = data
    rows = copy.deepcopy(train["rows"][:1])
    row = rows[0]
    row["category_v1"] = None
    row["category_known"] = False
    row["category_train_eligible"] = False
    row["category_element_mask"] = [False] * 14
    row["subcategory_v1"] = None
    row["subcategory_known"] = False
    row["subcategory_train_eligible"] = False
    row["subcategory_element_mask"] = [False] * 74
    cross = int(np.flatnonzero(train["parents"]["subject_tags"] < 0)[0])
    row["subject_tag_ids"] = [train["labels"]["subject_tags"][cross]]
    row["subject_tags_element_mask"] = (train["parents"]["subject_tags"] < 0).tolist()
    parsed = prepare_targets(rows, TAX, "train")
    assert parsed["eligible"]["subject_tags"][0] and parsed["y"]["subject_tags"][0, cross] == 1
    assert not parsed["eligible"]["category"][0] and not parsed["eligible"]["subcategory"][0]


def test_lr_subcategory_fits_only_true_parent_children(data):
    train, _ = data
    bundle = fit_baselines(train, DEFAULT["lr"])
    assert isinstance(bundle["estimators"]["subcategory"], dict)
    for parent, estimator in bundle["estimators"]["subcategory"].items():
        if estimator is not None:
            assert np.all(train["parents"]["subcategory"][estimator.classes_.astype(int)] == parent)


def test_head_notebook_repairs_observed_colab_auxiliary_conflicts():
    from experiments.output_01.step5.release import notebook

    nb = notebook("fixture", "a" * 64, "b" * 64, "c" * 64)
    installer = next(
        "".join(c["source"])
        for c in nb["cells"]
        if c["cell_type"] == "code" and 'pip", "install' in "".join(c["source"])
    )
    for item in ("torchvision", "fastai", "timm", "jedi==0.19.2", "numba==0.61.2"):
        assert item in installer
    compile(installer, "<head-installer>", "exec")
