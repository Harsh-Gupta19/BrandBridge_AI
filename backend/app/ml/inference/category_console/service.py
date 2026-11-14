"""Sequential subprocess lifecycle and exploratory session orchestration, no database."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from typing import Any

from app.ml.evaluation.category_frozen_comparison import scenario_ids
from app.ml.training.category_classification.config import REPO, file_hash

from .catalog import Catalog
from .storage import (
    MAX_CAPTION_LENGTH,
    MAX_FILE_BYTES,
    MAX_ROWS,
    Store,
    atomic_json,
    csv_text,
    parse_csv,
)


class ConsoleService:
    def __init__(self, store: Store, catalog: Catalog | None = None):
        self.store = store
        self.catalog = catalog or Catalog()
        self.lock = threading.Lock()
        self.active = None
        self.process = None
        self.verified: dict[str, dict[str, Any]] = {}
        readiness = store.root / "readiness.json"
        if readiness.is_file():
            record = json.loads(readiness.read_text())
            if record.get("registry_sha256") == file_hash(self.catalog.path):
                self.verified = record.get("candidates", {})

    def inventory(self) -> dict[str, Any]:
        candidates = []
        for key in self.catalog.candidates:
            item = self.catalog.availability(key)
            item.update(self.verified.get(key, {}))
            candidates.append(item)
        return {
            "candidates": candidates,
            "scenarios": self.catalog.scenarios,
            "active_scenarios": scenario_ids(active_only=True),
            "limits": {
                "rows": MAX_ROWS,
                "file_bytes": MAX_FILE_BYTES,
                "caption_characters": MAX_CAPTION_LENGTH,
            },
            "active_session": self.active,
            "device_default": "cpu",
        }

    def preview_csv(self, text: str, column: str, id_column: str | None) -> dict[str, Any]:
        rows = parse_csv(text, column, id_column)
        return {
            "rows": len(rows),
            "preview": rows[:5],
            "blank_rows": sum(not r["caption"].strip() for r in rows),
        }

    def submit(
        self,
        candidates: list[str],
        device: str,
        scenario: str,
        batch_size: int,
        caption: str | None = None,
        csv_data: str | None = None,
        caption_column: str | None = None,
        id_column: str | None = None,
    ) -> dict[str, str]:
        if len(candidates) != len(set(candidates)) or not candidates:
            raise ValueError("Select unique registered candidates")
        for key in candidates:
            self.catalog.candidate(key)
        if device not in {"auto", "cpu", "mps"} or not 1 <= batch_size <= 4:
            raise ValueError("Invalid device or batch size")
        if scenario not in self.catalog.scenarios:
            raise ValueError("Unknown scenario")
        if csv_data is not None:
            rows = parse_csv(csv_data, caption_column or "", id_column)
        else:
            if caption is None or not caption.strip():
                raise ValueError("Enter a nonblank caption")
            if len(caption) > MAX_CAPTION_LENGTH:
                raise ValueError("Caption exceeds 20,000 characters")
            rows = [{"position": 0, "user_id": None, "caption": caption}]
        with self.lock:
            if self.active:
                raise ValueError("A request is already active; wait or cancel it")
            key = self.store.create(
                rows,
                {
                    "candidates": candidates,
                    "requested_device": device,
                    "batch_size": batch_size,
                    "scenario": scenario,
                    "scenario_definition": self.catalog.scenarios[scenario],
                    "registry_sha256": file_hash(self.catalog.path),
                    "artifact_references": {
                        k: self.catalog.candidate(k).get("expected_artifact_sha256")
                        for k in candidates
                    },
                    "purpose": "exploratory inference only; no formal metrics or Test access",
                },
            )
            self.active = key
        threading.Thread(
            target=self._run, args=(key, candidates, device, batch_size), daemon=True
        ).start()
        return {"session_id": key}

    def _run(self, key: str, candidates: list[str], device: str, batch_size: int) -> None:
        started = time.perf_counter()
        directory = self.store.directory(key)
        try:
            self.store.update(key, status="running")
            for index, candidate in enumerate(candidates):
                if (directory / "cancel").exists():
                    break
                self.store.update(key, current_candidate=candidate, candidate_position=index)
                env = {
                    **os.environ,
                    "PYTHONPATH": str(REPO / "backend"),
                    "HF_HUB_OFFLINE": "1",
                    "TRANSFORMERS_OFFLINE": "1",
                    "HF_DATASETS_OFFLINE": "1",
                    "TOKENIZERS_PARALLELISM": "false",
                    "OMP_NUM_THREADS": "1",
                }
                command = [
                    sys.executable,
                    "-m",
                    "app.ml.inference.category_console.worker",
                    "--session",
                    str(directory),
                    "--candidate",
                    candidate,
                    "--position",
                    str(index),
                    "--device",
                    device,
                    "--batch-size",
                    str(batch_size),
                ]
                with (directory / f"worker_{index:02d}.log").open("w") as log:
                    self.process = subprocess.Popen(
                        command, env=env, cwd=REPO, stdout=log, stderr=log
                    )
                    self.process.wait()
                    exit_code = self.process.returncode
                    self.process = None
                state_path = directory / f"worker_{index:02d}.json"
                state = (
                    json.loads(state_path.read_text())
                    if state_path.is_file()
                    else {
                        "status": "error",
                        "error": f"Worker exited with code {exit_code} before a result; see private worker log",
                    }
                )
                if exit_code != 0:
                    state.update(
                        status="cancelled" if (directory / "cancel").exists() else "error",
                        error=state.get("error") or f"Worker exited with code {exit_code}",
                    )
                    atomic_json(state_path, state)
                self.verified[candidate] = {
                    k: state[k]
                    for k in [
                        "load_verified",
                        "real_inference_verified",
                        "actual_device",
                        "loading_seconds",
                        "error",
                    ]
                    if k in state
                }
                self.verified[candidate]["last_checked_utc"] = datetime.now(UTC).isoformat()
                self.verified[candidate]["runtime_readiness"] = (
                    "inference_verified"
                    if state.get("real_inference_verified")
                    else "load_verified"
                    if state.get("load_verified")
                    else "error"
                )
                atomic_json(
                    self.store.root / "readiness.json",
                    {
                        "registry_sha256": file_hash(self.catalog.path),
                        "candidates": self.verified,
                        "note": "Observed exploratory worker outcomes; memory/device availability may change. Not accuracy measurements.",
                    },
                )
            self.store.update(
                key,
                status="cancelled"
                if (directory / "cancel").exists()
                else "complete_with_errors"
                if any(row["status"] == "error" for row in self.store.predictions(key))
                else "complete",
                total_request_seconds=time.perf_counter() - started,
                current_candidate=None,
            )
        except Exception as error:
            self.store.update(
                key,
                status="error",
                error=str(error),
                total_request_seconds=time.perf_counter() - started,
            )
        finally:
            self.process = None
            with self.lock:
                self.active = None

    def cancel(self, key: str, immediate: bool = False) -> dict[str, str]:
        directory = self.store.directory(key)
        (directory / "cancel").touch()
        if (
            immediate
            and self.active == key
            and self.process is not None
            and self.process.poll() is None
        ):
            self.process.terminate()
        return {
            "status": "cancellation_requested",
            "scope": "current worker termination" if immediate else "between batches/candidates",
        }

    def restart_worker(self) -> dict[str, str]:
        if self.active:
            return self.cancel(self.active, immediate=True)
        return {
            "status": "idle",
            "scope": "workers exit after each candidate; no model remains loaded in server",
        }

    def results(self, key: str, scenario: str) -> dict[str, Any]:
        if scenario not in self.catalog.scenarios:
            raise ValueError("Unknown scenario")
        metadata = self.store.metadata(key)
        rows = self.store.predictions(key)
        tick = time.perf_counter()
        for row in rows:
            if row["status"] == "success":
                row.update(
                    self.catalog.map_prediction(row["original_predicted_category"], scenario)
                )
            else:
                row.update(
                    {
                        "scenario_id": scenario,
                        "mapping_status": "not_predicted",
                        "mapped_category": None,
                    }
                )
        states = []
        for p in sorted(self.store.directory(key).glob("worker_*.json")):
            try:
                states.append(json.loads(p.read_text()))
            except json.JSONDecodeError:
                continue
        return {
            "metadata": metadata,
            "results": rows,
            "workers": states,
            "scenario": scenario,
            "mapping_seconds": time.perf_counter() - tick,
            "reviews": self.store.reviews(key),
        }

    def export(self, key: str, scenario: str, kind: str) -> tuple[str, str]:
        data = self.results(key, scenario)
        if kind == "predictions.csv":
            return csv_text(data["results"]), "text/csv; charset=utf-8"
        if kind == "predictions.json":
            return json.dumps(data["results"], ensure_ascii=False, indent=2), "application/json"
        if kind == "session.json":
            return json.dumps(
                {
                    **data["metadata"],
                    "viewed_scenario": self.catalog.scenarios[scenario],
                    "worker_states": data["workers"],
                },
                ensure_ascii=False,
                indent=2,
            ), "application/json"
        if kind == "reviews.csv":
            return csv_text(data["reviews"]), "text/csv; charset=utf-8"
        if kind == "reviews.json":
            return json.dumps(data["reviews"], ensure_ascii=False, indent=2), "application/json"
        raise ValueError("Unknown export format")

    def review(self, key: str, values: dict[str, Any]) -> dict[str, Any]:
        scenario = self.catalog.scenarios.get(values["scenario_id"])
        if scenario is None:
            raise ValueError("Unknown review scenario")
        if (
            values.get("preferred_category")
            and values["preferred_category"] not in scenario["original_labels"]
        ):
            raise ValueError("Preferred label must be an original category")
        values.update(
            scenario_sha256=scenario["definition_sha256"],
            mapping_version=scenario["definition_version"],
        )
        return self.store.save_review(key, values)
