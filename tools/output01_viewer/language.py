"""Optional CPU Output03 bridge in its pinned Python environment; no DB access."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class LanguageAdapter:
    def __init__(self, python, bundle):
        self.python = str(Path(python).resolve())
        self.bundle = str(Path(bundle).resolve())
        if (
            not Path(self.python).is_file()
            or not (Path(self.bundle) / "manifest.json").is_file()
        ):
            raise ValueError("Output03 interpreter or bundle is missing")
        self.version = (
            json.loads((Path(self.bundle) / "manifest.json").read_text())
            .get("metadata", {})
            .get("model_version", "Output03")
        )

    @classmethod
    def from_env(cls):
        bundle = os.environ.get("OUTPUT03_BUNDLE_DIR")
        python = os.environ.get("OUTPUT03_PYTHON")
        if not bundle and not python:
            return None
        if not bundle or not python:
            raise ValueError("Set both OUTPUT03_BUNDLE_DIR and OUTPUT03_PYTHON")
        return cls(python, bundle)

    def predict_batch(self, records):
        # Separate interpreter avoids replacing the frozen A+C sklearn/numpy pins.
        process = subprocess.run(
            [self.python, str(Path(__file__).resolve()), "--worker", self.bundle],
            input=json.dumps(records, ensure_ascii=False),
            text=True,
            capture_output=True,
            check=False,
            timeout=120,
            cwd=ROOT,
            env={
                "PATH": os.defpath,
                "PYTHONPATH": str(ROOT),
                "OMP_NUM_THREADS": "1",
                "MKL_NUM_THREADS": "1",
            },
        )
        if process.returncode:
            raise RuntimeError(
                "Output03 unavailable; verify its bundle and Python environment"
            )
        result = json.loads(process.stdout)
        if len(result) != len(records):
            raise ValueError("Output03 row alignment mismatch")
        return result


def worker(bundle, records):
    from experiments.output_03.brandbridge_output03.inference import load_bundle

    model = load_bundle(bundle)
    result = []
    for row in records:
        try:
            prediction = model.predict_batch([row])[0]
            result.append(dict(prediction, status="completed"))
        except (ValueError, TypeError):
            result.append({"status": "failed", "error_code": "invalid_language_input"})
    return result


if __name__ == "__main__":
    try:
        print(
            json.dumps(
                worker(sys.argv[2], json.load(sys.stdin)),
                ensure_ascii=False,
                allow_nan=False,
            )
        )
    except Exception:  # noqa: BLE001 -- private worker boundary must not expose caption text.
        # No input text, credentials or model internals on the subprocess boundary.
        raise SystemExit(1) from None
