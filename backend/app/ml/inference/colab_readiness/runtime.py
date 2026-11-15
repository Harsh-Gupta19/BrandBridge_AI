"""Resource-aware staging, isolated inference environments and durable run reports."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
import uuid
import venv
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.ml.inference.category_console.storage import csv_text
from app.ml.training.category_classification.category_classification_method_02_FROZEN_EMBEDDINGS.cache import (
    atomic_json,
)
from app.ml.training.category_classification.config import digest, file_hash

from .artifacts import Source, copy_verified
from .audit import audit_all
from .config import ReadinessConfig


def package_versions() -> dict[str, str | None]:
    result = {}
    for name in [
        "numpy",
        "pandas",
        "torch",
        "transformers",
        "sentence-transformers",
        "tokenizers",
        "safetensors",
        "scikit-learn",
        "joblib",
        "psutil",
    ]:
        try:
            result[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            result[name] = None
    return result


def environment(path: Path) -> dict[str, Any]:
    import psutil
    import torch

    path.mkdir(parents=True, exist_ok=True)
    gpu = None
    if torch.cuda.is_available():
        free, total = torch.cuda.mem_get_info()
        gpu = {"name": torch.cuda.get_device_name(), "free_bytes": free, "total_bytes": total}
    return {
        "python": sys.version,
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "available_ram_bytes": psutil.virtual_memory().available,
        "cuda_available": torch.cuda.is_available(),
        "gpu": gpu,
        "free_local_disk_bytes": shutil.disk_usage(path).free,
        "packages": package_versions(),
    }


def check_resources(audit: dict[str, Any], env: dict[str, Any], *, copying: bool) -> None:
    size = sum(r["bytes"] for r in audit["sources"].values())
    if copying and env["free_local_disk_bytes"] < size * 1.15 + 128 * 1024**2:
        raise ValueError("Insufficient staging disk for verified source files plus safety margin")
    weights = audit["weight_bytes"]
    # Estimates use this candidate's actual size and runtime observations, not the Mac threshold.
    ram_required = (weights * 1.3 + 768 * 1024**2) if weights else 384 * 1024**2
    if env["available_ram_bytes"] < ram_required:
        raise ValueError(
            "Insufficient available system RAM for candidate-size-based inference estimate"
        )
    if audit["device"] == "cuda":
        if not env["cuda_available"]:
            raise ValueError("CUDA requested but unavailable; explicitly configure CPU to use it")
        if env["gpu"]["free_bytes"] < weights * 1.5 + 512 * 1024**2:
            raise ValueError("Insufficient free GPU memory for weights and inference safety margin")


def stage_candidate(audit: dict[str, Any], directory: Path) -> dict[str, Any]:
    """Only inference/identity files; derived runtime bundle never edits a source manifest."""
    directory.mkdir(parents=True, exist_ok=False)
    method = audit["candidate"]["method_id"]
    mapped = {}
    copied = {}
    for role, record in audit["sources"].items():
        source = Source(Path(record["path"]), record["member"])
        name = Path(source.name).name
        if role.startswith("snapshot/"):
            destination = directory / "encoder" / role.removeprefix("snapshot/")
        elif role.startswith("adapted/"):
            destination = directory / "encoder" / role.removeprefix("adapted/")
        elif role.startswith("checkpoint/"):
            destination = directory / "model" / role.removeprefix("checkpoint/")
        elif role in {"encoder_weights", "tokenizer"} and "_02_" in method:
            destination = directory / "encoder" / name
        elif role in {"model", "model_config", "tokenizer"} and "_03_" in method:
            destination = directory / "model" / name
        elif role in {"model", "label_map"}:
            destination = directory / name
        else:
            destination = directory / "source_metadata" / (role + "_" + name)
        if destination in copied:
            if copied[destination] != record["sha256"]:
                raise ValueError("Conflicting files share staging destination")
        else:
            copy_verified(source, destination, record["sha256"])
            copied[destination] = record["sha256"]
        mapped[role] = str(destination)
    derivation = None
    if "bundle" in mapped:
        original = json.loads(Path(mapped["bundle"]).read_text())
        runtime = json.loads(json.dumps(original))
        if "_03_" in method:
            runtime["checkpoint"] = "model"
        elif "_04_" in method:
            runtime["encoder_path"] = str(directory / "encoder")
        path = directory / "runtime_bundle.json"
        atomic_json(path, runtime)
        derivation = {
            "source_bundle_sha256": file_hash(Path(mapped["bundle"])),
            "runtime_bundle_sha256": file_hash(path),
            "rule": "Path relocation only in new staging file; source manifest unchanged",
        }
        mapped["bundle"] = str(path)
    if "_02_" in method:
        mapped["encoder_snapshot"] = str(directory / "encoder")
    model_record = {
        **audit,
        "paths": mapped,
        "staging_verified": True,
        "staged_hashes": {str(p): h for p, h in copied.items()},
        "runtime_bundle_derivation": derivation,
    }
    atomic_json(directory / "staging_manifest.json", model_record)
    (directory / "STAGING_COMPLETE").write_text("verified\n")
    return model_record


def worker_python(audit: dict[str, Any], config: ReadinessConfig) -> str:
    """Separate sklearn/joblib cohorts retain Colab's installed CUDA Torch."""
    if audit.get("expected_sklearn") is None:
        if "_03_" not in audit["candidate"]["method_id"]:
            raise ValueError(
                "Original sklearn version is missing; refuse unsafe classifier loading"
            )
        return sys.executable
    sklearn = audit["expected_sklearn"]
    joblib = audit.get("expected_joblib")
    if not joblib:
        raise ValueError("Original joblib version missing")
    current = importlib.metadata.version("scikit-learn")
    current_joblib = importlib.metadata.version("joblib")
    if (current, current_joblib) == (sklearn, joblib):
        return sys.executable
    if not config.install_worker_dependencies:
        raise ValueError(
            f"Classifier needs sklearn={sklearn}, joblib={joblib}; environment installation is disabled"
        )
    parent = Path(config.staging_root) / "environments" / digest([sklearn, joblib])[:16]
    executable = parent / "bin/python"
    if not executable.exists():
        # Colab may lack ensurepip. Bootstrap via the host pip targeting this venv.
        venv.EnvBuilder(with_pip=False, system_site_packages=True).create(parent)
    check = subprocess.run(
        [
            str(executable),
            "-c",
            'import sklearn,joblib; print(sklearn.__version__+" "+joblib.__version__)',
        ],
        capture_output=True,
        text=True,
    )
    if check.returncode or check.stdout.strip() != f"{sklearn} {joblib}":
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "--python",
                str(executable),
                "install",
                "--no-deps",
                f"scikit-learn=={sklearn}",
                f"joblib=={joblib}",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    verify = subprocess.run(
        [
            str(executable),
            "-c",
            'import sklearn,joblib; print(sklearn.__version__+" "+joblib.__version__)',
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    if verify.stdout.strip() != f"{sklearn} {joblib}":
        raise ValueError("Installed classifier dependencies do not match preservation records")
    return str(executable)


class ReadinessRun:
    def __init__(self, config: ReadinessConfig):
        self.config = config
        key = (
            datetime.now(UTC).strftime("%Y-%m-%d_%H%M%S")
            + "_artifact_readiness_"
            + uuid.uuid4().hex[:8]
        )
        self.local = Path(config.staging_root) / key
        self.local.mkdir(parents=True, mode=0o700)
        self.destination = Path(config.output_root) / key
        if self.destination.exists():
            raise ValueError(
                "Readiness output collision; historical output will not be overwritten"
            )
        self._destination_created = False
        self.rows = []
        self.predictions = []
        self.context = {}
        self.persistence_error = None
        self.env = environment(self.local)
        atomic_json(self.local / "config.json", config.model_dump())
        atomic_json(self.local / "environment.json", self.env)
        self.manifest = {
            "run_id": key,
            "status": "created",
            "created_utc": datetime.now(UTC).isoformat(),
            "code_bundle": config.code_bundle,
            "code_bundle_sha256": file_hash(Path(config.code_bundle))
            if config.code_bundle
            else None,
            "code_delivery_manifest": json.loads(
                (Path(__file__).parents[5] / "transfer_manifest.json").read_text()
            )
            if (Path(__file__).parents[5] / "transfer_manifest.json").is_file()
            else None,
            "training": False,
            "tuning": False,
            "database_access": False,
            "test_access": False,
            "inference_scope": "exactly two supplied ad hoc captions per selected candidate; not accuracy or throughput benchmarking",
        }
        self.save()

    def save(self) -> bool:
        for row in self.rows:
            row["saved_output_location"] = str(self.destination)
            row["local_recovery_path"] = str(self.local)
        atomic_json(self.local / "artifact_inventory.json", self.rows)
        atomic_json(
            self.local / "artifact_validation.json",
            {
                "candidates": [
                    {k: v for k, v in r.items() if k not in {"sources", "candidate", "weight_keys"}}
                    for r in self.rows
                ]
            },
        )
        atomic_json(self.local / "smoke_predictions.json", self.predictions)
        (self.local / "smoke_predictions.csv").write_text(
            csv_text(self.predictions), encoding="utf-8"
        )
        columns = [
            "candidate_id",
            "registered",
            "artifacts_resolved",
            "artifact_identity_verified",
            "required_files_complete",
            "staging_verified",
            "load_verified",
            "english_inference_completed",
            "hindi_inference_completed",
            "device",
            "dtype",
            "status",
            "failure_reason",
            "saved_output_location",
            "local_recovery_path",
        ]
        (self.local / "readiness_summary.csv").write_text(
            csv_text([{k: r.get(k) for k in columns} for r in self.rows]), encoding="utf-8"
        )
        self.manifest.update(
            context=self.context,
            drive_output_path=str(self.destination),
            local_recovery_path=str(self.local),
            drive_save_verified=False,
            persistence_error=None,
        )
        atomic_json(self.local / "session_manifest.json", self.manifest)
        try:
            if not self._destination_created:
                self.destination.mkdir(parents=True, exist_ok=False)
                self._destination_created = True
            # No staged models or venvs go back to Drive, only small run reports/logs.
            for source in self.local.iterdir():
                if source.is_file() and source.name != "COMPLETE":
                    destination = self.destination / source.name
                    pending = destination.with_name(destination.name + ".pending")
                    shutil.copyfile(source, pending)
                    if file_hash(source) != file_hash(pending):
                        raise ValueError("Drive report copy hash mismatch")
                    os.replace(pending, destination)
            self.manifest["drive_save_verified"] = True
            atomic_json(self.local / "session_manifest.json", self.manifest)
            atomic_json(self.destination / "session_manifest.json", self.manifest)
            if file_hash(self.local / "session_manifest.json") != file_hash(
                self.destination / "session_manifest.json"
            ):
                raise ValueError("Drive manifest readback differs")
            self.persistence_error = None
            return True
        except Exception as error:
            self.persistence_error = f"{type(error).__name__}: {error}"
            self.manifest.update(
                drive_save_verified=False, persistence_error=self.persistence_error
            )
            atomic_json(self.local / "session_manifest.json", self.manifest)
            print(
                "Drive save failed; recover local reports from",
                self.local,
                self.persistence_error,
                flush=True,
            )
            return False

    def audit(self) -> list[dict[str, Any]]:
        self.rows, self.context = audit_all(self.config)
        self.manifest["status"] = "audited"
        self.save()
        return self.rows

    def stage(self) -> list[dict[str, Any]]:
        for row in self.rows:
            if row["status"] != "audited":
                continue
            try:
                check_resources(row, environment(self.local), copying=True)
                staged = stage_candidate(row, self.local / "staged" / row["candidate_id"])
                row.update(staged)
                row["status"] = "staged"
            except Exception as error:
                row.update(
                    status="staging_failed",
                    failure_reason=f"{type(error).__name__}: {error}",
                    staging_verified=False,
                )
            self.save()
        return self.rows

    def run(self, *, execute=None) -> list[dict[str, Any]]:
        runner = execute or self._execute
        for row in self.rows:
            if row["status"] != "staged":
                continue
            try:
                result = runner(row)
                row.update(result)
                self.predictions += row.pop("predictions", [])
            except Exception as error:
                row.update(
                    status="execution_failed", failure_reason=f"{type(error).__name__}: {error}"
                )
            self.save()
        self.manifest["status"] = "checks_finished"
        if self.save():
            (self.destination / "COMPLETE").write_text(
                "reports saved; inspect per-candidate outcomes\n"
            )
        (self.local / "COMPLETE").write_text("local reports complete\n")
        return self.rows

    def _execute(self, row: dict[str, Any]) -> dict[str, Any]:
        check_resources(row, environment(self.local), copying=False)
        executable = worker_python(row, self.config)
        spec = self.local / "staged" / row["candidate_id"] / "staging_manifest.json"
        output = self.local / (row["candidate_id"] + "_result.json")
        log = self.local / (row["candidate_id"] + "_worker.log")
        env = {
            **os.environ,
            "PYTHONPATH": str(Path(__file__).parents[5] / "backend"),
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "HF_DATASETS_OFFLINE": "1",
            "TOKENIZERS_PARALLELISM": "false",
            "CUBLAS_WORKSPACE_CONFIG": ":4096:8",
        }
        # Resolve backend from known module location (works with a copied code bundle).
        env["PYTHONPATH"] = str(Path(__file__).parents[4])
        with log.open("w") as stream:
            process = subprocess.run(
                [
                    executable,
                    "-m",
                    "app.ml.inference.colab_readiness.worker",
                    "--spec",
                    str(spec),
                    "--output",
                    str(output),
                    "--batch-size",
                    str(self.config.batch_size),
                ],
                env=env,
                stdout=stream,
                stderr=stream,
                timeout=self.config.worker_timeout_seconds,
            )
        if not output.is_file():
            raise ValueError(f"Worker exited {process.returncode} without result; see {log.name}")
        result = json.loads(output.read_text())
        result["log_location"] = str(self.destination / log.name)
        return result
