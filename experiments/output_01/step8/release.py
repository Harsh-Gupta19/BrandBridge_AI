"""Offline allowlisted inference starter; never stages a real model or predicts data."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import yaml

from experiments.output_01.audit import digest
from experiments.output_01.portable.brandbridge_output01.inference_bundle import (
    FILES,
    RUNTIME_PINS,
    implementation_hashes,
)
from experiments.output_01.portable.brandbridge_output01.val_io import fingerprint

REPO = Path(__file__).resolve().parents[3]
PINS = {**RUNTIME_PINS, "jedi": "0.19.2", "numba": "0.61.2"}


def notebook(version, code_hash, pins_hash):
    cells = []

    def md(text):
        cells.append(
            {
                "cell_type": "markdown",
                "metadata": {},
                "source": text.splitlines(keepends=True),
            }
        )

    def code(text):
        compile(text, "<portable-inference-notebook>", "exec")
        cells.append(
            {
                "cell_type": "code",
                "metadata": {},
                "source": text.splitlines(keepends=True),
                "execution_count": None,
                "outputs": [],
            }
        )

    md(
        "# BrandBridge Output01 — portable exploratory inference\nNo DB, Test scoring, fitting or threshold changes. New records only from your explicit JSONL input. Model staging/download and inference are separate explicit actions. Use a working notebook copy.\n"
    )
    code('from google.colab import drive\ndrive.mount("/content/drive")\n')
    code(
        """from pathlib import Path
import hashlib,importlib.metadata,json,subprocess,sys,zipfile
project=Path("/content/drive/MyDrive/BrandBridge_Output01_FrozenE5_v1")
VERSION="""
        + repr(version)
        + """
RELEASE=project/"code"/VERSION
LOCAL=Path("/content/brandbridge_output01_inference")
SELECTED=project/"reports/output01_step6/selected_bundles/validation_selected_fb15d4ba69b75d2f04621ba5"
TRAINING_PACKAGE=project/"datasets/snapshot_20261118T131611050618Z/train_validation/training_upload"
OUTPUT=project/"inference"
STATE_FILE=LOCAL/VERSION/"session_paths.json"
state=json.loads(STATE_FILE.read_text()) if STATE_FILE.is_file() else {}
BUNDLE_DIR=state.get("bundle_dir","")  # Preserves exact paths explicitly created by this notebook across config reruns.
ENCODER_ROOT=state.get("encoder_root","")
EXISTING_ENCODER_ROOT=""  # Optional explicit existing pinned snapshot to copy, instead of downloading.
INPUT_JSONL=""  # Set your own exploratory JSONL; no dataset/Test fallback.
PACKAGE_BUNDLE=False
STAGE_ENCODER=False
ALLOW_MODEL_DOWNLOAD=False
RUN_INFERENCE=False
DEVICE="cpu"  # Set "cuda" explicitly for encoder; no silent fallback.
BATCH_SIZE=64
def checksum(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda:f.read(1048576),b""):h.update(block)
    return h.hexdigest()
assert checksum(RELEASE/"code_bundle.zip")=="""
        + repr(code_hash)
        + """
assert checksum(RELEASE/"requirements-notebook.lock.txt")=="""
        + repr(pins_hash)
        + """
print({"code_hashes_verified":True,"inference_enabled":RUN_INFERENCE,"database_required":False})
"""
    )
    code("""if sys.version_info[:2] not in ((3,11),(3,12)):raise RuntimeError("Use Python3.11/3.12")
# Dedicated Colab worker: these unrelated preinstalled tools conflict with the frozen encoder pins.
subprocess.run([sys.executable,"-m","pip","uninstall","-y","torchvision","fastai","timm","diffusers","gradio"],check=True)
subprocess.run([sys.executable,"-m","pip","install","--upgrade","-r",str(RELEASE/"requirements-notebook.lock.txt")],check=True)
print("Restart the kernel, rerun mount/config/hash cells, skip installation, then run setup.")
""")
    code(
        """PINS="""
        + repr(PINS)
        + """
for name,expected in PINS.items():
    if importlib.metadata.version(name)!=expected:raise RuntimeError("Dependency mismatch: "+name)
