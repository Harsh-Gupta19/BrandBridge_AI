"""Synthetic CSVs/stub adapters only: no models, database, Test data or downloads."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.ml.inference.colab_batch import session as module
from app.ml.inference.colab_batch.inputs import BatchConfig, load_input
from app.ml.inference.colab_batch.persistence import chunks, commit_chunk, read_json
from app.ml.inference.colab_batch.preflight import scenarios
from app.ml.inference.colab_batch.report import (
    export_report,
    mapped_records,
    regenerate,
    summarize,
)
from app.ml.inference.colab_batch.session import BatchSession
from app.ml.inference.colab_batch.worker import predict_candidate
from app.ml.training.category_classification.config import REPO

FIXTURE = REPO / "backend/tests/fixtures/category_batch/exploratory_fixture.csv"


@pytest.fixture
def configured(tmp_path, monkeypatch):
    source = tmp_path / "captions.csv"
    source.write_bytes(FIXTURE.read_bytes())
    keys = ["method01_logistic_regression", "method01_linear_svm"]
    config = BatchConfig(
        artifact_root=str(tmp_path / "artifacts"),
        output_root=str(tmp_path / "drive"),
        staging_root=str(tmp_path / "scratch"),
        input_csv=str(source),
        id_column="supplied_id",
        metadata_columns=["note"],
        candidate_ids=keys,
        readiness_runs={k: "explicit_ready" for k in keys},
        device="cpu",
        persistence_chunk_size=2,
    )
    definitions = scenarios(config)
    specs = {
        key: {
            "candidate_id": key,
            "candidate": {
                "candidate_id": key,
                "run_id": "frozen_" + key,
                "method_id": "category_classification_method_01_TF_IDF",
                "trained_class_order": ["travel", "lifestyle", "art"],
            },
            "sources": {},
            "expected_sklearn": None,
            "expected_joblib": None,
            "weight_keys": [],
            "dtype": "float32",
            "device": "cpu",
            "scenario_definitions": definitions,
        }
        for key in keys
    }
    monkeypatch.setattr(
        module, "references", lambda c: ({k: specs[k] for k in c.candidate_ids}, {})
    )
    monkeypatch.setattr(module, "code_identity", lambda c: {"fixture_code": "v1"})
    monkeypatch.setattr(module, "environment", lambda p: {"fixture": True})
    return config, specs


class Stub:
    unloaded = []

    def __init__(self, catalog, key, device, **kwargs):
        self.key, self.device = key, device
        self.model = self.encoder = None

    def predict(self, captions):
        return [
            {
                "original_predicted_category": "lifestyle" if "line" in c else "travel",
                "native_score": 0.7,
                "score_type": "fixture_probability",
                "truncated": False,
            }
            for c in captions
        ]

    def synchronize(self):
        pass

    def unload(self):
        self.unloaded.append(self.key)


def execute(spec, rows, batch, chunk, persist):
    return predict_candidate(spec, rows, batch, chunk, persist, adapter_factory=Stub)


def test_text_csv_identity_duplicates_and_metadata(configured):
    config, _ = configured
    rows, info = load_input(config)
    assert len(rows) == 7 and info["blank_rows"] == 1
    assert rows[0]["supplied_id"] == rows[1]["supplied_id"] == "same"
    assert rows[0]["row_id"] != rows[1]["row_id"]
    assert rows[0]["caption"] == rows[5]["caption"] and rows[0]["row_id"] != rows[5]["row_id"]
    assert "\n" in rows[2]["caption"] and "आज" in rows[1]["caption"]
    assert rows[4]["caption"] == "NA"
    assert rows[0]["metadata"] == {"note": "synthetic fixture only"}
    assert rows[0]["row_id"].startswith(info["source_sha256"] + ":")


@pytest.mark.parametrize(
    "text", ['caption,x\n"unterminated', "caption,x\na,b,c", "caption,caption\na,b", ""]
)
def test_malformed_csv(configured, text):
    config, _ = configured
    Path(config.input_csv).write_text(text)
    with pytest.raises(ValueError):
        load_input(config)


def test_literal_nan_limit_and_reserved_test(configured):
    config, _ = configured
    Path(config.input_csv).write_text("caption,supplied_id,note\nnan,1,ok\nNA,1,ok\n")
    rows, info = load_input(config.model_copy(update={"row_limit": 1}))
    assert rows[0]["caption"] == "nan" and info["total_rows"] == 2
    Path(config.input_csv).write_text("caption,supplied_id,note,split\nhello,1,ok,test\n")
    with pytest.raises(ValueError, match="reserved Test"):
        load_input(config)
    with pytest.raises(ValueError, match="reserved Test"):
        BatchConfig(**{**config.model_dump(), "purpose": "reserved_test"})


def test_chunk_corruption_duplicate_orphan(configured, tmp_path):
    config, specs = configured
    rows, _ = load_input(config)
    row = {**rows[0], "candidate_id": config.candidate_ids[0], "execution_status": "success"}
    local, drive = tmp_path / "local", tmp_path / "remote"
    key = row["candidate_id"]
    commit_chunk(local, drive, key, [row])
    assert chunks(drive, key) == [row]
    commit_chunk(local, drive, key, [row])
    with pytest.raises(ValueError, match="Duplicate"):
        chunks(drive, key)
    other = tmp_path / "orphan/chunks" / key
    other.mkdir(parents=True)
    (other / "uncommitted.json").write_text("[]")
    with pytest.raises(ValueError, match="Uncommitted"):
        chunks(tmp_path / "orphan", key)
    first = next((drive / "chunks" / key).glob("*.complete.json"))
    data = first.parent / read_json(first)["file"]
    data.write_text("corrupt")
    with pytest.raises(ValueError, match="corrupt"):
        chunks(drive, key)
    data.unlink()
    with pytest.raises(ValueError, match="Missing"):
        chunks(drive, key)


def test_interrupted_chunk_write_not_reused(configured, tmp_path, monkeypatch):
    from app.ml.inference.colab_batch import persistence

    config, _ = configured
    rows, _ = load_input(config)
    original = persistence.json_verified

    def fail_marker(path, value):
        if path.name.endswith(".complete.json"):
            raise OSError("disconnected")
        return original(path, value)

    monkeypatch.setattr(persistence, "json_verified", fail_marker)
    with pytest.raises(OSError):
        commit_chunk(tmp_path / "local", tmp_path / "drive", "candidate", [rows[0]])
    with pytest.raises(ValueError, match="Uncommitted"):
        chunks(tmp_path / "drive", "candidate")


def test_run_resume_skips_successes_and_preserves_blanks(configured):
    config, _ = configured
    run = BatchSession(config)
    run.run(executor=execute)
    records = run.consolidate()
    assert len(records) == 14
    assert sum(r["execution_status"] == "success" for r in records) == 12
    assert sum(r["execution_status"] == "skipped_blank" for r in records) == 2
    resumed = BatchSession(
        config.model_copy(update={"resume_run": str(run.drive), "batch_size": 2})
    )

    def never(*args):
        raise AssertionError("Already successful rows were repeated")

    resumed.run(executor=never)
    assert len(resumed.consolidate()) == 14
    assert len(resumed.manifest["attempts"]) == 2


@pytest.mark.parametrize("change", ["input", "columns", "limit", "candidate", "device", "code"])
def test_resume_rejects_identity_changes(configured, monkeypatch, change):
    config, _ = configured
    run = BatchSession(config)
    revised = config.model_copy(update={"resume_run": str(run.drive)})
    if change == "input":
        Path(config.input_csv).write_bytes(FIXTURE.read_bytes() + b"new,hello,fixture,\n")
    if change == "columns":
        revised.metadata_columns = ["user_label"]
    if change == "limit":
        revised.row_limit = 2
    if change == "candidate":
        revised.candidate_ids = config.candidate_ids[:1]
    if change == "device":
        original = module.references

        def changed(c):
            specs, refs = original(c)
            for spec in specs.values():
                spec["device"] = "cuda"
            return specs, refs

        monkeypatch.setattr(module, "references", changed)
    if change == "code":
        monkeypatch.setattr(module, "code_identity", lambda c: {"fixture_code": "v2"})
    with pytest.raises(ValueError, match="Resume identity mismatch"):
        BatchSession(revised)


def test_failed_candidate_keeps_chunks_and_continues(configured):
    config, _ = configured
    run = BatchSession(config)

    def partial(spec, rows, batch, chunk, persist):
        if spec["candidate_id"] == config.candidate_ids[0]:
            execute(spec, rows[:2], batch, chunk, persist)
            raise RuntimeError("fixture OOM; no implicit retry")
        return execute(spec, rows, batch, chunk, persist)

    run.run(executor=partial)
    records = run.consolidate()
    assert sum(r["execution_status"] == "success" for r in records) == 8
    assert any(r["execution_status"] == "failed" for r in records)
    resumed = BatchSession(
        config.model_copy(
            update={"resume_run": str(run.drive), "retry_failed": True, "batch_size": 1}
        )
    )
    resumed.run(executor=execute)
    assert sum(r["execution_status"] == "success" for r in resumed.consolidate()) == 12


def test_keyboard_interrupt_and_missing_previously_committed_rows(configured):
    config, _ = configured
    run = BatchSession(config)

    def interrupted(spec, rows, batch, chunk, persist):
        execute(spec, rows[:2], batch, chunk, persist)
        raise KeyboardInterrupt

    run.run(executor=interrupted)
    assert run.manifest["status"] == "interrupted"
    assert any(r["execution_status"] == "cancelled/unprocessed" for r in run.consolidate())
    for path in (run.drive / "chunks" / config.candidate_ids[0]).iterdir():
        path.unlink()
    with pytest.raises(ValueError, match="durable predictions"):
        BatchSession(config.model_copy(update={"resume_run": str(run.drive)}))


def test_mapping_population_and_agreement_denominators(configured):
    config, _ = configured
    definitions = scenarios(config)
    keys = config.candidate_ids
    records = []
    for n, labels in enumerate(
        [["lifestyle", "lifestyle"], ["art", "auto"], ["travel", None], ["beauty", "fashion"]]
    ):
        for key, label in zip(keys, labels, strict=True):
            records.append(
                {
                    "row_id": str(n),
                    "candidate_id": key,
                    "original_predicted_category": label,
                    "execution_status": "success" if label else "failed",
                }
            )
    mapped = mapped_records(records, definitions)
    assert len(mapped) == len(records) and mapped[0]["reduced_12"] == "lifestyle"
    assert (
        mapped[2]["reduced_12"] is None
        and "Outside reduced taxonomy" in mapped[2]["reduced_12_display"]
    )
    summary = summarize(mapped, keys)["scenarios"]["reduced_12"]["pairwise"][0]
    assert summary["numerator"] == 2 and summary["denominator"] == 2
    assert summary["missing_result_rows"] == 1 and summary["outside_mapping_rows"] == 1


def test_exports_regeneration_csv_html_safety(configured, tmp_path):
    config, _ = configured
    Path(config.input_csv).write_text(
        'supplied_id,caption,note\n"=evil","</script><img src=x onerror=alert(1)>","@evil"\n'
    )
    run = BatchSession(config)
    run.run(executor=execute)
    folder = export_report(run.local, run.drive, run.consolidate(), run.manifest, run.scenarios)
    csv = (folder / "predictions_long.csv").read_text()
    assert "'=evil" in csv
    raw = (folder / "predictions_long.jsonl").read_text()
    assert "</script><img" in raw  # JSONL preserves original text.
    html = (folder / "report.html").read_text()
    assert "</script><img" not in html and "\\u003c/script\\u003e" in html
    assert "textContent" in html and "pageSize=25" in html and "https://" not in html
    again = regenerate(run.drive, run.scenarios, tmp_path / "regeneration")
    assert again != folder and (again / "COMPLETE").exists()
    changed = json.loads(json.dumps(run.scenarios))
    changed["reduced_12"]["definition"]["mapping"]["travel"] = "lifestyle"
    changed["reduced_12"]["sha256"] = "new_version_fixture"
    remapped = regenerate(run.drive, changed, tmp_path / "regeneration")
    assert '"reduced_12": "lifestyle"' in (remapped / "predictions_long.jsonl").read_text()


def test_new_notebook_syntax_and_boundaries():
    notebook = json.loads(
        (
            REPO
            / "notebooks/model_experiments/BrandBridge_Category_Batch_Prediction_Inspection.ipynb"
        ).read_text()
    )
    for cell in notebook["cells"]:
        if cell["cell_type"] == "code":
            assert not cell["outputs"]
            compile("".join(cell["source"]), "batch-notebook", "exec")
    import ast

    folder = REPO / "backend/app/ml/inference/colab_batch"
    for path in folder.glob("*.py"):
        tree = ast.parse(path.read_text())
        forbidden = {"fit", "train", "snapshot_download", "hf_hub_download", "connect"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr not in forbidden


def test_isolated_worker_ack_protocol(configured, tmp_path, monkeypatch):
    import subprocess
    import sys

    config, _ = configured
    script = tmp_path / "stub_process.py"
    script.write_text("""import json,sys,pathlib
