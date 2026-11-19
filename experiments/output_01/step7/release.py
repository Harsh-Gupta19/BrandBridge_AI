"""Offline final-evaluation starter: metadata only; no Test row staging/scoring."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import yaml

from experiments.output_01.audit import digest
from experiments.output_01.step4.release import PINS as ENCODER_PINS
from experiments.output_01.step6.release import FILES as REPORT_FILES
from experiments.output_01.step6.release import RECOVERY_PINS

REPO = Path(__file__).resolve().parents[3]
FILES = (
    *REPORT_FILES,
    "preprocessing.py",
    "embedding_runtime.py",
    "test_contract.py",
    "test_evaluation.py",
    "test_cli.py",
)
PINS = {**RECOVERY_PINS, **ENCODER_PINS}


def notebook(version, code_hash, pins_hash, spec_hash):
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
        compile(text, "<final-evaluation-notebook>", "exec")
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
        "# BrandBridge — explicit internal Test final evaluation\nSeparate external unseen data stays untouched. Policy freeze reads no Test rows. Staging and scoring are disabled by default. Keep a working notebook copy outside checksummed artefacts. This notebook never retrains, changes thresholds or changes the Validation-selected winner.\n"
    )
    code('from google.colab import drive\ndrive.mount("/content/drive")\n')
    code(
        """from pathlib import Path
import hashlib, importlib.metadata, json, subprocess, sys, zipfile
project=Path("/content/drive/MyDrive/BrandBridge_Output01_FrozenE5_v1")
VERSION="""
        + repr(version)
        + """
RELEASE=project/"code"/VERSION
TRAINING_PACKAGE=project/"datasets/snapshot_20261118T131611050618Z/train_validation/training_upload"
SELECTED=project/"reports/output01_step6/selected_bundles/validation_selected_fb15d4ba69b75d2f04621ba5"
OUTPUT=project/"final_evaluation/output01_internal_test_v1"
LOCAL=Path("/content/brandbridge_output01_final_evaluation")
FREEZE_EVALUATION_POLICY=False
RUN_FINAL_EVALUATION=False
RESUME=False
ALLOW_MODEL_DOWNLOAD=False
DEVICE="cuda"  # Explicitly choose "cpu" if desired; no silent fallback.
FROZEN_POLICY_DIR=""  # Set exact printed policy directory after policy freeze.
INTERNAL_TEST_PACKAGE=""  # Only the protected package produced by explicit local staging.
ENCODER_ROOT=""  # Existing pinned model snapshot, or explicitly allow the public model download.
def checksum(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda:f.read(1048576),b""): h.update(block)
    return h.hexdigest()
assert checksum(RELEASE/"code_bundle.zip")=="""
        + repr(code_hash)
        + """
assert checksum(RELEASE/"requirements-final-evaluation.lock.txt")=="""
        + repr(pins_hash)
        + """
assert checksum(RELEASE/"source_spec.json")=="""
        + repr(spec_hash)
        + """
print({"code_and_policy_assets_verified":True,"real_test_execution_enabled":RUN_FINAL_EVALUATION})
"""
    )
    code("""if sys.version_info[:2] not in ((3,11),(3,12)): raise RuntimeError("Use the pinned Python3.12 runtime")
subprocess.run([sys.executable,"-m","pip","uninstall","-y","torchvision","fastai","timm"],check=True)
subprocess.run([sys.executable,"-m","pip","install","--upgrade","-r",str(RELEASE/"requirements-final-evaluation.lock.txt")],check=True)
print("Restart the kernel after installation; rerun mount/config/hash cells, then skip this install cell.")
""")
    code(
        """PINS="""
        + repr(PINS)
        + """
for name,expected in PINS.items():
    if importlib.metadata.version(name)!=expected: raise RuntimeError("Dependency mismatch: "+name)
subprocess.run([sys.executable,"-m","pip","check"],check=True)
code_root=LOCAL/VERSION
code_root.mkdir(parents=True,exist_ok=True)
ALLOWED="""
        + repr(["brandbridge_output01/" + n for n in FILES])
        + """
with zipfile.ZipFile(RELEASE/"code_bundle.zip") as z:
    if set(z.namelist())!=set(ALLOWED): raise ValueError("Code allowlist mismatch")
    z.extractall(code_root)