subprocess.run([sys.executable,"-m","pip","check"],check=True)
code_root=LOCAL/VERSION
code_root.mkdir(parents=True,exist_ok=True)
ALLOWED="""
        + repr(["brandbridge_output01/" + n for n in FILES])
        + """
with zipfile.ZipFile(RELEASE/"code_bundle.zip") as z:
    if set(z.namelist())!=set(ALLOWED):raise ValueError("Code allowlist mismatch")
    z.extractall(code_root)
loaded=sys.modules.get("brandbridge_output01")
if loaded is not None and not Path(loaded.__file__).resolve().is_relative_to(code_root.resolve()):raise RuntimeError("Restart kernel before switching code bundles")
sys.path.insert(0,str(code_root))
from brandbridge_output01.embedding_cache import atomic_json
from brandbridge_output01.inference_bundle import package_bundle,stage_encoder
from brandbridge_output01.inference_runtime import load_bundle,predict_batch
from brandbridge_output01.inference_schema import write_outputs,read_outputs
print({"ready":True,"model_loaded":False,"database_required":False})
"""
    )
    code("""if PACKAGE_BUNDLE:
    bundle_dir=package_bundle(SELECTED,TRAINING_PACKAGE,OUTPUT/"bundles")
    BUNDLE_DIR=str(bundle_dir)
    state["bundle_dir"]=BUNDLE_DIR
    atomic_json(STATE_FILE,state)
    print({"portable_bundle":BUNDLE_DIR,"encoder_staged":False,"inference_run":False})
else:
    print("Packaging disabled. Enable PACKAGE_BUNDLE to copy the frozen selected head and exact assets into a new portable bundle.")
""")
    code("""if STAGE_ENCODER:
    if not BUNDLE_DIR:raise ValueError("Configure the exact portable BUNDLE_DIR or run packaging first")
    model_root=stage_encoder(Path(BUNDLE_DIR),OUTPUT/"encoder_assets",source_root=Path(EXISTING_ENCODER_ROOT) if EXISTING_ENCODER_ROOT else None,allow_download=ALLOW_MODEL_DOWNLOAD)
    ENCODER_ROOT=str(model_root)
    state["encoder_root"]=ENCODER_ROOT
    atomic_json(STATE_FILE,state)
    print({"staged_encoder":ENCODER_ROOT,"inference_run":False})
else:
    print("Encoder staging disabled. Set an explicit existing source path OR deliberately allow the pinned public download, then enable STAGE_ENCODER.")
""")
    code("""if RUN_INFERENCE:
    if not BUNDLE_DIR or not ENCODER_ROOT or not INPUT_JSONL:raise ValueError("Set exact bundle, encoder and your exploratory input JSONL paths")
    from collections import Counter
    records=[]
    with Path(INPUT_JSONL).open() as f:
        for line in f:
            if not line.strip():continue
            try:records.append(json.loads(line))
            except json.JSONDecodeError:records.append(None)
    if not records:raise ValueError("Input JSONL contains no records")
    bundle=load_bundle(Path(BUNDLE_DIR),encoder_root=Path(ENCODER_ROOT),device=DEVICE,batch_size=BATCH_SIZE)
    rows=predict_batch(bundle,records)
    destination=write_outputs(rows,OUTPUT/"predictions"/rows[0].prediction_run_id)
    assert [r.model_dump() for r in read_outputs(destination)]==[r.model_dump() for r in read_outputs(destination,"csv")]
    print({"output":str(destination),"rows":len(rows),"statuses":dict(Counter(r.record_status for r in rows)),"database_used":False,"test_scoring":False})
else:
    print("Inference disabled. Set INPUT_JSONL explicitly and RUN_INFERENCE=True only when you want to predict those records.")
