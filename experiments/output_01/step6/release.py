"""Allowlisted user-run CPU report/comparison/selection release; no cloud actions."""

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

from experiments.output_01.audit import canonical, digest
from experiments.output_01.portable.brandbridge_output01.reader import verify_package
from experiments.output_01.step2.preprocessing import sha

REPO = Path(__file__).resolve().parents[3]
FILES = (
    "__init__.py",
    "schema.py",
    "reader.py",
    "embedding_cache.py",
    "head_data.py",
    "head_baselines.py",
    "head_hierarchy.py",
    "head_metrics.py",
    "head_mlp.py",
    "head_training.py",
    "head_predict.py",
    "head_cli.py",
    "val_io.py",
    "val_predictions.py",
    "val_metrics.py",
    "val_bootstrap.py",
    "val_reports.py",
    "val_compare.py",
    "val_cli.py",
)
REPORT_PINS = {
    "numpy": "2.2.6",
    "pyarrow": "26.0.1",
    "PyYAML": "6.0.3",
    "regex": "2026.11.9",
    "matplotlib": "3.10.3",
}
RECOVERY_PINS = {
    **REPORT_PINS,
    "torch": "2.6.0",
    "scikit-learn": "1.6.1",
    "scipy": "1.15.3",
    "joblib": "1.4.2",
    "threadpoolctl": "3.6.0",
    "jedi": "0.19.2",
    "numba": "0.61.2",
}


