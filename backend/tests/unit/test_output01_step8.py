"""Portable inference fixtures only: no live DB, public download or real captions."""

import json
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest
from backend.tests.unit.test_output01_step6 import case as validation_case
from backend.tests.unit.test_output01_step7 import source as selected_source
from experiments.output_01.portable.brandbridge_output01 import inference_bundle as ib
from experiments.output_01.portable.brandbridge_output01 import inference_runtime as ir
from experiments.output_01.portable.brandbridge_output01.embedding_cache import atomic_json
from experiments.output_01.portable.brandbridge_output01.embedding_runtime import (
    MODEL_FILES,
    MODEL_ID,
    WEIGHTS_SHA256,
)
from experiments.output_01.portable.brandbridge_output01.inference_schema import (
    InputRecord,
    Output01Row,
    read_outputs,
    write_outputs,
)
from experiments.output_01.portable.brandbridge_output01.preprocessing import prepare
from experiments.output_01.portable.brandbridge_output01.reader import digest
from experiments.output_01.portable.brandbridge_output01.val_io import seal, verified

from app.ml.inference.output01 import Output01Adapter
from app.services.output01_inference import Output01InferenceService

ROOT = Path(__file__).resolve().parents[3]
PORTABLE = ROOT / "experiments/output_01/portable/brandbridge_output01"


@pytest.fixture
def source(tmp_path):
    source = selected_source.__wrapped__(tmp_path, validation_case.__wrapped__())
    package = source["package"]
    with zipfile.ZipFile(package / "code_bundle.zip", "w") as z:
        z.write(PORTABLE / "preprocessing.py", "brandbridge_output01/preprocessing.py")
    seal(package, {"source_manifest_sha256": "fixture_snapshot"})
    selected = source["selected"]
    s = json.loads((selected / "selection_manifest.json").read_text())
    s["source_binding"]["references"]["package_manifest_sha256"] = digest(package / "manifest.json")
    job = s["validation_identity"]["encoder_cache_identity"]
    job["encoder"].update(
        model_id=MODEL_ID,
        files={
            n: {"sha256": WEIGHTS_SHA256 if n == "model.safetensors" else "a" * 64, "bytes": 1}
            for n in MODEL_FILES
        },
    )
    job["implementation"] = {"embedding_runtime.py": digest(PORTABLE / "embedding_runtime.py")}
    atomic_json(selected / "selection_manifest.json", s)
    seal(selected, {"fixture": True})
    return source


@pytest.fixture
def packaged(source):
    return ib.package_bundle(source["selected"], source["package"], source["root"] / "bundles")


class Encoder:
    def __init__(self):
        self.texts = []

    def lengths(self, texts):
        return [200 if "long" in t else 12 for t in texts]

    def encode(self, texts):
        self.texts.extend(texts)
        x = np.zeros((len(texts), 384), np.float32)
        x[:, 0] = 1
        return x


@pytest.fixture
def loaded(packaged, source, monkeypatch):
    original = ib.importlib.metadata.version
    monkeypatch.setattr(
        ib.importlib.metadata, "version", lambda n: ib.RUNTIME_PINS.get(n) or original(n)
    )
    monkeypatch.setattr(ib, "check_encoder", lambda *a: None)
    encoder = Encoder()
    monkeypatch.setattr(ir, "_load_backend", lambda *a: encoder)
    model = ir.load_bundle(packaged, encoder_root=source["root"] / "fixture_encoder")
    return model, encoder


def test_package_integrity_exact_assets_and_preserved_sources(packaged, source):
    assert digest(packaged / "mlp_bundle.pt") == digest(source["selected"] / "mlp_bundle.pt")
    assert digest(packaged / "thresholds.json") == digest(source["selected"] / "thresholds.json")
    assert digest(packaged / "preprocessing.json") == digest(
        source["package"] / "preprocessing.json"
    )
    assert not any("test" in n for n in verified(packaged)["files"])
    with zipfile.ZipFile(packaged / "runtime_code.zip") as z:
        assert set(z.namelist()) == {"brandbridge_output01/" + n for n in ib.FILES}
    assert (
        ib.package_bundle(source["selected"], source["package"], source["root"] / "bundles")
        == packaged
    )


