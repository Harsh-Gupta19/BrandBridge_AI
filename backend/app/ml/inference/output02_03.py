"""Optional lazy runtimes in explicitly pinned offline interpreters, without DB access."""

import json
import os
import select
import subprocess
import threading
from pathlib import Path

from app.ml.inference.output02_03_assets import ROOT, AuxiliaryInitializationError, verify, version
from app.schemas.output02_03 import CommercialPrediction, LanguagePrediction


class AuxiliaryRuntime:
    def __init__(self, output, bundle, python):
        if output not in ("02", "03"):
            raise ValueError("Unknown output")
        verify(output, bundle)
        if not Path(python).is_file():
            raise AuxiliaryInitializationError("Explicit pinned interpreter is missing")
        self.output = output
        self.version = version(output)
        self.bundle = Path(bundle).resolve()
        self.lock = threading.Lock()
        env = {
            "PATH": os.defpath,
            "PYTHONPATH": str(ROOT / "backend") + os.pathsep + str(ROOT),
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
        }
        self.process = subprocess.Popen(
            [
                str(python),
                str(Path(__file__).with_name("output02_03_worker.py")),
                output,
                str(self.bundle),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
            cwd=ROOT,
            env=env,
        )
        try:
            ready = self._read()
            if ready.get("model_version") != self.version or ready.get("ready") is not True:
                raise ValueError("worker identity mismatch")
        except Exception as exc:
            self.close()
            raise AuxiliaryInitializationError(
                "Pinned Output" + output + " worker could not initialize"
            ) from exc

    @classmethod
    def from_env(cls, output):
        bundle = os.environ.get("OUTPUT" + output + "_BUNDLE_DIR")
        python = os.environ.get("OUTPUT" + output + "_PYTHON")
        if not bundle or not python:
            raise AuxiliaryInitializationError(
                "Set explicit OUTPUT"
                + output
                + "_BUNDLE_DIR and OUTPUT"
                + output
                + "_PYTHON; no fallback"
            )
        return cls(output, bundle, python)

    def _read(self):
        if not select.select([self.process.stdout], [], [], 120)[0]:
            raise TimeoutError("Inference worker timed out")
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError("Inference worker exited")
        return json.loads(line)

    def predict_batch(self, records):
        with self.lock:
            self.process.stdin.write(json.dumps(records, ensure_ascii=False) + "\n")
            self.process.stdin.flush()
            rows = self._read()
        if len(rows) != len(records):
            raise ValueError("Runtime batch alignment mismatch")
        schema = CommercialPrediction if self.output == "02" else LanguagePrediction
        return [schema.model_validate(row) for row in rows]

    def close(self):
        if getattr(self, "process", None) is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