def notebook(version, code_hash, pins_hash, data_hash):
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
        compile(text, "<validation-report-notebook>", "exec")
        cells.append(
            {
                "cell_type": "code",
                "metadata": {},
                "execution_count": None,
                "outputs": [],
                "source": text.splitlines(keepends=True),
            }
        )

    md(
        "# BrandBridge Output 01 — CPU Validation reports, paired comparison and selection\nNo fitting, encoder or Test operations. Step5 did not save per-row probabilities: one-time CPU recovery uses the saved final heads and existing validation vectors, with unchanged thresholds. Subsequent reports use saved predictions only. Historical selection files remain untouched. Use a working notebook copy; restart the kernel when changing code bundles.\n"
    )
    code('from google.colab import drive\ndrive.mount("/content/drive")\n')
    code(
        """from pathlib import Path
import hashlib, importlib.metadata, json, os, subprocess, sys, zipfile
PROJECT_ROOT = "/content/drive/MyDrive/BrandBridge_Output01_FrozenE5_v1"
project = Path(PROJECT_ROOT).resolve()
VERSION = """
        + repr(version)
        + """
RELEASE = project / "code" / VERSION
PACKAGE = project / "datasets/snapshot_20261118T131611050618Z/train_validation/training_upload"
VALIDATION_CACHE = project / "caches/e1b69be7c8f8015faeee957fe161054720b522880f7bdd5bbb3ce64ecba63a59/validation"
RUNS = {"lr": project / "runs/lr_20261118T164218841437Z_46ecf904", "mlp": project / "runs/mlp_20261118T164904369933Z_0a2f4ca4"}
OUTPUT = project / "reports/output01_step6"
LOCAL = Path("/content/brandbridge_output01_validation")
RUN_REPORTS = False
FREEZE_SELECTION = False
if not project.is_dir() or not project.is_relative_to(Path("/content/drive").resolve()): raise ValueError("Configure your actual mounted project root")
def checksum(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""): h.update(block)
    return h.hexdigest()
if checksum(PACKAGE / "manifest.json") != """
        + repr(data_hash)
        + """: raise ValueError("Wrong data/annotation package")
if checksum(RELEASE / "code_bundle.zip") != """
        + repr(code_hash)
        + """: raise ValueError("Wrong code bundle")
if checksum(RELEASE / "requirements-recovery.lock.txt") != """
        + repr(pins_hash)
        + """: raise ValueError("Dependency lock changed")
print({"source_and_code_hashes_verified": True, "execution_device": "cpu"})
"""
    )
    code("""# Reuse the working head environment; install only the pinned CPU reporting additions.
# For saved-prediction-only reporting, requirements-report.lock.txt needs no Torch/sklearn.
if sys.version_info[:2] not in ((3,11),(3,12)): raise RuntimeError("Use the existing Python3.12 runtime")
subprocess.run([sys.executable,"-m","pip","uninstall","-y","torchvision","fastai","timm"],check=True)
subprocess.run([sys.executable,"-m","pip","install","--upgrade","-r",str(RELEASE/"requirements-recovery.lock.txt")],check=True)
print("Restart the kernel after installation; rerun mount/config/hash cells, then skip this install cell.")
""")
    code(
        """PINS = """
        + repr(RECOVERY_PINS)
        + """
for name,version in PINS.items():
    if importlib.metadata.version(name) != version: raise RuntimeError("Dependency mismatch: " + name)
subprocess.run([sys.executable,"-m","pip","check"],check=True)
code_root = LOCAL / VERSION
code_root.mkdir(parents=True,exist_ok=True)
ALLOWED = """
        + repr(["brandbridge_output01/" + n for n in FILES])
        + """
with zipfile.ZipFile(RELEASE / "code_bundle.zip") as z:
    if set(z.namelist()) != set(ALLOWED): raise ValueError("Code allowlist mismatch")
    z.extractall(code_root)
loaded=sys.modules.get("brandbridge_output01")
if loaded is not None and not Path(loaded.__file__).resolve().is_relative_to(code_root.resolve()): raise RuntimeError("Restart kernel before switching bundles")
sys.path.insert(0,str(code_root))
from brandbridge_output01.val_predictions import recover_validation
from brandbridge_output01.val_reports import generate_report
from brandbridge_output01.val_compare import compare_reports, freeze_selected
print({"ready":True,"encoder_loaded": "brandbridge_output01.embedding_runtime" in sys.modules,"fitting_enabled":False})
"""
    )
    code("""if RUN_REPORTS:
    reports = {}
    for kind,run in RUNS.items():
        saved_predictions = recover_validation(run,PACKAGE,VALIDATION_CACHE,LOCAL/"prediction_stage",OUTPUT)
        reports[kind] = generate_report(saved_predictions,LOCAL/"report_stage",OUTPUT)
        metrics=json.loads((reports[kind]/"metrics_val.json").read_text())
        print({"run":run.name,"report":str(reports[kind]),"selection_score":metrics["selection_score"],"selectable":metrics["selectable"],"failures":metrics["selection_failures"]})
    comparison = compare_reports(reports["lr"],reports["mlp"],LOCAL/"comparison_stage",OUTPUT)
    print(json.loads((comparison/"comparison.json").read_text()))
else:
    print("Reports disabled. Set RUN_REPORTS=True deliberately; no fitting or Test access will occur.")
""")
    code("""if FREEZE_SELECTION:
    if "comparison" not in globals(): raise ValueError("Generate and inspect the verified paired comparison first")
    selected = freeze_selected(comparison,LOCAL/"selection_stage",OUTPUT)
    print({"selected_bundle":str(selected),"validation_only":True,"test_evaluated":False})
else:
    print("Bundle freeze disabled. Inspect comparisons/caveats, then set FREEZE_SELECTION=True to freeze the highest eligible post-threshold Validation point-score bundle.")
""")
    md(
        "## Outputs and interpretation\nOpen reports/<run_id>/report.html or summary.md from the configured OUTPUT folder. HTML is self-contained and contains no captions or post-ID previews. Predictions_val.parquet is a separate private row-level artifact. Bootstrap1000 component draws are cached and reused; paired differences require the same source/masks/rows/groups, not just aggregate JSON. Small group counts/coverage gaps are explicit caveats; absent metrics are null with reasons. Historical Step5 scores/roles and every contender remain preserved. CPU recovery may differ from unsaved original GPU probabilities at numerical boundaries; saved thresholds are never refitted. No Test results exist yet.\n"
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
    config = yaml.safe_load(config_path.read_text())
    step = config["step6"]
    package = (REPO / step["training_package"]).resolve()
    if digest(package / "manifest.json") != step["training_manifest_sha256"]:
        raise ValueError("explicit source training package hash mismatch")
    verify_package(package)
    output = Path(os.environ[step["output_env"]]).expanduser().resolve()
    if output.is_relative_to(package):
        raise ValueError("release cannot mutate sources")
    if (
        output.is_relative_to(REPO)
        and subprocess.run(
            ["git", "check-ignore", "-q", str(output) + "/"], cwd=REPO, check=False
        ).returncode
    ):
        raise ValueError("release must be Git ignored")
    out = output / (
        "validation_release_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    )
    out.mkdir(parents=True, exist_ok=False)
    portable = REPO / "experiments/output_01/portable/brandbridge_output01"
    hashes = {name: digest(portable / name) for name in FILES}
    version = "output01_validation_v1_" + sha(canonical(hashes))[:12]
    with zipfile.ZipFile(
        out / "code_bundle.zip", "x", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for name in FILES:
            z.write(portable / name, "brandbridge_output01/" + name)
    for name, pins in [
        ("requirements-report.lock.txt", REPORT_PINS),
        ("requirements-recovery.lock.txt", RECOVERY_PINS),
    ]:
        (out / name).write_text("\n".join(k + "==" + v for k, v in pins.items()) + "\n")
    nb = notebook(
        version,
        digest(out / "code_bundle.zip"),
        digest(out / "requirements-recovery.lock.txt"),
        digest(package / "manifest.json"),
    )
    (out / "BrandBridge_Output01_Validation_Report.ipynb").write_text(
        json.dumps(nb, ensure_ascii=False, indent=2) + "\n"
    )
    (out / "RUN_VALIDATION_REPORTS.txt").write_text(
        "No real cloud artifacts were read by local preparation.\nUpload extracted release contents into your project/code/"
        + version
        + "/ . Restart notebook kernel when switching bundles; keep the same server/Drive files. Open a working notebook copy in VS Code/Colab.\nKnown project/data/Validation-cache/LR/MLP paths from your reported runs are configured; verify these fields and hashes. No Train/Test vectors need staging for recovery.\nInstall pinned reporting/recovery requirements, restart, skip installation on rerun. Pure saved-prediction reporting requires only the lighter report lock, with no Torch/sklearn.\nSet RUN_REPORTS=True to recover missing per-row Validation probabilities on CPU from saved final heads, then create canonical reports/bootstrap/paired comparisons. No fitting/threshold refitting occurs.\nInspect HTML/summary/caveats, then set FREEZE_SELECTION=True. Only hierarchy-valid complete candidates with all primary metrics can be selected. Near ties/uncertainty and all historical contenders are retained.\nAll outputs are new artifacts under project/reports/output01_step6. Original model runs, caches, historical selections and Test data remain untouched.\n"
    )
    with tempfile.TemporaryDirectory(prefix="output01_val_import_") as temp:
        with zipfile.ZipFile(out / "code_bundle.zip") as z:
            z.extractall(temp)
        code = (
            "import sys;sys.path.insert(0,"
            + repr(temp)
            + ');from brandbridge_output01 import val_reports,val_compare,val_cli;assert "torch" not in sys.modules;assert "transformers" not in sys.modules'
        )
        subprocess.run(
            [sys.executable, "-I", "-c", code],
            cwd=temp,
            check=True,
            capture_output=True,
            text=True,
        )
    metadata = {
        "version": version,
        "code_hashes": hashes,
        "source_training_manifest_sha256": digest(package / "manifest.json"),
        "git_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
        ).strip(),
        "git_dirty": bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"], cwd=REPO, text=True
            ).strip()
        ),
        "isolated_cpu_report_import_no_torch_passed": True,
        "notebook_static_compile_passed": True,
        "real_reports_generated_locally": False,
        "cloud_models_read_locally": False,
        "test_evaluated": False,
        "files": {
            p.name: {"sha256": digest(p), "bytes": p.stat().st_size}
            for p in sorted(out.iterdir())
        },
    }
    (out / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n")
    with zipfile.ZipFile(
        out / "validation_starter.zip", "x", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for p in sorted(out.iterdir()):
            if p.name != "validation_starter.zip":
                z.write(p, p.name)
    return out, True
