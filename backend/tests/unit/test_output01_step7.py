"""Synthetic-only internal Test fixtures; never open/score the real held-out data."""

import copy
import json
import zipfile
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import torch
from backend.tests.unit.test_output01_step6 import TAX
from backend.tests.unit.test_output01_step6 import case as validation_case
from experiments.output_01.portable.brandbridge_output01 import test_contract as tc
from experiments.output_01.portable.brandbridge_output01 import test_evaluation as te
from experiments.output_01.portable.brandbridge_output01.embedding_cache import atomic_json
from experiments.output_01.portable.brandbridge_output01.head_mlp import MultiTaskMLP
from experiments.output_01.portable.brandbridge_output01.preprocessing import prepare, sha
from experiments.output_01.portable.brandbridge_output01.reader import digest
from experiments.output_01.portable.brandbridge_output01.schema import HEADS
from experiments.output_01.portable.brandbridge_output01.val_io import seal, verified
from experiments.output_01.portable.brandbridge_output01.val_metrics import compute_metrics
from experiments.output_01.portable.brandbridge_output01.val_reports import metric_protocol
from experiments.output_01.step6.release import FILES as STEP6_FILES
from experiments.output_01.step7.release import FILES, notebook

ROOT = Path(__file__).resolve().parents[3]
PORTABLE = ROOT / "experiments/output_01/portable/brandbridge_output01"


@pytest.fixture
def sample():
    return validation_case.__wrapped__()