loaded=sys.modules.get("brandbridge_output01")
if loaded is not None and not Path(loaded.__file__).resolve().is_relative_to(code_root.resolve()): raise RuntimeError("Restart kernel before changing bundles")
sys.path.insert(0,str(code_root))
from brandbridge_output01.test_contract import freeze_policy, read_policy
from brandbridge_output01.test_evaluation import evaluate_test
print({"ready":True,"test_opened":False,"fitting_enabled":False})
"""
    )
    code("""if FREEZE_EVALUATION_POLICY:
    policy_root=freeze_policy(SELECTED,TRAINING_PACKAGE,RELEASE/"source_spec.json",LOCAL/"policy_stage",OUTPUT)
    print({"frozen_policy":str(policy_root),"test_opened":False})
else:
    print("Policy freeze disabled. Set FREEZE_EVALUATION_POLICY=True to bind the selected bundle, metric/reference/split contracts without opening Test data.")
""")
    md(
        "## Later explicit staging\nAfter freezing the policy, download that small complete policy folder to your local computer. Use the release's STAGE_INTERNAL_TEST.txt commands with --allow-test-staging. They copy only internal Test plus caption-free Test exclusion/gate metadata into a protected package. Upload that package separately under final_evaluation/, never into training_upload or training caches. Set its exact path and FROZEN_POLICY_DIR above. Do not upload the full quarantine or any external unseen data.\n"
    )
    code("""if RUN_FINAL_EVALUATION:
    if not FROZEN_POLICY_DIR or not INTERNAL_TEST_PACKAGE: raise ValueError("Set the exact frozen policy and staged internal Test package paths")
    policy_root=Path(FROZEN_POLICY_DIR)
    policy=read_policy(policy_root)
    if not ENCODER_ROOT:
        if not ALLOW_MODEL_DOWNLOAD: raise ValueError("Configure the existing pinned encoder root or explicitly allow the public pinned download")
        from brandbridge_output01.embedding_runtime import download_pinned
        model_root,_=download_pinned(LOCAL/"hub",allow_download=True)
    else:
        model_root=Path(ENCODER_ROOT)
    result=evaluate_test(policy_root,SELECTED,TRAINING_PACKAGE,Path(INTERNAL_TEST_PACKAGE),model_root,
                         LOCAL/"evaluation_stage",OUTPUT,execute=True,resume=RESUME,device=DEVICE)
    print({"internal_test_report":str(result),"validation_selected_winner_preserved":True,"external_unseen_accessed":False})
else:
    print("Internal Test scoring disabled. Do not enable until ready for explicit final evaluation; no Test inference/scoring ran.")
