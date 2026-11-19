"""Versioned v1.2 experiment release; frozen v1.1 labels/data and artifacts preserved."""

import copy
import hashlib
import json
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from experiments.output_01.annotation_v11.build import ROOT
from experiments.output_01.annotation_v11.training_release import (
    PINS,
)
from experiments.output_01.annotation_v11.training_release import (
    notebook as base_notebook,
)
from experiments.output_01.portable.brandbridge_output01.reader import digest
from experiments.output_01.portable.brandbridge_output01.val_io import seal, verified
from experiments.output_01.portable_v12.brandbridge_output01_v12.head_training import (
    DEFAULT,
)

BASE = ROOT / "experiments/output_01/portable/brandbridge_output01"
NEW = ROOT / "experiments/output_01/portable_v12/brandbridge_output01_v12"


def notebook(version, hashes):
    nb = base_notebook(version, hashes)
    nb["cells"] = nb["cells"][:8]
    for cell in nb["cells"]:
        text = (
            "".join(cell["source"])
            .replace("brandbridge_output01_v11", "brandbridge_output01_v12")
            .replace(
                "/content/brandbridge_annotation_v11",
                "/content/brandbridge_ablation_v12",
            )
            .replace(
                "requirements-heads-v11.lock.txt", "requirements-ablations.lock.txt"
            )
            .replace("heads_v11.json", "heads_v12.json")
        )
        text = (
            text.replace('DEVICE = "cuda"', 'DEVICE = "cpu"')
            .replace("RUN_LR = True", "RUN_LR = False")
            .replace("RUN_MLP = True", "RUN_MLP = False")
            .replace("RUN_COMPARISON = True", "RUN_COMPARISON = False")
            .replace(
                'SAVE = PROJECT / "runs_annotation_v11" / VERSION',
                'SAVE = PROJECT / "ablation_v12" / VERSION',
            )
        )
        text = text.replace(
            'extract_verified(RELEASE/"training_v11.zip",STAGE/"data")',
            'data_ref=json.loads((RELEASE/"data_reference.json").read_text())\nDATA_ARCHIVE=PROJECT/data_ref["existing_drive_relative_path"]\nif sha(DATA_ARCHIVE)!=data_ref["sha256"]: raise ValueError("Existing v1.1 training ZIP mismatch; no fallback")\nextract_verified(DATA_ARCHIVE,STAGE/"data")',
        )
        cell["source"] = text.splitlines(keepends=True)
    nb["cells"][0]["source"] = [
        "# BrandBridge — CPU intent diagnostics, then controlled v1.2 ablations\n",
        "No Test, new labels, encoder training or256-token inputs. Stage1 reconstructs saved epoch metrics with CPU inference only. Stage2 is separately enabled after inspecting these checks.\n",
    ]
    config = "".join(nb["cells"][2]["source"])
    config += """
RUN_DIAGNOSTICS = True
RUN_EXPERIMENTS = False
EXPERIMENT_DEVICE = "cuda"
BASELINE = PROJECT / "runs_annotation_v11/output01_annotation_v11_678478a9ec34/mlp_v11_20261119T083901Z_0ce41602"
HISTORICAL = OLD_RUNS["mlp"]
EPOCH_DIAGNOSTICS = SAVE / "intent_epoch_diagnostic"
"""
    nb["cells"][2]["source"] = config.splitlines(keepends=True)

    def md(text):
        nb["cells"].append(
            {
                "cell_type": "markdown",
                "metadata": {},
                "source": text.splitlines(keepends=True),
            }
        )

    def code(text):
        compile(text, "<v12-notebook>", "exec")
        nb["cells"].append(
            {
                "cell_type": "code",
                "metadata": {},
                "execution_count": None,
                "outputs": [],
                "source": text.splitlines(keepends=True),
            }
        )

    md(
        "## Stage1: recover intent validation metrics for saved epochs (CPU only)\nThis reads current-epoch weights, not best_state, and uses common v1.1 masks. It preserves both selected checkpoints. Missing epochs are disclosed. Progress is saved per epoch.\n"
    )
    code("""if RUN_DIAGNOSTICS:
    command=[PYTHON,"-m","brandbridge_output01_v12.intent_diagnostics","--package",str(PACKAGE),"--validation-cache",str(LOCAL_CACHES["validation"]),"--old-run",str(HISTORICAL),"--new-run",str(BASELINE),"--output",str(EPOCH_DIAGNOSTICS)]
    subprocess.run(command,env=ENV,check=True)
    result=json.loads((EPOCH_DIAGNOSTICS/"summary.json").read_text())
    print(result)
else: print("Epoch recovery disabled; fitting still requires a completed matching diagnostic.")
""")
    code("""print(json.loads((RELEASE/"diagnostic_evidence.json").read_text()))
print({"epoch_csv":str(EPOCH_DIAGNOSTICS/"epoch_intent_diagnostics.csv"),"training_started":False,"test_accessed":False})
""")
    md(
        "## Stage2: controlled experiments — disabled initially\nSet RUN_EXPERIMENTS=True and use a GPU (or explicit CPU) after the diagnostic check. Runs I/A/B/C/D/S use the existing v1.1 selection protocol. Public selection changes only in its own later baseline. No per-batch approvals or unplanned parameter search.\n"
    )
    code("""if RUN_EXPERIMENTS:
    command=[PYTHON,"-m","brandbridge_output01_v12.workflow","--package",str(PACKAGE),"--train-cache",str(LOCAL_CACHES["train"]),"--validation-cache",str(LOCAL_CACHES["validation"]),"--baseline",str(BASELINE),"--historical",str(HISTORICAL),"--local-root",str(STAGE/"workflow"),"--save-root",str(SAVE/"workflow"),"--epoch-diagnostics",str(EPOCH_DIAGNOSTICS),"--config",str(CONFIG_FILE),"--device",EXPERIMENT_DEVICE,"--execute-full-run"]
    subprocess.run(command,env=ENV,check=True)
    print(json.loads((SAVE/"workflow/workflow_result.json").read_text()))
else: print("No new training was started. Inspect the CPU epoch diagnostics first.")
""")
    for index, cell in enumerate(nb["cells"]):
        cell["id"] = hashlib.sha256(
            (str(index) + "".join(cell["source"])).encode()
        ).hexdigest()[:12]
        if cell["cell_type"] == "code":
            compile("".join(cell["source"]), "<v12-cell>", "exec")
    return nb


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
    newfiles = sorted(NEW.glob("*.py")) + [
        NEW / "UPSTREAM.json",
        NEW / "UPSTREAM_V11.json",
    ]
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
    v11 = ROOT / "experiments/output_01/portable_v11/brandbridge_output01_v11"
    source_v11 = json.loads((NEW / "UPSTREAM_V11.json").read_text())
    if any(digest(v11 / name) != sha for name, sha in source_v11.items()):
        raise ValueError("frozen v1.1 source modules drifted")
    evidence_file = (
        ROOT
        / ".local/output_01/ablation_v12/intent_log_diagnostic_20261119/read_only_findings.json"
    )
    existing_data = (
        ROOT
        / ".local/output_01/annotation_v11/training_release_20261119T081609772409Z/output01_annotation_v11_678478a9ec34/training_v11.zip"
    )
    if not existing_data.is_file():
        raise ValueError("explicit original v1.1 training ZIP absent; no fallback")
    with ZipFile(existing_data) as archive:
        if hashlib.sha256(
            archive.read("training_v11/manifest.json")
        ).hexdigest() != digest(package / "manifest.json"):
            raise ValueError("existing training ZIP dataset differs")
    data_reference = {
        "existing_drive_relative_path": "code/output01_annotation_v11_678478a9ec34/training_v11.zip",
        "sha256": digest(existing_data),
        "package_manifest_sha256": digest(package / "manifest.json"),
        "reuse_only": True,
    }
    identity = {
        "new": {p.name: digest(p) for p in newfiles},
        "legacy": upstream,
        "data_reference": data_reference,
        "package_manifest_sha256": digest(package / "manifest.json"),
        "pins": PINS,
        "release_builder_sha256": digest(Path(__file__)),
        "notebook_template_sha256": digest(Path(base_notebook.__code__.co_filename)),
        "diagnostic_evidence_sha256": digest(evidence_file),
    }
    version = (
        "output01_ablation_v12_"
        + hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:12]
    )
    output_root = Path(output_root).resolve()
    if not output_root.is_relative_to(ROOT / ".local/output_01/ablation_v12"):
        raise ValueError("private explicit v1.2 experiment output root required")
    out = (
        output_root
        / ("training_release_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ"))
        / version
    )
    out.mkdir(parents=True, exist_ok=False)
    with ZipFile(out / "code_bundle.zip", "w", compression=ZIP_DEFLATED) as z:
        for directory, files in [
            ("brandbridge_output01", basefiles),
            ("brandbridge_output01_v12", newfiles),
        ]:
            for p in files:
                z.write(p, directory + "/" + p.name)
    (out / "data_reference.json").write_text(
        json.dumps(data_reference, indent=2) + "\n"
    )
    (out / "requirements-ablations.lock.txt").write_text(
        "\n".join(f"{k}=={v}" for k, v in PINS.items()) + "\n"
    )
    config = copy.deepcopy(DEFAULT)
    config["release_provenance"] = {
        "git_revision": revision,
        "git_dirty": dirty,
        "code_bundle_sha256": digest(out / "code_bundle.zip"),
        "release": version,
    }
    (out / "heads_v12.json").write_text(json.dumps(config, indent=2) + "\n")
    hashes = {
        name: digest(out / name)
        for name in (
            "code_bundle.zip",
            "data_reference.json",
            "requirements-ablations.lock.txt",
            "heads_v12.json",
        )
    }
    evidence = (
        ROOT
        / ".local/output_01/ablation_v12/intent_log_diagnostic_20261119/read_only_findings.json"
    )
    shutil.copyfile(evidence, out / "diagnostic_evidence.json")
    hashes["diagnostic_evidence.json"] = digest(out / "diagnostic_evidence.json")
    nb = notebook(version, hashes)
    (
        out / "BrandBridge_Output01_Intent_Diagnostics_and_Ablations_v12.ipynb"
    ).write_text(json.dumps(nb, indent=1) + "\n")
    guide = f"""# Intent diagnostics and controlled v1.2 ablations

Annotation policy remains complete_within_detailed_finalized_v1.1; taxonomy v1.0.

1. Upload this small code-only starter ZIP into BrandBridge_Output01_FrozenE5_v1/ on Drive. It reuses your existing v1.1 data ZIP and completed caches; do not re-upload data.
2. Open BrandBridge_Output01_Intent_Diagnostics_and_Ablations_v12.ipynb in VS Code/Colab, Python3.12. CPU runtime is sufficient for the first stage.
3. Run All with the default RUN_DIAGNOSTICS=True, RUN_EXPERIMENTS=False. It reuses verified frozen vectors and reads saved epoch checkpoints; no model fitting or Test. Existing selections remain unchanged. Per-epoch intent F1/Unclear counts are reconstructed on common v1.1 validation masks, with saved partial progress.
4. Read the diagnostic summary and epoch CSV. The available log/LR findings are also in diagnostic_evidence.json. Training is not required to obtain these checks.
5. When proceeding with the already-authorized experiment plan, connect a GPU and set RUN_EXPERIMENTS=True. EXPERIMENT_DEVICE is cuda (or explicitly cpu). The workflow runs I (intent coefficient2), A/B/C/D/S, the separate public-selection baseline and a joint candidate from predeclared winners. C reuses frozen weights and thresholds; no refit. All runs use unique immutable generations and can resume.
6. A-D/S/I keep all-validation early stopping/threshold fitting/selection, and report public-observable first. The later baseline changes selection population only. No Test, abstention E or256-token run is executed.

C suppression applies to all tags with <20 positives in the relevant validation selection population. Missed positives remain false negatives. Re-enabling requires a new frozen data/model version; no live DB toggle.

Combined-factor rule is predeclared: include a factor only if its all-validation mean-five-head score strictly exceeds frozen v1.1 MLP; no adaptive searches. A and B can both qualify; joint performance must be measured. D uses square-root inverse-frequency weights normalized to mean TRAIN row weight1. S excludes only explicitly SYNTHETIC Train rows. I changes only intent loss1->2.

New outputs: project/ablation_v12/{version}/. No historical file is overwritten. This preparation has not run real checkpoint recovery or any new real-data fitting. Inspect full evidence rather than inferring success from file names.
"""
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
        / "notebooks/model_experiments/BrandBridge_Output01_Intent_Diagnostics_and_Ablations_v12.ipynb"
    )
    shutil.copyfile(
        out / "BrandBridge_Output01_Intent_Diagnostics_and_Ablations_v12.ipynb", target
    )
    return {
        "release": str(out),
        "starter_zip": str(starter),
        "notebook": str(target),
        "version": version,
        "sha256": digest(starter),
        "training_executed": False,
        "test_accessed": False,
    }