@pytest.fixture
def source(tmp_path, sample):
    data, p, oracle, thresholds, available, extra = sample
    rows = copy.deepcopy(data["rows"])
    asset = json.loads((ROOT / "experiments/output_01/configs/preprocessing_v1.json").read_text())
    for i, r in enumerate(rows):
        r.update(
            split="test",
            raw_caption="Synthetic fixture cooking caption number " + str(i),
            hashtags=[],
            language_group="english",
            review_metadata=json.dumps({h: {"human_reviewed": False} for h in HEADS}),
        )
        r.update(
            {
                k: v
                for k, v in prepare(r["raw_caption"], [], asset).items()
                if k in ("body", "model_text", "gate_unclear")
            }
        )
        r["input_hash"] = sha(r["model_text"])
        r["gate_reason"] = ""
        for h in HEADS:
            r[h + "_reason"] = "known"
    # Independent unknown head and assessed-empty multilabel examples.
    rows[0]["intent"] = None
    rows[0]["intent_eval_eligible"] = False
    rows[0]["intent_known"] = False
    rows[0]["intent_reason"] = "unknown"
    rows[0]["intent_element_mask"] = [False] * 7
    selected = tmp_path / "selected"
    package = tmp_path / "training"
    test = tmp_path / "protected"
    quarantine = tmp_path / "quarantine"
    for path in (selected, package, test, quarantine):
        path.mkdir()
    for split in ("train", "validation"):
        pq.write_table(
            pa.Table.from_pylist([{"input_hash": "dev_input_" + split}]),
            package / (split + ".parquet"),
        )
    (package / "membership_train_validation.csv").write_text(
        "post_id,creator_id,identity_component_id,split\ndev,dev,dev,train\n"
    )
    atomic_json(package / "taxonomy.json", TAX)
    atomic_json(package / "preprocessing.json", asset)
    atomic_json(
        package / "label_availability.json", {"fixture": True, "unknown": None, "known_empty": []}
    )
    seal(package, {"source_manifest_sha256": "fixture_snapshot"})
    pq.write_table(pa.Table.from_pylist(rows), test / "internal_test.parquet")
    seal(
        test,
        {
            "package_kind": "protected_internal_test",
            "source_manifest_sha256": "fixture_snapshot",
            "rows": len(rows),
        },
    )
    excluded = [
        {
            "post_id": "test_gate",
            "creator_id": "test_gate_creator",
            "identity_component_id": "test_gate_component",
            "split": "test",
            "reason": "gate_category_conflict",
            "gate_unclear": True,
            "gate_reason": "no_letters",
            "category_v1": rows[1]["category_v1"],
            "input_hash": "gated_input",
        },
        {
            "post_id": "dev_quarantine",
            "creator_id": "dev",
            "identity_component_id": "dev",
            "split": "train",
            "reason": "duplicate_conflict",
            "gate_unclear": False,
            "gate_reason": "",
            "category_v1": None,
            "input_hash": "dev",
        },
    ]
    pq.write_table(pa.Table.from_pylist(excluded), quarantine / "quarantine.parquet")
    seal(
        quarantine,
        {
            "package_kind": "local_quarantine",
            "source_manifest_sha256": "fixture_snapshot",
            "rows": 2,
        },
    )
    code = {n: digest(PORTABLE / n) for n in STEP6_FILES[:12]}
    binding = {
        "kind": "mlp",
        "code_sha256": code,
        "versions": {},
        "references": {"package_manifest_sha256": digest(package / "manifest.json")},
    }
    net = MultiTaskMLP({h: len(data["labels"][h]) for h in HEADS})
    torch.save(
        {
            "state_dict": net.state_dict(),
            "labels": data["labels"],
            "parents": {h: v.tolist() for h, v in data["parents"].items()},
            "thresholds": thresholds,
            "status": {h: {"available": True} for h in HEADS},
        },
        selected / "mlp_bundle.pt",
    )
    atomic_json(selected / "thresholds.json", thresholds)
    atomic_json(selected / "taxonomy.json", TAX)
    atomic_json(selected / "config.json", {"fixture": True})
    with zipfile.ZipFile(selected / "inference_code.zip", "w") as z:
        for n in code:
            z.write(PORTABLE / n, "brandbridge_output01/" + n)
    manifest = json.loads((package / "manifest.json").read_text())
    vi = {
        field: manifest["files"][name]["sha256"]
        for field, name in (
            ("annotation_contract_sha256", "label_availability.json"),
            ("preprocessing_sha256", "preprocessing.json"),
            ("taxonomy_sha256", "taxonomy.json"),
            ("split_membership_sha256", "membership_train_validation.csv"),
        )
    }
    vi["encoder_cache_identity"] = {
        "encoder": {
            "encoder_revision": "fd1525a9fd15316a2d503bf26ab031a61d056e98",
            "tokenizer_revision": "fd1525a9fd15316a2d503bf26ab031a61d056e98",
            "files": {},
        },
        "settings": {
            "max_length": 128,
            "dimension": 384,
            "dtype": "float32",
            "pooling": "attention_mask_mean",
            "normalization": "l2",
        },
    }
    s = {
        "selection_id": "fixture_selected",
        "role": "selected_by_post_threshold_validation_point_score",
        "winner": {"run_id": "mlp_fixture", "selectable": True, "failures": []},
        "model_changed": False,
        "thresholds_refitted": False,
        "test_evaluated": False,
        "comparison": {"source": {"protocol": metric_protocol()}},
        "source_binding": binding,
        "validation_identity": vi,
        "training_model_generation": {"model_filename": "mlp_bundle.pt"},
        "identity": {
            "model_sha256": digest(selected / "mlp_bundle.pt"),
            "thresholds_sha256": digest(selected / "thresholds.json"),
        },
    }
    atomic_json(selected / "selection_manifest.json", s)
    seal(selected, {"kind": "frozen_validation_selected_bundle"})
    spec = {
        "snapshot_sha256": "fixture_snapshot",
        "test_manifest_sha256": digest(test / "manifest.json"),
        "quarantine_manifest_sha256": digest(quarantine / "manifest.json"),
        "test_parquet_sha256": digest(test / "internal_test.parquet"),
        "test_rows": len(rows),
        "embedding_dependency_pins": {},
    }
    specfile = tmp_path / "source_spec.json"
    atomic_json(specfile, spec)
    return {
        "rows": rows,
        "data": data,
        "p": p,
        "thresholds": thresholds,
        "available": available,
        "selected": selected,
        "package": package,
        "test": test,
        "quarantine": quarantine,
        "spec": specfile,
        "root": tmp_path,
    }


def frozen(source):
    root = source["root"]
    return tc.freeze_policy(
        source["selected"],
        source["package"],
        source["spec"],
        root / "policy_local",
        root / "policy_output",
    )


def staged(source, policy):
    root = source["root"]
    return tc.stage_test(
        policy,
        source["test"],
        source["quarantine"],
        root / "stage_local",
        root / "stage_output",
        allow_staging=True,
    )