def test_rule_gate_never_calls_model_or_encoder(loaded):
    model, encoder = loaded
    rows = ir.predict_batch(
        model, [{"post_id": "g", "creator_id": "creator", "caption": "🔥🔥 #ad #viral"}]
    )
    row = rows[0]
    assert row.category == "Unclear" and row.label_source == "RULE" and row.record_status == "gated"
    assert (
        row.category_confidence is None
        and row.subcategory_confidence is None
        and row.intent_confidence is None
    )
    assert set(row.head_execution_status.values()) == {"not_executed"}
    assert (
        row.truncated is None
        and not row.encoder_input_used
        and encoder.texts == []
        and model.head is None
    )


def test_unicode_preprocessing_exact_input_and_truncation(loaded):
    model, encoder = loaded
    records = [
        {
            "post_id": "p0",
            "creator_id": "c",
            "caption": "नमस्ते दोस्तों 👩🏽‍🍳👩🏽‍🍳 #recipes",
            "stored_hashtags": ["VIRAL"],
        },
        {"post_id": "p1", "creator_id": "c", "caption": "long bilingual खाना caption"},
    ]
    rows = ir.predict_batch(model, records, prediction_run_id="fixture_run")
    assert all(r.record_status == "completed" for r in rows)
    expected = prepare(records[0]["caption"], records[0]["stored_hashtags"], model.asset)[
        "model_text"
    ]
    assert encoder.texts[0] == rows[0].model_text == expected
    assert (
        rows[1].truncated
        and rows[1].token_count_before_truncation == 200
        and rows[1].tokens_used == 128
    )
    assert rows[0].subcategory.startswith(rows[0].category + " > ")
    assert len(rows[0].editorial_format) <= 2
    assert set(rows[0].subject_tags) <= set(model.labels["subject_tags"])
    assert rows[0].true_subject_tags is None and not rows[0].true_label_known["subject_tags"]


def test_unknown_versus_known_empty_and_masks(loaded):
    model, _ = loaded
    records = [
        {"post_id": "u", "creator_id": "c", "caption": "An informative recipe"},
        {
            "post_id": "e",
            "creator_id": "c",
            "caption": "Another informative recipe",
            "true_category": "Food & cooking",
            "true_subject_tags": [],
            "true_editorial_format": [],
            "true_label_known": {"category": True, "subject_tags": True, "editorial_format": True},
        },
    ]
    rows = ir.predict_batch(model, records)
    assert rows[0].true_subject_tags is None and rows[0].true_label_masks["subject_tags"] is None
    assert (
        rows[1].true_subject_tags == []
        and rows[1].annotation_status["subject_tags"] == "known_empty"
    )
    assert rows[1].true_label_known["subject_tags"] and any(
        rows[1].true_label_masks["subject_tags"]
    )
    assert not all(rows[1].true_label_masks["subject_tags"])
    assert rows[1].true_editorial_format == [] and all(rows[1].true_label_masks["editorial_format"])


def test_invalid_records_and_duplicates_preserve_order(loaded):
    model, _ = loaded
    records = [
        {"post_id": "same", "creator_id": "c", "caption": "First"},
        None,
        {"post_id": "same", "creator_id": "c", "caption": "Second"},
        {"post_id": "ok", "creator_id": "c", "caption": "Proper caption"},
        {"post_id": "bad", "creator_id": "c", "caption": 123},
    ]
    rows = ir.predict_batch(model, records)
    assert len(rows) == len(records) and [r.input_index for r in rows] == list(range(5))
    assert [r.record_status for r in rows] == [
        "invalid_input",
        "invalid_input",
        "invalid_input",
        "completed",
        "invalid_input",
    ]
    assert all(
        r.category is None and r.label_source is None
        for r in rows
        if r.record_status == "invalid_input"
    )


