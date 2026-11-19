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
    from experiments.output_01.annotation_v11.ablation_release import (
        notebook as template,
    )

    nb = template(version, hashes)
    nb["cells"] = nb["cells"][:8]
    for cell in nb["cells"]:
        text = (
            "".join(cell["source"])
            .replace("brandbridge_ablation_v12", "brandbridge_per_head")
            .replace(
                'SAVE = PROJECT / "ablation_v12" / VERSION',
                'SAVE = PROJECT / "per_head_checkpoint" / VERSION',
            )
        )
        cell["source"] = text.splitlines(keepends=True)
    nb["cells"][0]["source"] = [
        "# BrandBridge — per-head checkpoint selection (CPU)\nNo retraining, encoder loading, database or Test access. Each head retains its matching trunk. Category is selected first; child candidates use its predicted parents.\n"
    ]
    command = """command=[PYTHON,"-m","brandbridge_output01_v12.per_head","--package",str(PACKAGE),"--validation-cache",str(LOCAL_CACHES["validation"]),"--run",str(BASELINE),"--local-root",str(STAGE/"per_head_work"),"--output-root",str(SAVE)]
subprocess.run(command,env=ENV,check=True)
for result in SAVE.glob("per_head_*/result.json"):
    print(json.loads(result.read_text()))
"""
    nb["cells"].append(
        {
            "cell_type": "code",
            "metadata": {},
            "execution_count": None,
            "outputs": [],
            "source": command.splitlines(keepends=True),
        }
    )
    for index, cell in enumerate(nb["cells"]):
        cell["id"] = hashlib.sha256(
            (str(index) + "".join(cell["source"])).encode()
        ).hexdigest()[:12]
        if cell["cell_type"] == "code":
            compile("".join(cell["source"]), "<per-head>", "exec")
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
        "output01_per_head_"
        + hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:12]
    )
    output_root = Path(output_root).resolve()
    if not output_root.is_relative_to(ROOT / ".local/output_01/per_head_checkpoint"):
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
    (out / "BrandBridge_Output01_Per_Head_Checkpoint_Selection.ipynb").write_text(
        json.dumps(nb, indent=1) + "\n"
    )
    guide = f"""# Per-head checkpoint selection
Upload this code-only starter ZIP to BrandBridge_Output01_FrozenE5_v1/ on Drive.
Open BrandBridge_Output01_Per_Head_Checkpoint_Selection.ipynb in VS Code with a Colab Python3.12 CPU runtime. Run the cells in order. Existing frozen v1.1 data ZIP and embeddings are reused; no data upload or model fitting is needed.
Source MLP: runs_annotation_v11/output01_annotation_v11_678478a9ec34/mlp_v11_20261119T083901Z_0ce41602.
Selection uses all eligible validation rows, fixed0.5 thresholds and earliest tied epoch. Category is selected first; children use its predictions. Thresholds are fitted once afterwards. Public-observable reporting is primary. Up to five complete matching trunk/head checkpoints are retained, with a save/load prediction check.
Outputs: project/per_head_checkpoint/{version}/per_head_<identity>/ including bundle/, result.json, comparison.json, validation reports and epoch_head_scores.csv. No historical selections are replaced.
Run All performs CPU validation inference and reporting, not training. Safe verified logit caches permit resume. No Test access. Validation reuse introduces selection optimism; these are proxy-reference results, not independently reviewed gold. Historical internal Test has already been examined; external unseen remains untouched.
Local preparation only: real checkpoint selection has not run here.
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
        / "notebooks/model_experiments/BrandBridge_Output01_Per_Head_Checkpoint_Selection.ipynb"
    )
    shutil.copyfile(
        out / "BrandBridge_Output01_Per_Head_Checkpoint_Selection.ipynb", target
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