def test_launch_guard_precedes_any_input_read(monkeypatch):
    monkeypatch.setattr(te, "validate_sources", lambda *a: pytest.fail("Test input opened"))
    with pytest.raises(ValueError, match="Explicit"):
        te.evaluate_test(None, None, None, None, None, None, None)
    with pytest.raises(ValueError, match="Explicit"):
        tc.stage_test(None, None, None, None, None)


def test_policy_freeze_does_not_open_test_rows(source, monkeypatch):
    monkeypatch.setattr(
        pq, "read_table", lambda *a, **k: pytest.fail("policy freeze opened Test rows")
    )
    policy = frozen(source)
    p = tc.read_policy(policy)
    assert p["winner"] == "mlp_fixture" and p["candidates"] == ["mlp_fixture"]
    assert not p["test_based_winner_changes_allowed"]


def test_stage_preserves_gate_audit_and_only_test_exclusions(source):
    policy = frozen(source)
    stage = staged(source, policy)
    rows = json.loads((stage / "exclusions.json").read_text())
    audit = json.loads((stage / "source_audit.json").read_text())
    assert len(rows) == 1 and rows[0]["post_id"] == "test_gate"
    assert audit["rule_gated_test_rows"] == audit["gate_source_category_disagreements"] == 1
    assert all("caption" not in k for r in rows for k in r)
    assert set(verified(stage)["files"]) == {
        "internal_test.parquet",
        "exclusions.json",
        "source_audit.json",
    }


def test_changed_selection_or_metric_policy_rejected(source):
    s = source["selected"]
    selected = json.loads((s / "selection_manifest.json").read_text())
    selected["comparison"]["source"]["protocol"]["contract"]["ece_bins"] = 17
    atomic_json(s / "selection_manifest.json", selected)
    seal(s, {"fixture": True})
    with pytest.raises(ValueError, match="metric policy"):
        frozen(source)


def test_source_and_environment_identity_and_isolation(source):
    policy = frozen(source)
    stage = staged(source, policy)
    result = tc.validate_sources(policy, source["selected"], source["package"], stage)
    assert len(result[2]) == 36
    package = source["package"]
    (package / "membership_train_validation.csv").write_text(
        "post_id,creator_id,identity_component_id,split\ndev,creator_0,dev,train\n"
    )
    with pytest.raises(ValueError, match="checksum"):
        tc.validate_sources(policy, source["selected"], package, stage)


def test_test_target_masks_and_weak_reference_parity(source):
    data = te.prepare_test_targets(source["rows"], TAX)
    assert data["split"] == "test" and all(r["split"] == "test" for r in data["rows"])
    assert data["eligible"]["intent"].sum() == 35
    assert data["weak"]["editorial_format"].all()
    contract = {"available": source["available"], "thresholds": source["thresholds"]}
    a = compute_metrics(data, source["p"], contract)
    view = copy.deepcopy(data)
    view["split"] = "validation"
    b = compute_metrics(view, source["p"], contract)
    assert a == b
    assert a["heads"]["intent"]["n_eval"] == 35
    bad = copy.deepcopy(source["rows"])
    bad[0]["category_train_eligible"] = True
    with pytest.raises(ValueError, match="eligibility"):
        te.prepare_test_targets(bad, TAX)


class Backend:
    def __init__(self, fail_after=None):
        self.calls = 0
        self.fail_after = fail_after

    def lengths(self, texts):
        return [5] * len(texts)

    def encode(self, texts):
        self.calls += 1
        if self.fail_after and self.calls >= self.fail_after:
            raise RuntimeError("fixture interruption")
        x = np.zeros((len(texts), 384), np.float32)
        x[:, 0] = 1
        return x


def test_incremental_resume_preserves_chunks_and_rejects_contract_change(source):
    local, remote = source["root"] / "chunk_local", source["root"] / "chunk_remote"
    labels = source["data"]["labels"]
    policy = {"chunk_rows": 10, "batch_size": 10}
    binding = {"labels": labels, "identity": "fixed"}

    def predict(x):
        return {h: np.full((len(x), len(ids)), 0.1) for h, ids in labels.items()}

    with pytest.raises(RuntimeError, match="interruption"):
        te.predict_chunks(
            source["rows"], policy, binding, Backend(fail_after=2), predict, local, remote
        )
    first = digest(remote / "chunks/00000000.npz")
    with pytest.raises(ValueError, match="resume required"):
        te.predict_chunks(source["rows"], policy, binding, Backend(), predict, local, remote)
    backend = Backend()
    p, lengths = te.predict_chunks(
        source["rows"], policy, binding, backend, predict, local, remote, resume=True
    )
    assert backend.calls == 3 and len(lengths) == 36 and p["category"].shape == (36, 14)
    assert digest(remote / "chunks/00000000.npz") == first
    with pytest.raises(ValueError, match="contract mismatch"):
        te.predict_chunks(
            source["rows"],
            policy,
            {**binding, "identity": "changed"},
            backend,
            predict,
            local,
            remote,
            resume=True,
        )


