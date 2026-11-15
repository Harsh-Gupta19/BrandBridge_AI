"""Explicit new/resume runs and sequential workers with durable progress."""

from __future__ import annotations

import json
import os
import subprocess
import time
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from app.ml.inference.colab_readiness.runtime import check_resources, environment, worker_python
from app.ml.training.category_classification.config import digest

from .inputs import BatchConfig, input_view, load_input
from .persistence import chunks, commit_chunk, json_verified, publish, read_json
from .preflight import code_identity, inference_identity, references, scenarios, stage


def now():
    return datetime.now(UTC).isoformat()


class BatchSession:
    def __init__(self, config: BatchConfig, *, input_loader=load_input, execution_contract=None):
        self.config = config
        self.rows, self.input_manifest = input_loader(config)
        self.specs, self.readiness_refs = references(config)
        self.scenarios = scenarios(config)
        self.code = code_identity(config)
        contract = {
            "input_sha256": self.input_manifest["source_sha256"],
            "parsing": self.input_manifest["parsing"],
            "row_ids": self.input_manifest["row_ids"],
            "candidates": {key: inference_identity(spec) for key, spec in self.specs.items()},
            "code": self.code,
        }
        if execution_contract is not None:
            contract["protected_evaluation"] = execution_contract
        self.local = Path(config.staging_root) / ("batch_session_" + uuid.uuid4().hex)
        self.local.mkdir(parents=True, exist_ok=False)
        self.env = environment(self.local)
        if config.resume_run:
            self.drive = Path(config.resume_run).expanduser().resolve()
            if not self.drive.is_relative_to(Path(config.output_root).resolve()):
                raise ValueError("Resume directory must be under configured batch output root")
            manifest = read_json(self.drive / "session_manifest.json")
            if manifest["contract"] != contract:
                raise ValueError(
                    "Resume identity mismatch: input/parsing/selection/candidates/device/code differ; start a new run"
                )
            from app.ml.training.category_classification.config import file_hash

            if file_hash(self.drive / "input_snapshot.json") != manifest["input_snapshot_sha256"]:
                raise ValueError("Saved input snapshot hash differs")
            self.manifest = manifest
            self.status = read_json(self.drive / "status.json")
            # Validate every committed chunk before reusing any successful prediction.
            self.consolidate()
        else:
            key = datetime.now(UTC).strftime("%Y-%m-%d_%H%M%S") + "_batch_" + uuid.uuid4().hex[:8]
            self.drive = Path(config.output_root) / key
            self.drive.mkdir(parents=True, exist_ok=False)
            self.manifest = {
                "run_id": key,
                "started_utc": now(),
                "purpose": config.purpose,
                "contract": contract,
                "contract_sha256": digest(contract),
                "training": False,
                "tuning": False,
                "database_access": False,
                "test_access": False,
                "readiness_references": self.readiness_refs,
                "code": self.code,
                "candidate_runs": {k: s["candidate"]["run_id"] for k, s in self.specs.items()},
                "scenario_definitions": self.scenarios,
                "csv_safety": "Formula-like text prefixed with apostrophe; JSONL preserves exact text",
                "status": "planned",
                "attempts": [],
            }
            self.status = {"candidates": {k: {"state": "pending"} for k in config.candidate_ids}}
            publish(self.local, self.drive, "input_manifest.json", self.input_manifest)
            publish(self.local, self.drive, "input_snapshot.json", self.rows)
            from app.ml.training.category_classification.config import file_hash

            self.manifest["input_snapshot_sha256"] = file_hash(self.drive / "input_snapshot.json")
        self.manifest["attempts"].append(
            {
                "started_utc": now(),
                "settings": config.model_dump(),
                "environment": self.env,
                "local_recovery_path": str(self.local),
            }
        )
        publish(self.local, self.drive, "environment.json", self.env)
        self.save()

    def save(self):
        self.status["updated_utc"] = now()
        self.manifest["updated_utc"] = now()
        try:
            publish(self.local, self.drive, "status.json", self.status)
            publish(self.local, self.drive, "session_manifest.json", self.manifest)
        except OSError as error:
            self.manifest.update(status="persistence_failed", local_recovery_path=str(self.local))
            json_verified(self.local / "session_manifest.json", self.manifest)
            print(
                f"Drive save failed; stop inference. Recover local files from {self.local}",
                flush=True,
            )
            raise OSError("Persistent output unavailable; recovery: " + str(self.local)) from error

    def consolidate(self) -> list[dict]:
        result = []
        ids = {r["row_id"]: r for r in self.rows}
        for key in self.config.candidate_ids:
            successes = chunks(self.drive, key)
            if len(successes) < self.status["candidates"][key].get("completed_rows", 0):
                raise ValueError(
                    "Previously durable predictions are missing; refuse incomplete resume"
                )
            by_id = {r["row_id"]: r for r in successes}
            if not set(by_id) <= set(ids):
                raise ValueError("Committed chunk contains unselected input row")
            for row in self.rows:
                prediction = by_id.get(row["row_id"])
                if prediction:
                    if any(
                        prediction.get(k) != row[k]
                        for k in [
                            "caption",
                            "caption_sha256",
                            "row_position",
                            "supplied_id",
                            "metadata",
                        ]
                    ):
                        raise ValueError("Committed prediction input identity differs")
                    if prediction["candidate_run_id"] != self.specs[key]["candidate"]["run_id"]:
                        raise ValueError("Committed prediction candidate identity differs")
                    if (
                        prediction["original_predicted_category"]
                        not in self.specs[key]["candidate"]["trained_class_order"]
                    ):
                        raise ValueError("Invalid committed original prediction")
                    result.append(prediction)
                    continue
                state = self.status["candidates"][key]
                status = row["input_status"]
                if status != "skipped_blank":
                    status = {"failed": "failed", "interrupted": "cancelled/unprocessed"}.get(
                        state["state"], "pending"
                    )
                result.append(
                    {
                        **row,
                        "candidate_id": key,
                        "candidate_run_id": self.specs[key]["candidate"]["run_id"],
                        "execution_status": status,
                        "original_predicted_category": None,
                        "native_score": None,
                        "score_type": None,
                        "token_count": None,
                        "truncated": None,
                        "device": self.specs[key]["device"],
                        "dtype": "float32",
                        "error_reference": state.get("error")
                        if status != "skipped_blank"
                        else None,
                    }
                )
        return [input_view(row) for row in result]

    def plan(self) -> dict:
        return {
            "source": {k: v for k, v in self.input_manifest.items() if k != "row_ids"},
            "selected_row_ids_sha256": digest(self.input_manifest["row_ids"]),
            "row_id_preview": self.input_manifest["row_ids"][:3],
            "candidates": [
                {
                    "candidate_id": k,
                    "run_id": s["candidate"]["run_id"],
                    "device": s["device"],
                    "dtype": s["dtype"],
                    "source_presence_warnings": s.get("source_presence_warnings", []),
                }
                for k, s in self.specs.items()
            ],
            "batch_size": self.config.batch_size,
            "persistence_chunk_size": self.config.persistence_chunk_size,
            "scenario_ids": list(self.scenarios),
            "resume": bool(self.config.resume_run),
            "retry_failed": self.config.retry_failed,
            "output": str(self.drive),
            "local_recovery_path": str(self.local),
            "existing_status_counts": dict(
                Counter(r["execution_status"] for r in self.consolidate())
            ),
        }

    def run(self, *, executor=None):
        self.manifest["status"] = "running"
        self.save()
        started = time.perf_counter()
        try:
            for key, spec in self.specs.items():
                state = self.status["candidates"][key]
                if state["state"] == "failed" and not self.config.retry_failed:
                    print(
                        key,
                        "failed previously; set retry_failed=True explicitly to retry",
                        flush=True,
                    )
                    continue
                done = {r["row_id"] for r in chunks(self.drive, key)}
                pending = [
                    r
                    for r in self.rows
                    if r["row_id"] not in done and r["input_status"] != "skipped_blank"
                ]
                if not pending:
                    state.update(state="complete")
                    self.save()
                    continue
                state.update(
                    state="running",
                    error=None,
                    settings={
                        "batch_size": self.config.batch_size,
                        "chunk_size": self.config.persistence_chunk_size,
                    },
                )
                self.save()
                print(
                    f"{key}: {len(done)}/{len(self.rows)} saved; {len(pending)} nonblank rows remaining",
                    flush=True,
                )
                try:

                    def persist(rows, *, key=key, pending=pending, done=done, state=state):
                        expected = {r["row_id"] for r in pending}
                        if (
                            not rows
                            or len({r["row_id"] for r in rows}) != len(rows)
                            or not {r["row_id"] for r in rows} <= expected
                            or {r["row_id"] for r in rows} & done
                        ):
                            raise ValueError("Worker chunk contains duplicate/unexpected rows")
                        if any(
                            r["candidate_id"] != key or r["execution_status"] != "success"
                            for r in rows
                        ):
                            raise ValueError("Invalid worker chunk candidate/status")
                        duration = commit_chunk(self.local, self.drive, key, rows)
                        done.update(r["row_id"] for r in rows)
                        state["persistence_seconds"] = (
                            state.get("persistence_seconds", 0) + duration
                        )
                        state["completed_rows"] = len(chunks(self.drive, key))
                        print(
                            f"{key}: {state['completed_rows']} rows durably saved; elapsed {time.perf_counter() - started:.1f}s",
                            flush=True,
                        )
                        self.save()
                        return duration

                    if executor:
                        outcome = executor(
                            spec,
                            pending,
                            self.config.batch_size,
                            self.config.persistence_chunk_size,
                            persist,
                        )
                    else:
                        staged = stage(spec, self.config, self.local)
                        check_resources(staged, environment(self.local), copying=False)
                        executable = worker_python(staged, self.config)
                        outcome = self._worker(staged, pending, executable, persist)
                    state.update(
                        state=outcome["status"],
                        operational_observations=outcome,
                        error=outcome.get("error"),
                    )
                    if outcome["status"] == "interrupted":
                        raise KeyboardInterrupt
                except Exception as error:
                    detail = getattr(error, "stderr", None) or getattr(error, "stdout", None) or ""
                    state.update(state="failed", error=f"{type(error).__name__}: {error}\n{detail}")
                    print(key, state["error"], flush=True)
                self.save()
        except KeyboardInterrupt:
            self.manifest["status"] = "interrupted"
            self.manifest["attempts"][-1].update(
                ended_utc=now(), status="interrupted", elapsed_seconds=time.perf_counter() - started
            )
            for state in self.status["candidates"].values():
                if state["state"] in {"running", "pending"}:
                    state.update(state="interrupted")
            self.save()
            print(
                "Interrupted. Completed durable chunks retained. Explicit resume directory:",
                self.drive,
                flush=True,
            )
            return
        self.manifest["attempts"][-1].update(
            ended_utc=now(), status="checks_finished", elapsed_seconds=time.perf_counter() - started
        )
        self.manifest.update(
            status="checks_finished",
            ended_utc=now(),
            overall_elapsed_seconds=time.perf_counter() - started,
        )
        self.save()
        return self.consolidate()

    def _worker(self, spec, rows, executable, persist):
        work = self.local / "workers" / (spec["candidate_id"] + "_" + uuid.uuid4().hex[:8])
        work.mkdir(parents=True, exist_ok=False)
        job = work / "job.json"
        json_verified(
            job,
            {
                "spec": spec,
                "rows": rows,
                "batch_size": self.config.batch_size,
                "chunk_size": self.config.persistence_chunk_size,
            },
        )
        env = {
            **os.environ,
            "PYTHONPATH": str(Path(__file__).parents[4]),
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "HF_DATASETS_OFFLINE": "1",
            "TOKENIZERS_PARALLELISM": "false",
            "CUBLAS_WORKSPACE_CONFIG": ":4096:8",
            "PYTHONUNBUFFERED": "1",
        }
        log = self.local / "logs" / (work.name + ".log")
        log.parent.mkdir(exist_ok=True)
        process = subprocess.Popen(
            [executable, "-u", "-m", "app.ml.inference.colab_batch.worker", "--job", str(job)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
        )
        try:
            with log.open("w") as stream:
                for line in process.stdout:
                    stream.write(line)
                    stream.flush()
                    if line.startswith("BB_CHUNK "):
                        message = json.loads(line.removeprefix("BB_CHUNK "))
                        path = Path(message["path"]).resolve()
                        if path.parent != work.resolve():
                            raise ValueError("Worker recovery file escapes its job directory")
                        persist(read_json(path))
                        process.stdin.write("SAVED\n")
                        process.stdin.flush()
            process.wait()
            result_path = work / "worker_result.json"
            if process.returncode or not result_path.is_file():
                raise RuntimeError(f"Worker exited {process.returncode}; see {log}")
            result = read_json(result_path)
            result["log_reference"] = str(Path("logs") / log.name)
            return result
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
            for pipe in [process.stdin, process.stdout]:
                if pipe:
                    pipe.close()
            try:
                from .persistence import write_verified

                write_verified(self.drive / "logs" / log.name, log.read_bytes())
            except OSError:
                print("Worker log retained locally:", log, flush=True)