job_path=pathlib.Path(sys.argv[1]); job=json.loads(job_path.read_text())
for i in range(0,len(job['rows']),job['chunk_size']):
 rows=[{**r,'candidate_id':job['spec']['candidate_id'], 'candidate_run_id':job['spec']['candidate']['run_id'],
        'execution_status':'success','original_predicted_category':'travel','native_score':0.7,
        'score_type':'fixture_probability','truncated':False} for r in job['rows'][i:i+job['chunk_size']]]
 path=job_path.parent/('pending_'+str(i)+'.json');path.write_text(json.dumps(rows))
 print('BB_CHUNK '+json.dumps({'path':str(path),'count':len(rows)}),flush=True)
 assert sys.stdin.readline().strip()=='SAVED'
(job_path.parent/'worker_result.json').write_text(json.dumps({'status':'complete'}))
print('BB_DONE',flush=True)
""")
    real_popen = subprocess.Popen

    def process(command, **kwargs):
        return real_popen([sys.executable, "-u", str(script), command[-1]], **kwargs)

    monkeypatch.setattr(module.subprocess, "Popen", process)
    monkeypatch.setattr(module, "stage", lambda spec, config, local: spec)
    monkeypatch.setattr(module, "check_resources", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "worker_python", lambda spec, config: sys.executable)
    run = BatchSession(config)
    run.run()
    assert sum(r["execution_status"] == "success" for r in run.consolidate()) == 12
    assert len(list((run.drive / "logs").glob("*.log"))) == 2


def test_readiness_reference_identity_and_presence(configured, tmp_path):
    from app.ml.inference.colab_batch.preflight import references
    from app.ml.training.category_classification.config import file_hash

    config, specs = configured
    key = config.candidate_ids[0]
    spec = specs[key]
    spec["candidate"]["expected_artifact_sha256"] = {}
    spec.update(
        status="inference_completed",
        artifacts_resolved=True,
        artifact_identity_verified=True,
        required_files_complete=True,
        staging_verified=True,
        load_verified=True,
        english_inference_completed=True,
        hindi_inference_completed=True,
    )
    register = tmp_path / "register.json"
    register.write_text(json.dumps({"candidates": [spec["candidate"]]}))
    ready = tmp_path / "ready"
    ready.mkdir()
    (ready / "session_manifest.json").write_text(
        json.dumps(
            {"drive_save_verified": True, "context": {"register_sha256": file_hash(register)}}
        )
    )
    inventory = ready / "artifact_inventory.json"
    inventory.write_text(json.dumps([spec]))
    config = config.model_copy(
        update={
            "candidate_ids": [key],
            "register_path": str(register),
            "readiness_runs": {key: str(ready)},
        }
    )
    assert references(config)[0][key]["candidate"] == spec["candidate"]
    spec["load_verified"] = False
    inventory.write_text(json.dumps([spec]))
    with pytest.raises(ValueError, match="did not pass"):
        references(config)
    spec["load_verified"] = True
    spec["candidate"]["run_id"] = "wrong"
    inventory.write_text(json.dumps([spec]))
    with pytest.raises(ValueError, match="identity differs"):
        references(config)


def test_venv_bootstrap_uses_host_pip_without_ensurepip(configured, monkeypatch, tmp_path):
    from types import SimpleNamespace

    from app.ml.inference.colab_readiness import runtime

    config, _ = configured
    calls = []

    class Builder:
        def __init__(self, **kwargs):
            assert kwargs == {"with_pip": False, "system_site_packages": True}

        def create(self, path):
            (path / "bin").mkdir(parents=True)
            (path / "bin/python").write_text("fixture")

    monkeypatch.setattr(runtime.venv, "EnvBuilder", Builder)
    monkeypatch.setattr(runtime.importlib.metadata, "version", lambda p: "other")

    def run(command, **kwargs):
        calls.append(command)
        if "install" in command:
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return SimpleNamespace(
            returncode=0,
            stdout="other other" if len(calls) == 1 else "desired_sklearn desired_joblib",
            stderr="",
        )

    monkeypatch.setattr(runtime.subprocess, "run", run)
    runtime.worker_python(
        {"expected_sklearn": "desired_sklearn", "expected_joblib": "desired_joblib"}, config
    )
    assert "--python" in calls[1] and "--no-deps" in calls[1]
    assert "ensurepip" not in str(calls)


def test_staging_cache_reuse_and_hash_failure(configured, tmp_path, monkeypatch):
    from app.ml.inference.colab_batch import preflight
    from app.ml.training.category_classification.config import digest, file_hash

    config, specs = configured
    spec = specs[config.candidate_ids[0]]
    identity = digest(
        {k: v for k, v in preflight.inference_identity(spec).items() if k != "device"}
    )
    cache = Path(config.staging_root) / "verified_batch_candidates" / identity
    cache.mkdir(parents=True)
    model = cache / "pipeline.joblib"
    model.write_bytes(b"fixture")
    staged = {
        **spec,
        "paths": {"model": str(model)},
        "staged_hashes": {str(model): file_hash(model)},
        "runtime_bundle_derivation": None,
    }
    (cache / "staging_manifest.json").write_text(json.dumps(staged))
    (cache / "STAGING_COMPLETE").write_text("verified")
    monkeypatch.setattr(
        preflight, "stage_candidate", lambda *a: pytest.fail("Must reuse verified cache")
    )
    assert preflight.stage(spec, config, tmp_path)["paths"]["model"] == str(model)
    model.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        preflight.stage(spec, config, tmp_path)


def test_drive_chunk_failure_stops_candidate_and_retains_local(configured, monkeypatch):
    config, _ = configured
    run = BatchSession(config)
    real_commit = module.commit_chunk
    failed = []

    def failure(local, drive, key, rows):
        if key == config.candidate_ids[0]:
            from app.ml.inference.colab_batch.persistence import json_verified

            json_verified(local / "recoverable_pending.json", rows)
            failed.append(key)
            raise OSError("Drive unavailable during chunk")
        return real_commit(local, drive, key, rows)

    monkeypatch.setattr(module, "commit_chunk", failure)
    run.run(executor=execute)
    assert len(failed) == 1
    assert (run.local / "recoverable_pending.json").is_file()
    assert sum(r["execution_status"] == "success" for r in run.consolidate()) == 6
    assert run.status["candidates"][config.candidate_ids[0]]["state"] == "failed"


def test_initial_input_state_is_clear_in_views_and_old_chunks_remain_intact(configured, tmp_path):
    config, _ = configured
    run = BatchSession(config)
    run.run(executor=execute)
    records = run.consolidate()
    assert all("input_status" not in r for r in records)
    successful = [r for r in records if r["execution_status"] == "success"]
    assert all(r["input_validation_status"] == "valid_caption" for r in successful)
    blank = [r for r in records if r["execution_status"] == "skipped_blank"]
    assert all(r["input_validation_status"] == "skipped_blank" for r in blank)
    old = chunks(run.drive, config.candidate_ids[0])
    assert all(r["input_status"] == "pending" for r in old)
    before = [(p, p.read_bytes()) for p in run.drive.rglob("*.json")]
    folder = regenerate(run.drive, run.scenarios, tmp_path / "report_only")
    exported = [
        json.loads(line) for line in (folder / "predictions_long.jsonl").read_text().splitlines()
    ]
    assert all("input_status" not in r for r in exported)
    assert all(
        r["input_validation_status"] == "valid_caption"
        for r in exported
        if r["execution_status"] == "success"
    )
    assert all(p.read_bytes() == content for p, content in before)
    # Resume still reads original raw snapshots and chunks, without repeating predictions.
    resumed = BatchSession(config.model_copy(update={"resume_run": str(run.drive)}))
    resumed.run(executor=lambda *args: pytest.fail("Must skip completed captions"))