def test_corrupt_committed_chunk_refused(source):
    local, remote = source["root"] / "chunk_local", source["root"] / "chunk_remote"
    labels = source["data"]["labels"]

    def predict(x):
        return {h: np.full((len(x), len(ids)), 0.1) for h, ids in labels.items()}

    te.predict_chunks(
        source["rows"],
        {"chunk_rows": 256, "batch_size": 64},
        {"labels": labels},
        Backend(),
        predict,
        local,
        remote,
    )
    (remote / "chunks/00000000.npz").write_bytes(b"broken")
    with pytest.raises(ValueError, match="hash mismatch"):
        te.predict_chunks(
            source["rows"],
            {"chunk_rows": 256, "batch_size": 64},
            {"labels": labels},
            Backend(),
            predict,
            local,
            remote,
            resume=True,
        )


def test_final_fixture_end_to_end_no_fitting_and_immutable_selection(source, monkeypatch):
    policy = frozen(source)
    stage = staged(source, policy)
    selected_hash = digest(source["selected"] / "manifest.json")
    monkeypatch.setattr(te, "verified_encoder", lambda *a: Backend())
    from experiments.output_01.portable.brandbridge_output01 import head_baselines

    monkeypatch.setattr(
        head_baselines, "fit_baselines", lambda *a, **k: pytest.fail("fitting forbidden")
    )
    root = source["root"]
    report = te.evaluate_test(
        policy,
        source["selected"],
        source["package"],
        stage,
        root / "encoder",
        root / "evaluation_local",
        root / "evaluation_remote",
        execute=True,
    )
    verified(report)
    metrics = json.loads((report / "metrics_test.json").read_text())
    assert metrics["evaluation_scope"] == "proxy-label internal Test"
    assert metrics["count_reconciliation"]["internal_test_total"] == 37
    assert metrics["count_reconciliation"]["rule_gated_rows"] == 1
    assert metrics["heads"]["intent"]["n_eval"] == 35
    assert metrics["strata"]["human_reviewed"]["heads"]["category"]["n_eval"] == 0
    assert metrics["strata"]["weak_reference"]["heads"]["editorial_format"]["n_eval"] == 36
    table = pq.read_table(report / "predictions_test.parquet")
    assert table.num_rows == 36 and set(table["split"].to_pylist()) == {"test"}
    text = (report / "report_test.html").read_text()
    assert "Synthetic fixture cooking caption" not in text and "private_post_" not in text
    assert digest(source["selected"] / "manifest.json") == selected_hash
    assert not metrics["selection_use"] and not metrics["external_unseen_accessed"]
    monkeypatch.setattr(
        te, "verified_encoder", lambda *a: pytest.fail("completed run encoded again")
    )
    assert (
        te.evaluate_test(
            policy,
            source["selected"],
            source["package"],
            stage,
            root / "encoder",
            root / "evaluation_local",
            root / "evaluation_remote",
            execute=True,
        )
        == report
    )


def test_frozen_model_predicts_without_encoder_and_parent_constraints(source):
    s = tc.selected_identity(source["selected"])
    labels, parents = source["data"]["labels"], source["data"]["parents"]
    predict, thresholds, available = te.load_predictor(source["selected"], s, labels, parents)
    p = predict(np.ones((2, 384), np.float32))
    assert all(available.values()) and thresholds == source["thresholds"]
    predicted = np.argmax(p["category"], axis=1)
    for i in range(2):
        assert np.all(p["subcategory"][i, parents["subcategory"] != predicted[i]] == 0)