""")
    md(
        "## Outputs and resumption\nOpen report_test.html / internal_test_summary.md. metrics_test.json uses the same primary head keys/definitions as Validation. predictions_test.parquet and source_metadata_test.parquet are private, caption-free row artefacts. Audit gate/exclusion counts, weak/proxy versus reviewed strata and bootstrap caveats. Set RESUME=True only for the identical frozen contract, source, environment and device. Verified chunks are retained; mismatches stop. No Test-based winner selection, threshold fitting or external confirmation occurs.\n"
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
    config = yaml.safe_load(config_path.read_text())["step7"]
    # Deliberately metadata-only: do not hash/open either Test/quarantine Parquet here.
    test_manifest = REPO / config["test_manifest"]
    q_manifest = REPO / config["quarantine_manifest"]
    t = json.loads(test_manifest.read_text())
    q = json.loads(q_manifest.read_text())
    if (
        t["metadata"]["source_manifest_sha256"]
        != q["metadata"]["source_manifest_sha256"]
    ):
        raise ValueError("Test/quarantine metadata snapshot mismatch")
    spec = {
        "snapshot_sha256": t["metadata"]["source_manifest_sha256"],
        "test_manifest_sha256": digest(test_manifest),
        "quarantine_manifest_sha256": digest(q_manifest),
        "test_parquet_sha256": t["files"]["internal_test.parquet"]["sha256"],
        "test_rows": t["metadata"]["rows"],
        "embedding_dependency_pins": ENCODER_PINS,
    }
    output = Path(os.environ[config["output_env"]]).resolve()
    if not output.is_relative_to(REPO / ".local/output_01/step7"):
        raise ValueError(
            "final-evaluation release must use explicit private repo .local/output_01/step7 root"
        )
    out = output / (
        "final_evaluation_release_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    )
    out.mkdir(parents=True, exist_ok=False)
    portable = REPO / "experiments/output_01/portable/brandbridge_output01"
    hashes = {n: digest(portable / n) for n in FILES}
    version = (
        "output01_internal_test_v1_"
        + __import__("hashlib")
        .sha256(json.dumps(hashes, sort_keys=True).encode())
        .hexdigest()[:12]
    )
    with zipfile.ZipFile(
        out / "code_bundle.zip", "x", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for n in FILES:
            z.write(portable / n, "brandbridge_output01/" + n)
    (out / "requirements-final-evaluation.lock.txt").write_text(
        "\n".join(k + "==" + v for k, v in PINS.items()) + "\n"
    )
    (out / "source_spec.json").write_text(json.dumps(spec, indent=2) + "\n")
    nb = notebook(
        version,
        digest(out / "code_bundle.zip"),
        digest(out / "requirements-final-evaluation.lock.txt"),
        digest(out / "source_spec.json"),
    )
    (out / "BrandBridge_Output01_Internal_Test.ipynb").write_text(
        json.dumps(nb, ensure_ascii=False, indent=2) + "\n"
    )
    stage_commands = [
        "NO TEST DATA IS INCLUDED OR STAGED BY THIS RELEASE.",
        "1. Upload extracted release into project/code/"
        + version
        + "/ and open a working notebook copy.",
        "2. Freeze policy in notebook without Test rows. Download its complete printed policy directory locally.",
        "3. Only when explicitly launching final evaluation, run from the repository root:",
        "",
        "/opt/anaconda3/envs/brandbridge/bin/python scripts/evaluate_output_01_test.py stage-internal-test",
        "  --policy '/absolute/path/to/downloaded/policy-directory'",
        "  --test-source " + shlex.quote(str(test_manifest.parent)),
        "  --quarantine-source " + shlex.quote(str(q_manifest.parent)),
        '  --local-root "$PWD/.local/output_01/step7/staging"',
        '  --output-root "$PWD/.local/output_01/step7/staged_internal_test"',
        "  --allow-test-staging",
        "",
        "4. Upload ONLY the complete internal_test_packages/<hash>/ output directory separately into project/final_evaluation/internal_test_packages/<hash>/.",
        "Do not upload the quarantine source, DB, external unseen data or old protected external posts.",
        "5. Set exact FROZEN_POLICY_DIR and INTERNAL_TEST_PACKAGE paths in notebook. Configure encoder root or explicit pinned public download. Set RUN_FINAL_EVALUATION=True only when ready.",
        "6. RESUME=True reuses verified chunks for identical contracts only. Uncommitted chunks are refused; preserve them and use a fresh output root.",
        "No automatic fitting, threshold adjustment or Test-based selection is implemented.",
    ]
    # Render a single directly executable shell command with continuation lines.
    for i in range(5, 11):
        stage_commands[i] += " " + chr(92)
    (out / "STAGE_INTERNAL_TEST.txt").write_text("\n".join(stage_commands) + "\n")
    with tempfile.TemporaryDirectory() as temp:
        with zipfile.ZipFile(out / "code_bundle.zip") as z:
            z.extractall(temp)
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                "import sys;sys.path.insert(0,"
                + repr(temp)
                + ");from brandbridge_output01.test_evaluation import evaluate_test;\ntry: evaluate_test(None,None,None,None,None,None,None)\nexcept ValueError as e: assert 'Explicit' in str(e)\nelse: raise AssertionError('unguarded execution')\nassert 'torch' not in sys.modules;assert 'transformers' not in sys.modules",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    metadata = {
        "version": version,
        "code_hashes": hashes,
        "source_spec": spec,
        "git_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
        ).strip(),
        "git_dirty": bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"], cwd=REPO, text=True
            ).strip()
        ),
        "real_test_rows_opened": False,
        "real_test_inference_or_scoring": False,
        "external_unseen_accessed": False,
        "notebook_static_compile_passed": True,
        "isolated_guard_no_torch_or_encoder_import_passed": True,
        "files": {
            p.name: {"sha256": digest(p), "bytes": p.stat().st_size}
            for p in sorted(out.iterdir())
        },
    }
    (out / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n")
    with zipfile.ZipFile(
        out / "internal_test_starter.zip", "x", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for p in sorted(out.iterdir()):
            if p.name != "internal_test_starter.zip":
                z.write(p, p.name)
    return out, True
