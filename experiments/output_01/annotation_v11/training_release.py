"""Allowlisted manual Colab release for v1.1 head training and comparison."""

import copy
import hashlib
import json
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from experiments.output_01.annotation_v11.build import ROOT
from experiments.output_01.portable.brandbridge_output01.reader import digest
from experiments.output_01.portable.brandbridge_output01.val_io import seal, verified
from experiments.output_01.portable_v11.brandbridge_output01_v11.head_training import (
    DEFAULT,
)

BASE = ROOT / "experiments/output_01/portable/brandbridge_output01"
NEW = ROOT / "experiments/output_01/portable_v11/brandbridge_output01_v11"
PINS = {
    "torch": "2.6.0",
    "numpy": "2.2.6",
    "pyarrow": "26.0.1",
    "PyYAML": "6.0.3",
    "scikit-learn": "1.6.1",
    "scipy": "1.15.3",
    "joblib": "1.4.2",
    "threadpoolctl": "3.6.0",
    "regex": "2024.11.6",
}


def notebook(version, hashes):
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
        compile(text, "<v11-notebook>", "exec")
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
        "# BrandBridge — annotation v1.1: LR + MLP + matched validation comparison\n128-token frozen caches only. No encoder download, DB access or internal Test. Historical artifacts are read-only. Isolated dependency environment avoids the previous Colab conflicts.\n"
    )
    code('from google.colab import drive\ndrive.mount("/content/drive")\n')
    code(
        """from pathlib import Path
import datetime, hashlib, json, os, shutil, subprocess, sys, uuid, zipfile
PROJECT = Path("/content/drive/MyDrive/BrandBridge_Output01_FrozenE5_v1")
VERSION = """
        + repr(version)
        + """
RELEASE = PROJECT / "code" / VERSION
STARTER = PROJECT / (VERSION + "_starter.zip")
# Optional automatic extraction into the explicit new Drive code destination.
if not RELEASE.exists() and STARTER.is_file():
    with zipfile.ZipFile(STARTER) as z:
        for name in z.namelist():
            if not name.startswith(VERSION+"/") or not (PROJECT/"code"/name).resolve().is_relative_to((PROJECT/"code").resolve()): raise ValueError("Unsafe starter ZIP path")
        z.extractall(PROJECT/"code")
CACHE_DIRS = {
 "train": PROJECT / "caches/777a1fe4fa81d219484a1c95c63a9de2e56ca61b7fa4f54c3396f58a7d202e34/train",
 "validation": PROJECT / "caches/e1b69be7c8f8015faeee957fe161054720b522880f7bdd5bbb3ce64ecba63a59/validation",
}
OLD_RUNS = {
 "lr": PROJECT / "runs/lr_20261118T164218841437Z_46ecf904",
 "mlp": PROJECT / "runs/mlp_20261118T164904369933Z_0a2f4ca4",
}
DEVICE = "cuda"  # choose "cpu" explicitly if needed
RUN_LR = True
RUN_MLP = True
RUN_COMPARISON = True
STAGE = Path("/content/brandbridge_annotation_v11") / VERSION
SAVE = PROJECT / "runs_annotation_v11" / VERSION
STATE_FILE = SAVE / "notebook_state.json"
if not PROJECT.is_dir(): raise ValueError("Mount Drive and set the actual project root")
"""
    )
    code(
        """EXPECTED = """
        + repr(hashes)
        + """
def sha(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda:f.read(1048576),b""): h.update(b)
    return h.hexdigest()
for name,expected in EXPECTED.items():
    if sha(RELEASE/name)!=expected: raise ValueError("Wrong release artifact: "+name)
print({"release_verified":True,"training_enabled":RUN_LR or RUN_MLP,"test_accessed":False})
"""
    )
    md(
        "## Isolated environment\nRun once per Colab server. The notebook kernel itself needs no restart: heavy ML imports execute in the isolated Python process. No global package uninstalls.\n"
    )
    code("""if sys.version_info[:2] not in ((3,11),(3,12)): raise RuntimeError("Choose Python 3.11/3.12")
STAGE.mkdir(parents=True,exist_ok=True)
bootstrap=STAGE/"bootstrap"
if not (bootstrap/"virtualenv").exists():
    subprocess.run([sys.executable,"-m","pip","install","--target",str(bootstrap),"virtualenv==20.29.1"],check=True)
env_boot={**os.environ,"PYTHONPATH":str(bootstrap)}
venv=STAGE/"venv"
if not (venv/"bin/python").is_file():
    subprocess.run([sys.executable,"-m","virtualenv",str(venv)],env=env_boot,check=True)
PYTHON=str(venv/"bin/python")
subprocess.run([PYTHON,"-m","pip","install","-r",str(RELEASE/"requirements-heads-v11.lock.txt")],check=True)
subprocess.run([PYTHON,"-m","pip","check"],check=True)
""")
    code("""def extract_verified(archive,destination):
    destination.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for n in z.namelist():
            target=(destination/n).resolve()
            if not target.is_relative_to(destination.resolve()): raise ValueError("Unsafe ZIP path")
        z.extractall(destination)
print({"cpu_count":os.cpu_count(),"disk_free_bytes":shutil.disk_usage(STAGE).free})
CODE=STAGE/"code"
extract_verified(RELEASE/"code_bundle.zip",CODE)
extract_verified(RELEASE/"training_v11.zip",STAGE/"data")
PACKAGE=STAGE/"data/training_v11"
# Stage exact completed Train/validation caches only, including their completion-listed files.
LOCAL_CACHES={}
for split,source in CACHE_DIRS.items():
    if source.name!=split or not source.resolve().is_relative_to((PROJECT/"caches").resolve()): raise ValueError("Set exact explicit cache directories")
    complete=json.loads((source/"complete.json").read_text())
    if complete["identity"]["split"]!=split: raise ValueError("Cache split mismatch")
    dest=STAGE/"caches"/source.parent.name/split
    for name,info in complete["files"].items():
        s=(source/name).resolve()
        if not s.is_relative_to(source.resolve()): raise ValueError("Unsafe cache manifest path")
        d=dest/name;d.parent.mkdir(parents=True,exist_ok=True)
        if not d.exists() or sha(d)!=info["sha256"]: shutil.copyfile(s,d)
        if sha(d)!=info["sha256"]: raise ValueError("Cache copy hash mismatch")
    shutil.copyfile(source/"complete.json",dest/"complete.json")
    LOCAL_CACHES[split]=dest
ENV={**os.environ,"PYTHONPATH":str(CODE),"OMP_NUM_THREADS":"4","MKL_NUM_THREADS":"4"}
subprocess.run([PYTHON,"-c", "import torch,json; print(json.dumps({'cuda':torch.cuda.is_available(),'gpu':torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,'encoder_loaded':False}))"],env=ENV,check=True)
if DEVICE not in ("cpu","cuda"): raise ValueError("Select cpu or cuda explicitly")
if DEVICE=="cuda": subprocess.run([PYTHON,"-c","import torch; assert torch.cuda.is_available(), 'GPU missing; select GPU server or explicitly use cpu'"],env=ENV,check=True)
CONFIG=json.loads((RELEASE/"heads_v11.json").read_text());CONFIG["device"]=DEVICE
CONFIG_FILE=STAGE/"resolved_heads_v11.json";CONFIG_FILE.write_text(json.dumps(CONFIG,indent=2))
BASE=[PYTHON,"-m","brandbridge_output01_v11.head_cli"]
ARGS=["--package",str(PACKAGE),"--train-cache",str(LOCAL_CACHES["train"]),"--validation-cache",str(LOCAL_CACHES["validation"]),"--config",str(CONFIG_FILE)]
def invoke(command,extra=()):
    process=subprocess.Popen(BASE+[command]+ARGS+list(extra),env=ENV,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    last=None
    for line in process.stdout:
        print(line,end="")
        try: last=json.loads(line)
        except json.JSONDecodeError: pass
    if process.wait()!=0: raise RuntimeError("Command failed; prior verified checkpoints preserved: "+command)
    return last
state=json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {"version":VERSION,"runs":{}}
if state["version"]!=VERSION: raise ValueError("Resume release identity mismatch")
def save_state():
    SAVE.mkdir(parents=True,exist_ok=True)
    tmp=STATE_FILE.with_suffix(".partial.json");tmp.write_text(json.dumps(state,indent=2));tmp.replace(STATE_FILE)
""")
    code("""audit=invoke("audit-inputs")
assert audit["rows"]=={"train":75346,"validation":9150}, audit
assert audit["per_head"]["train"]=={"category":75346,"subcategory":50630,"subject_tags":52852,"editorial_format":52852,"intent":48061},audit
assert audit["per_head"]["validation"]=={"category":9150,"subcategory":6089,"subject_tags":6477,"editorial_format":6477,"intent":5851},audit
print({"v11_masks_and_old_cache_alignment_verified":True,"test_accessed":False})
""")
    md(
        "## Execute LR and MLP\nBoth training runs are enabled for this requested workflow. Run these cells after the audit succeeds; set the corresponding flags False only for an audit-only session. Run IDs are saved before fitting; committed checkpoints resume explicitly. No new embeddings are computed.\n"
    )
    code("""def train(kind):
    if kind not in state["runs"]:
        state["runs"][kind]={"run_id":kind+"_v11_"+datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"_"+uuid.uuid4().hex[:8]};save_state()
    record=state["runs"][kind];runid=record["run_id"];remote=SAVE/runid
    if remote.exists() and not (remote/"latest.json").is_file(): raise RuntimeError("Uncommitted partial run retained. Set a new run ID in state before retrying; do not overwrite it.")
    flag="--resume-run-id" if (remote/"latest.json").exists() else "--run-id"
    result=invoke("train-"+kind,["--execute-full-run",flag,runid,"--local-root",str(STAGE/"runs"),"--save-root",str(SAVE)])
    record["result"]=result;save_state();return result
if RUN_LR: print(train("lr"))
else: print("LR disabled. Set RUN_LR=True to execute.")
""")
    code("""if RUN_MLP: print(train("mlp"))
else: print("MLP disabled. Set RUN_MLP=True to execute.")
""")
    md(
        "## CPU-only matched validation comparison and new selection\nComparison is enabled and runs after both new training runs complete. This re-scores historical LR/MLP with their saved thresholds and new runs with their validation-tuned thresholds on identical v1.1 masks. It saves full per-label reports, tag scopes, language/provenance breakdowns, paired component-bootstrap intervals (1,000), predictions and a separate frozen selected v1.1 bundle. No internal Test.\n"
    )
    code("""if RUN_COMPARISON:
    for kind in ("lr","mlp"):
        if not state["runs"].get(kind,{}).get("result"): raise ValueError("Complete both new runs first")
    report_config={**CONFIG,"device":"cpu"};CONFIG_FILE.write_text(json.dumps(report_config,indent=2))
    extra=["--old-lr",str(OLD_RUNS["lr"]),"--old-mlp",str(OLD_RUNS["mlp"]),"--new-lr",str(SAVE/state["runs"]["lr"]["run_id"]),"--new-mlp",str(SAVE/state["runs"]["mlp"]["run_id"]),"--save-root",str(PROJECT/"reports_annotation_v11"/VERSION)]
    try:
        result=invoke("compare-validation",extra);state["comparison"]=result;save_state();print(result)
    finally:
        CONFIG_FILE.write_text(json.dumps(CONFIG,indent=2))
else: print("Comparison disabled. Set RUN_COMPARISON=True after both fits finish.")
""")
    for index, cell in enumerate(cells):
        cell["id"] = hashlib.sha256(
            (str(index) + "".join(cell["source"])).encode()
        ).hexdigest()[:12]
    return {
        "cells": cells,
        "metadata": {
            "kernelspec": {
                "display_name": "Python 3",
                "language": "python",
                "name": "python3",
            },
            "language_info": {"name": "python", "version": "3.12"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }


def build_release(package, output_root):
    package = Path(package).resolve()
    verified(package)
    if (
        json.loads((package / "annotation_contract.json").read_text())[
            "annotation_policy"
        ]
        != DEFAULT["annotation_policy"]
    ):
        raise ValueError("wrong training dataset")
    upstream = json.loads((NEW / "UPSTREAM.json").read_text())
    if any(digest(BASE / name) != sha for name, sha in upstream.items()):
        raise ValueError("historical source modules drifted")
    newfiles = sorted(NEW.glob("*.py")) + [NEW / "UPSTREAM.json"]
    basefiles = [BASE / name for name in upstream]
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    )
    identity = {
        "new": {p.name: digest(p) for p in newfiles},
        "legacy": upstream,
        "package_manifest_sha256": digest(package / "manifest.json"),
        "pins": PINS,
        "release_builder_sha256": digest(Path(__file__)),
    }
    version = (
        "output01_annotation_v11_"
        + hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:12]
    )
    output_root = Path(output_root).resolve()
    if not output_root.is_relative_to(ROOT / ".local/output_01/annotation_v11"):
        raise ValueError("private explicit v1.1 output root required")
    out = (
        output_root
        / ("training_release_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ"))
        / version
    )
    out.mkdir(parents=True, exist_ok=False)
    with ZipFile(out / "code_bundle.zip", "w", compression=ZIP_DEFLATED) as z:
        for directory, files in [
            ("brandbridge_output01", basefiles),
            ("brandbridge_output01_v11", newfiles),
        ]:
            for p in files:
                z.write(p, directory + "/" + p.name)
    with ZipFile(out / "training_v11.zip", "w", compression=ZIP_DEFLATED) as z:
        for p in sorted(package.rglob("*")):
            if p.is_file():
                z.write(p, "training_v11/" + str(p.relative_to(package)))
    (out / "requirements-heads-v11.lock.txt").write_text(
        "\n".join(f"{k}=={v}" for k, v in PINS.items()) + "\n"
    )
    config = copy.deepcopy(DEFAULT)
    config["release_provenance"] = {
        "git_revision": revision,
        "git_dirty": dirty,
        "code_bundle_sha256": digest(out / "code_bundle.zip"),
        "release": version,
    }
    (out / "heads_v11.json").write_text(json.dumps(config, indent=2) + "\n")
    hashes = {
        name: digest(out / name)
        for name in (
            "code_bundle.zip",
            "training_v11.zip",
            "requirements-heads-v11.lock.txt",
            "heads_v11.json",
        )
    }
    nb = notebook(version, hashes)
    (out / "BrandBridge_Output01_Annotation_v11_Training.ipynb").write_text(
        json.dumps(nb, indent=1) + "\n"
    )
    guide = f"""# Run annotation v1.1 training\n\n1. Upload the starter ZIP directly into `BrandBridge_Output01_FrozenE5_v1/` on Drive. The config cell extracts it automatically into the new code folder if absent. The resulting folder is:\n   `BrandBridge_Output01_FrozenE5_v1/code/{version}/`\n2. Open `BrandBridge_Output01_Annotation_v11_Training.ipynb` in VS Code connected to a Colab Python3.12 GPU runtime (or directly in Colab).\n3. Run mount/config/hash/install/staging/audit cells in order. Existing exact cache and baseline-run paths are prefilled. The isolated environment avoids global package conflicts and kernel restarts.\n4. Both training flags are already enabled. Run the LR and MLP cells (or Run All after configuring). No re-embedding, DB access or Test.\n5. Comparison is already enabled and runs after the two new fits. New runs go to runs_annotation_v11; comparison/frozen selection goes to reports_annotation_v11. Old runs/results remain intact.\n\nThe local checks and fixture fits do not constitute a real Colab run. Full training and comparison must execute in the hosted runtime. Keep internal Test closed. This ZIP contains Train/validation only; no internal Test, DB, .env or credentials.\n"""
    (out / "README.md").write_text(guide)
    seal(
        out,
        {
            "version": version,
            "identity": identity,
            "source_revision": revision,
            "source_dirty": dirty,
            "training_executed": False,
            "test_accessed": False,
        },
    )
    starter = out.parent / (version + "_starter.zip")
    with ZipFile(starter, "w", compression=ZIP_DEFLATED) as z:
        for p in sorted(out.iterdir()):
            z.write(p, version + "/" + p.name)
    (out.parent / "CHECKSUMS.json").write_text(
        json.dumps(
            {
                "starter_zip": {
                    "path": str(starter),
                    "sha256": digest(starter),
                    "bytes": starter.stat().st_size,
                },
                "version": version,
            },
            indent=2,
        )
        + "\n"
    )
    target = (
        ROOT
        / "notebooks/model_experiments/BrandBridge_Output01_Annotation_v11_Training.ipynb"
    )
    shutil.copyfile(out / "BrandBridge_Output01_Annotation_v11_Training.ipynb", target)
    return {
        "release": str(out),
        "starter_zip": str(starter),
        "notebook": str(target),
        "version": version,
        "sha256": digest(starter),
        "training_executed": False,
        "test_accessed": False,
    }