def test_true_parent_conflicts_and_legacy_style_are_invalid(loaded):
    model, _ = loaded
    records = [
        {
            "post_id": "a",
            "creator_id": "c",
            "caption": "Food content",
            "true_category": "Food & cooking",
            "true_subcategory": model.names["subcategory"][
                int(np.flatnonzero(model.parents["subcategory"] == 1)[0])
            ],
        },
        {
            "post_id": "b",
            "creator_id": "c",
            "caption": "Food content",
            "original_style": "instructional",
        },
        {
            "post_id": "c",
            "creator_id": "c",
            "caption": "Food content",
            "true_editorial_format": [],
            "true_label_known": {"editorial_format": "false"},
        },
    ]
    assert all(r.record_status == "invalid_input" for r in ir.predict_batch(model, records))


def test_csv_parquet_null_list_unicode_and_formula_roundtrip(loaded, tmp_path):
    model, _ = loaded
    rows = ir.predict_batch(
        model,
        [
            {"post_id": "=not_a_formula", "creator_id": "नमस्ते", "caption": "#viral 🔥"},
            {
                "post_id": "null",
                "creator_id": "c",
                "caption": "नया खाना",
                "true_editorial_format": [],
                "true_label_known": {"editorial_format": True},
            },
        ],
        prediction_run_id="roundtrip",
    )
    destination = write_outputs(rows, tmp_path / "exports")
    a = [r.model_dump() for r in read_outputs(destination)]
    b = [r.model_dump() for r in read_outputs(destination, "csv")]
    assert a == b == [r.model_dump() for r in rows]
    assert a[0]["true_editorial_format"] is None and a[1]["true_editorial_format"] == []
    with pytest.raises(FileExistsError):
        write_outputs(rows, destination)


def test_empty_export_roundtrip(tmp_path):
    path = write_outputs([], tmp_path / "empty")
    assert read_outputs(path) == read_outputs(path, "csv") == []


def test_load_save_prediction_equivalence(loaded, packaged, source):
    first, _ = loaded
    second = ir.load_bundle(packaged, encoder_root=source["root"] / "fixture_encoder")
    records = [{"post_id": "p", "creator_id": "c", "caption": "Recipe बनाना सीखिए"}]
    a = ir.predict_batch(first, records, prediction_run_id="identical")[0].model_dump()
    b = ir.predict_batch(second, records, prediction_run_id="identical")[0].model_dump()
    assert a == b


def test_encoder_failure_emits_failed_row_never_unclear_or_other(loaded):
    model, encoder = loaded

    def fail(texts):
        raise RuntimeError("private text must not leak")

    encoder.encode = fail
    rows = ir.predict_batch(
        model,
        [
            {"post_id": "p", "creator_id": "c", "caption": "Recipe content"},
            {"post_id": "g", "creator_id": "c", "caption": "🔥"},
        ],
    )
    assert rows[0].record_status == "failed" and rows[0].category is None
    assert rows[0].error_code == "embedding_failed" and "private text" not in rows[0].error_message
    assert rows[1].record_status == "gated"


def test_low_confidence_review_flag_does_not_gate(loaded, monkeypatch):
    model, _ = loaded
    labels, parents = model.labels, model.parents
    from experiments.output_01.portable.brandbridge_output01.head_hierarchy import constrain

    def head(x):
        raw = {h: np.ones((len(x), len(ids))) for h, ids in labels.items()}
        raw["subject_tags"][:] = 0.1
        raw["editorial_format"][:] = 0.1
        return constrain(raw, labels, parents, dict.fromkeys(labels, True))

    monkeypatch.setattr(ir, "_load_head", lambda *a: head)
    row = ir.predict_batch(
        model, [{"post_id": "p", "creator_id": "c", "caption": "Substantive text"}]
    )[0]
    assert row.needs_review and row.category_confidence < 0.5
    assert (
        row.record_status == "completed"
        and row.label_source == "MODEL"
        and row.category != "Unclear"
    )