""")
    md(
        "## Reading outputs\noutput01.parquet has typed lists/maps and nullable true labels. CSV encodes **every cell as JSON**, including scalar strings/booleans/null, for exact null/[]/Unicode round-trips; use read_outputs(..., 'csv') or json.loads per cell. Categories/formats/intents use canonical names, subcategories use Category > Subcategory, subject_tags use tag IDs. Failed rows have no fabricated class; rule gates have Unclear with null confidence and not-executed heads. model_text is pre-tokenisation input; inspect truncated/tokens_used. Review <0.50 is uncalibrated and never creates another Unclear gate. No human review is inferred from supplied labels. Source assets and historical runs are unchanged.\n"
    )
    return {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "kernelspec": {
                "name": "python3",
                "display_name": "Python 3",
                "language": "python",
            }
        },
        "cells": cells,
    }


def run(config_path):
    config = yaml.safe_load(config_path.read_text())["step8"]
    output = Path(os.environ[config["output_env"]]).resolve()
    if not output.is_relative_to(REPO / ".local/output_01/step8"):
        raise ValueError("use explicit private .local/output_01/step8 root")
    out = output / (
        "inference_release_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    )
    out.mkdir(parents=True, exist_ok=False)
    hashes = implementation_hashes()
    version = "output01_inference_code_v1_" + fingerprint(hashes)[:12]
    with zipfile.ZipFile(
        out / "code_bundle.zip", "x", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for n in FILES:
            z.write(
                REPO / "experiments/output_01/portable/brandbridge_output01" / n,
                "brandbridge_output01/" + n,
            )
    (out / "requirements-notebook.lock.txt").write_text(
        "\n".join(k + "==" + v for k, v in PINS.items()) + "\n"
    )
    nb = notebook(
        version,
        digest(out / "code_bundle.zip"),
        digest(out / "requirements-notebook.lock.txt"),
    )
    (out / "BrandBridge_Output01_Batch_Inference.ipynb").write_text(
        json.dumps(nb, ensure_ascii=False, indent=2) + "\n"
    )
    (out / "RUN_INFERENCE.txt").write_text(
        "Upload extracted code release into project/code/"
        + version
        + "/. Open a working notebook copy.\nInstall dependencies in the dedicated Colab worker; restart, rerun mount/config/hash cells, skip installation, run setup.\nPACKAGE_BUNDLE copies the selected final head and exact Train/validation preprocessing/taxonomy assets; it performs no inference.\nSTAGE_ENCODER is separate: provide an explicit existing model root or explicitly allow the pinned public download. load_bundle/predict_batch never download.\nSet INPUT_JSONL to your own exploratory records (post_id, creator_id, caption, optional stored_hashtags). No DB/Test/data-source fallback.\nOnly RUN_INFERENCE=True predicts records; model/threshold fitting and Test scoring are not implemented here.\nBUNDLE_DIR and ENCODER_ROOT created by this notebook persist in a local version-bound state file across config reruns. Inspect the printed exact paths; full runtime replacement requires explicit reconfiguration.\nOutput Parquet/CSV are private and contain model_text. CSV cells are all JSON values; use supplied reader. No production write/deployment is performed.\n"
    )
    with tempfile.TemporaryDirectory() as temp:
        with zipfile.ZipFile(out / "code_bundle.zip") as z:
            z.extractall(temp)
        script = (
            "import sys;sys.path.insert(0,"
            + repr(temp)
            + ");from brandbridge_output01.inference_runtime import load_bundle,predict_batch;from brandbridge_output01.inference_schema import Output01Row;assert 'torch' not in sys.modules;assert 'transformers' not in sys.modules;assert 'sqlalchemy' not in sys.modules;assert 'psycopg' not in sys.modules"
        )
        subprocess.run(
            [sys.executable, "-I", "-c", script],
            check=True,
            capture_output=True,
            text=True,
        )
    metadata = {
        "version": version,
        "code_hashes": hashes,
        "runtime_pins": RUNTIME_PINS,
        "git_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
        ).strip(),
        "git_dirty": bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"], cwd=REPO, text=True
            ).strip()
        ),
        "real_selected_bundle_packaged": False,
        "real_model_staged_or_downloaded": False,
        "real_inference_executed": False,
        "test_scoring": False,
        "database_used": False,
        "isolated_import_without_torch_transformers_sqlalchemy_psycopg_passed": True,
        "notebook_static_compile_passed": True,
        "files": {
            p.name: {"sha256": digest(p), "bytes": p.stat().st_size}
            for p in sorted(out.iterdir())
        },
    }
    (out / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n")
    with zipfile.ZipFile(
        out / "inference_starter.zip", "x", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for p in sorted(out.iterdir()):
            if p.name != "inference_starter.zip":
                z.write(p, p.name)
    return out, True
