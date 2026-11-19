"""Bounded hybrid/public-aligned A/C release; no new approaches or Test."""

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
from experiments.output_01.portable_v13.brandbridge_output01_v13.head_training import (
    DEFAULT,
)

BASE = ROOT / "experiments/output_01/portable/brandbridge_output01"
NEW = ROOT / "experiments/output_01/portable_v13/brandbridge_output01_v13"


def notebook(version, hashes):
    from experiments.output_01.annotation_v11.per_head_release import (
        notebook as template,
    )

    nb = template(version, hashes)
    nb["cells"] = nb["cells"][:8]
    for cell in nb["cells"]:
        text = (
            "".join(cell["source"])
            .replace("brandbridge_output01_v12", "brandbridge_output01_v13")
            .replace("brandbridge_per_head", "brandbridge_aligned_v13")
            .replace("heads_v12.json", "heads_v13.json")
            .replace('DEVICE = "cpu"', 'DEVICE = "cuda"')
            .replace(
                'SAVE = PROJECT / "per_head_checkpoint" / VERSION',
                'SAVE = PROJECT / "aligned_selection" / VERSION',
            )
        )
        if cell is nb["cells"][2]:
            text = text.split("RUN_DIAGNOSTICS = True")[0]
            text += '\nBASELINE = PROJECT / "runs_annotation_v11/output01_annotation_v11_678478a9ec34/mlp_v11_20261119T083901Z_0ce41602"\n'
        cell["source"] = text.splitlines(keepends=True)
    nb["cells"][0]["source"] = [
        "# BrandBridge — finish current-model selection\nHybrid first; fresh public-aligned baseline, A and C; A+C only if justified by the recorded rule. Existing frozen E5 embeddings, taxonomy and annotation masks stay fixed. GPU recommended for the two small head-training runs; no encoder fitting/download or Test. Other models and approaches are deferred until integration planning.\n"
    ]
    command = """command=[PYTHON,"-m","brandbridge_output01_v13.aligned_workflow","--package",str(PACKAGE),"--train-cache",str(LOCAL_CACHES["train"]),"--validation-cache",str(LOCAL_CACHES["validation"]),"--baseline",str(BASELINE),"--local-root",str(STAGE/"work"),"--save-root",str(SAVE),"--device",DEVICE,"--config",str(CONFIG_FILE),"--execute-training"]
subprocess.run(command,env=ENV,check=True)
for p in SAVE.glob("aligned_*/workflow_result.json"):
    result=json.loads(p.read_text())
    print({k:result[k] for k in ("output","hybrid_bundle","validation_selected_candidate","selected_bundle","test_accessed")})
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
    for i, c in enumerate(nb["cells"]):
        c["id"] = hashlib.sha256((str(i) + "".join(c["source"])).encode()).hexdigest()[
            :12
        ]
        if c["cell_type"] == "code":
            compile("".join(c["source"]), "<aligned-notebook>", "exec")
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
        NEW / "UPSTREAM_V12.json",
    ]
    prior = json.loads((NEW / "UPSTREAM_V12.json").read_text())
    old_root = ROOT / "experiments/output_01/portable_v12/brandbridge_output01_v12"
    if any(digest(old_root / name) != sha for name, sha in prior.items()):
        raise ValueError("historical v1.2 modules drifted")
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
        "template_chain": {
            name: digest(ROOT / "experiments/output_01/annotation_v11" / name)
            for name in (
                "per_head_release.py",
                "ablation_release.py",
                "training_release.py",
            )
        },
        "notebook_template_sha256": digest(Path(base_notebook.__code__.co_filename)),
        "diagnostic_evidence_sha256": digest(evidence_file),
    }
    version = (
        "output01_aligned_v13_"
        + hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:12]
    )
    output_root = Path(output_root).resolve()
    if not output_root.is_relative_to(ROOT / ".local/output_01/aligned_selection"):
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
            ("brandbridge_output01_v13", newfiles),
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
    (out / "heads_v13.json").write_text(json.dumps(config, indent=2) + "\n")
    hashes = {
        name: digest(out / name)
        for name in (
            "code_bundle.zip",
            "data_reference.json",
            "requirements-ablations.lock.txt",
            "heads_v13.json",
        )
    }
    evidence = (
        ROOT
        / ".local/output_01/ablation_v12/intent_log_diagnostic_20261119/read_only_findings.json"
    )
    shutil.copyfile(evidence, out / "diagnostic_evidence.json")
    hashes["diagnostic_evidence.json"] = digest(out / "diagnostic_evidence.json")
    nb = notebook(version, hashes)
    (out / "BrandBridge_Output01_Current_Best_Selection.ipynb").write_text(
        json.dumps(nb, indent=1) + "\n"
    )
    guide = f"""# Complete current-model selection before integration
1. Upload this small starter ZIP into My Drive/BrandBridge_Output01_FrozenE5_v1/. Open BrandBridge_Output01_Current_Best_Selection.ipynb in VS Code/Colab with Python3.12 and a GPU. Run the cells in order. The existing v1.1 dataset ZIP and frozen 128-token caches are verified and reused; no new data upload or encoder download/training.
2. Hybrid: original v1.1 epoch10 for category/subcategory/tags/formats, epoch6 for intent; original thresholds unchanged. Each head retains matching trunk. A separate bundle and reports are saved first.
3. Fresh PUBLIC baseline and A use identical seed42, optimization, masks and class balancing. Only A changes cross-cutting negative loss weight0.3->1.0. Both use public-observable post-threshold validation mean5-head early stopping (max40,patience5), save every epoch and then select each head by its public post-threshold metric, category first with predicted parent. Earliest ties; thresholds grid0.05..0.95, highest tie, fallback0.5 below20 positives; styles cap2.
4. C keeps PUBLIC weights and numeric thresholds and suppresses tags with <20 eligible public validation positives. Missed positives remain false negatives. No additional fitting for C.
5. If A and C separately improve public tag micro-F1 and do not reduce public mean5-head score, also measure A+C by applying suppression to A; no further fitting. Record the aligned-only winner, then select overall among HYBRID/PUBLIC/C/A/optional AC by public mean5-head score, ties favor that order. Hybrid remains separately available; no production bundle is replaced.
6. Outputs: project/aligned_selection/{version}/aligned_<identity>/workflow_result.json, leaderboard.csv, paired_vs_aligned_baseline.json, validation_selection.json and selections/<role>/per_head_<identity>/report.html and bundle/. Share workflow_result.json and leaderboard.csv for final analysis and architecture integration planning.
7. Safe resumable generations, checksums and completion manifests preserve old outputs. Rerun the notebook after interruption; do not remove checkpoints or change config mid-run. No Test, external unseen, database writes, deployment, other models or extra experiments.

All figures remain proxy-reference validation results; selection uses validation repeatedly and is optimistic. Component bootstrap intervals are conditional, not selection-adjusted. Historical internal Test was already inspected; external unseen remains untouched. Local preparation does not claim hosted fitting or model-selection completion. After these results, focus on integrating the chosen current approach into BrandBridge's existing service/adapter layers before considering new approaches.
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
        / "notebooks/model_experiments/BrandBridge_Output01_Current_Best_Selection.ipynb"
    )
    shutil.copyfile(out / "BrandBridge_Output01_Current_Best_Selection.ipynb", target)
    return {
        "release": str(out),
        "starter_zip": str(starter),
        "notebook": str(target),
        "version": version,
        "sha256": digest(starter),
        "training_executed": False,
        "test_accessed": False,
    }