def test_head_failure_status_and_invalid_vectors(loaded, monkeypatch):
    model, encoder = loaded
    monkeypatch.setattr(
        ir, "_load_head", lambda *a: (_ for _ in ()).throw(ValueError("fixture broken"))
    )
    row = ir.predict_batch(model, [{"post_id": "p", "creator_id": "c", "caption": "Content"}])[0]
    assert (
        row.category is None
        and row.record_status == "failed"
        and set(row.head_execution_status.values()) == {"failed"}
    )
    encoder.encode = lambda texts: np.zeros((len(texts), 384), np.float32)
    row = ir.predict_batch(model, [{"post_id": "p", "creator_id": "c", "caption": "Content"}])[0]
    assert row.error_code == "embedding_failed"


def test_corrupt_model_asset_and_missing_encoder_no_download(packaged, source, monkeypatch):
    from experiments.output_01.portable.brandbridge_output01 import embedding_runtime

    monkeypatch.setattr(
        embedding_runtime,
        "download_pinned",
        lambda *a, **k: pytest.fail("inference downloaded a model"),
    )
    with pytest.raises(ValueError, match="explicit"):
        ib.stage_encoder(packaged, source["root"] / "models")
    with pytest.raises(FileNotFoundError):
        ib.check_encoder(
            source["root"] / "missing",
            json.loads((packaged / "encoder_reference.json").read_text())["metadata"],
        )
    (packaged / "mlp_bundle.pt").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        ib.validate_bundle(packaged)


def test_backend_adapter_service_dependency_injection_only(loaded):
    runtime, _ = loaded
    service = Output01InferenceService(Output01Adapter(runtime))
    rows = service.predict_batch([{"post_id": "p", "creator_id": "c", "caption": "🔥"}])
    assert isinstance(rows[0], Output01Row) and rows[0].category == "Unclear"
    code = (
        "import sys;sys.path.insert(0,"
        + repr(str(ROOT / "backend"))
        + ");from app.services.output01_inference import Output01InferenceService;from app.ml.inference.output01 import Output01Adapter;assert 'sqlalchemy' not in sys.modules;assert 'psycopg' not in sys.modules;assert 'torch' not in sys.modules"
    )
    subprocess.run([sys.executable, "-I", "-c", code], check=True, capture_output=True, text=True)


def test_input_alias_conflicts_and_explicit_annotation_boolean():
    assert InputRecord.model_validate(
        {"post_id": "p", "creator_id": "c", "caption": None, "hashtags": ["viral"]}
    ).stored_hashtags == ["viral"]
    with pytest.raises(ValueError):
        InputRecord.model_validate(
            {
                "post_id": "p",
                "creator_id": "c",
                "caption": None,
                "hashtags": [],
                "stored_hashtags": ["ad"],
            }
        )


def test_lr_saved_constants_and_class_mapping_remain_portable(tmp_path):
    import joblib
    from backend.tests.unit.test_output01_step5 import data as fixture_data
    from experiments.output_01.portable.brandbridge_output01.head_baselines import fit_baselines
    from experiments.output_01.portable.brandbridge_output01.head_training import DEFAULT

    train, _ = fixture_data.__wrapped__()
    baseline = fit_baselines(train, DEFAULT["lr"])
    baseline.update(
        parents=train["parents"],
        thresholds={"subject_tags": [0.5] * 90, "editorial_format": [0.5] * 16},
    )
    joblib.dump(baseline, tmp_path / "lr_bundle.joblib")
    atomic_json(tmp_path / "thresholds.json", baseline["thresholds"])
    desc = {"model_kind": "lr", "model_filename": "lr_bundle.joblib"}
    first = ir._load_head(tmp_path, desc, train["labels"], train["parents"])(train["x"])
    second = ir._load_head(tmp_path, desc, train["labels"], train["parents"])(train["x"])
    for h in train["labels"]:
        assert np.array_equal(first[h], second[h])
    assert first["category"].shape == (12, 14) and first["subject_tags"].shape == (12, 90)