def test_notebook_launch_and_download_disabled_and_static():
    nb = notebook("fixture", "code", "pins", "spec")
    code = []
    for c in nb["cells"]:
        if c["cell_type"] == "code":
            assert c["execution_count"] is None and c["outputs"] == []
            text = "".join(c["source"])
            compile(text, "<fixture>", "exec")
            code.append(text)
    text = "\n".join(code)
    assert "RUN_FINAL_EVALUATION=False" in text and "ALLOW_MODEL_DOWNLOAD=False" in text
    assert "FREEZE_EVALUATION_POLICY=False" in text and "RESUME=False" in text
    assert "train-lr" not in text and "train-mlp" not in text
    assert len(FILES) == len(set(FILES)) == 24


@pytest.mark.parametrize("field", ["post_id", "creator_id", "identity_component_id"])
def test_overlap_with_development_is_refused_before_inference(source, monkeypatch, field):
    policy = frozen(source)
    stage = staged(source, policy)
    original = pq.read_table

    def read(path, *args, **kwargs):
        table = original(path, *args, **kwargs)
        if Path(path) == stage / "internal_test.parquet":
            rows = table.to_pylist()
            rows[0][field] = "dev"
            return pa.Table.from_pylist(rows)
        return table

    monkeypatch.setattr(tc.pq, "read_table", read)
    with pytest.raises(ValueError, match="identity leakage"):
        tc.validate_sources(policy, source["selected"], source["package"], stage)


def test_model_input_duplicates_across_split_refused(source, monkeypatch):
    policy = frozen(source)
    stage = staged(source, policy)
    original = pq.read_table

    def read(path, *args, **kwargs):
        table = original(path, *args, **kwargs)
        if Path(path) == stage / "internal_test.parquet":
            rows = table.to_pylist()
            rows[0]["input_hash"] = "dev_input_train"
            return pa.Table.from_pylist(rows)
        return table

    monkeypatch.setattr(tc.pq, "read_table", read)
    with pytest.raises(ValueError, match="duplicate crosses"):
        tc.validate_sources(policy, source["selected"], source["package"], stage)


def test_environment_and_corrupt_selected_model_refused(source):
    selected = source["selected"]
    s = json.loads((selected / "selection_manifest.json").read_text())
    s["source_binding"]["versions"] = {"numpy": "0.0.invalid"}
    atomic_json(selected / "selection_manifest.json", s)
    seal(selected, {"fixture": True})
    policy = frozen(source)
    stage = staged(source, policy)
    with pytest.raises(ValueError, match="environment mismatch"):
        tc.validate_sources(policy, selected, source["package"], stage)
    (selected / "mlp_bundle.pt").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        tc.selected_identity(selected)


def test_encoder_hash_mismatch_stops_before_model_loading(source):
    root = source["root"] / "encoder"
    root.mkdir()
    (root / "model.safetensors").write_bytes(b"fixture only")
    policy = {"encoder": {"encoder": {"files": {"model.safetensors": {"sha256": "wrong"}}}}}
    with pytest.raises(ValueError, match="encoder/tokenizer artifact"):
        te.verified_encoder(root, policy, "cpu")


def test_full_final_resume_uses_completed_predictions_without_reencoding(source, monkeypatch):
    policy = frozen(source)
    stage = staged(source, policy)
    root = source["root"]
    first_backend = Backend()
    monkeypatch.setattr(te, "verified_encoder", lambda *a: first_backend)
    real_report = te.export_test_report
    monkeypatch.setattr(
        te,
        "export_test_report",
        lambda *a: (_ for _ in ()).throw(RuntimeError("fixture report interruption")),
    )
    args = (
        policy,
        source["selected"],
        source["package"],
        stage,
        root / "encoder",
        root / "eval_local",
        root / "eval_remote",
    )
    with pytest.raises(RuntimeError, match="report interruption"):
        te.evaluate_test(*args, execute=True)
    assert first_backend.calls == 1
    marker = next((root / "eval_remote").glob("evaluations/*/chunks/*.complete.json"))
    prior = digest(marker)
    next_backend = Backend(fail_after=1)
    monkeypatch.setattr(te, "verified_encoder", lambda *a: next_backend)
    monkeypatch.setattr(te, "export_test_report", real_report)
    result = te.evaluate_test(*args, execute=True, resume=True)
    verified(result)
    assert next_backend.calls == 0 and digest(marker) == prior
    events = [
        json.loads(p.read_text())["event"] for p in (root / "eval_remote/events").glob("*.json")
    ]
    assert "internal_test_failed" in events and "internal_test_completed" in events