def test_notebook_default_guards_and_path_state_persistence():
    from experiments.output_01.step8.release import notebook

    nb = notebook("fixture", "code", "pins")
    sources = []
    for cell in nb["cells"]:
        if cell["cell_type"] == "code":
            assert cell["execution_count"] is None and cell["outputs"] == []
            text = "".join(cell["source"])
            compile(text, "<inference fixture>", "exec")
            sources.append(text)
    all_code = "\n".join(sources)
    assert all(
        flag in all_code
        for flag in (
            "RUN_INFERENCE=False",
            "PACKAGE_BUNDLE=False",
            "STAGE_ENCODER=False",
            "ALLOW_MODEL_DOWNLOAD=False",
        )
    )
    assert "session_paths.json" in all_code and "state.get" in all_code
    assert 'INPUT_JSONL=""' in all_code
    assert "internal_test.parquet" not in all_code and "evaluate_test" not in all_code


def test_stage_output_cannot_modify_immutable_bundle(packaged, monkeypatch):
    from experiments.output_01.portable.brandbridge_output01 import embedding_runtime

    monkeypatch.setattr(
        embedding_runtime,
        "download_pinned",
        lambda *a, **k: pytest.fail("started download before path guard"),
    )
    with pytest.raises(ValueError, match="separate"):
        ib.stage_encoder(packaged, packaged / "models", allow_download=True)


def test_assessed_empty_single_labels_have_no_class_observation_mask(loaded):
    model, _ = loaded
    row = ir.predict_batch(
        model,
        [
            {
                "post_id": "empty_singles",
                "creator_id": "c",
                "caption": "🔥",
                "true_category": "Food & cooking",
                "true_subcategory": None,
                "true_intent": None,
                "true_label_known": {"subcategory": True, "intent": True},
            }
        ],
    )[0]
    assert row.record_status == "gated"
    for h in ("subcategory", "intent"):
        assert getattr(row, "true_" + h) is None
        assert row.annotation_status[h] == "known_empty" and row.true_label_known[h]
        assert not any(row.true_label_masks[h])


def test_step6_taxonomy_reserialization_is_not_a_content_change(source):
    selected = source["selected"]
    tax = json.loads((selected / "taxonomy.json").read_text())
    (selected / "taxonomy.json").write_text(json.dumps(tax, ensure_ascii=False, indent=2) + "\n")
    seal(selected, {"fixture": True})
    assert digest(selected / "taxonomy.json") != digest(source["package"] / "taxonomy.json")
    packaged = ib.package_bundle(selected, source["package"], source["root"] / "bundles")
    identity = json.loads((packaged / "bundle.json").read_text())["source_identity"]
    assert identity["source_taxonomy_sha256"] == digest(source["package"] / "taxonomy.json")
    assert identity["selected_taxonomy_sha256"] == digest(selected / "taxonomy.json")
    assert identity["taxonomy_semantic_sha256"] == ib.fingerprint(tax)


def test_actual_taxonomy_definition_change_still_rejected(source):
    selected = source["selected"]
    tax = json.loads((selected / "taxonomy.json").read_text())
    tax["terms"][0]["definition"] += " Changed definition."
    atomic_json(selected / "taxonomy.json", tax)
    seal(selected, {"fixture": True})
    with pytest.raises(ValueError, match="taxonomy content differs"):
        ib.package_bundle(selected, source["package"], source["root"] / "bundles")


def test_unsealed_taxonomy_edit_still_fails_checksum(source):
    selected = source["selected"]
    (selected / "taxonomy.json").write_text("{}")
    with pytest.raises(ValueError, match="checksum"):
        ib.package_bundle(selected, source["package"], source["root"] / "bundles")
