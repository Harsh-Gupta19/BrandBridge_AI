"""Run folders: config, environment, input hashes, metrics, timings, status, and an index row.

Each run writes `<root>/<kind>_<UTC stamp>_<config hash[:8]>/`. A run that raises is kept and
marked failed (error type only; messages can carry data, so they are not stored).
"""

from __future__ import annotations

import hashlib
import json
import platform
import subprocess
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

from app.ml.training.matching_experiment.config import config_hash, to_dict
from app.ml.training.matching_experiment.timing import StageTiming

INDEX_FILE = "index.jsonl"
PACKAGES = ("numpy", "pandas", "pyarrow", "pyyaml", "sqlalchemy", "torch", "transformers",
            "tokenizers", "safetensors", "scikit-learn", "scipy", "xgboost")
REPO_ROOT = Path(__file__).resolve().parents[5]


def sha256_file(path: Path) -> str:
    """SHA-256 of a file, read in 1 MiB chunks."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_hashes(paths: Iterable[Path]) -> dict[str, dict[str, Any]]:
    """{file name: {sha256, bytes}} for each input file (names only, no directories)."""
    return {Path(p).name: {"sha256": sha256_file(p), "bytes": Path(p).stat().st_size}
            for p in sorted(paths, key=lambda p: Path(p).name)}


def git_state(repo: Path = REPO_ROOT) -> dict[str, Any]:
    """Commit and dirty flag from git, or from the `.commit` marker of an unpacked archive (Colab)."""
    try:
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True,
                             text=True, check=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True,
                                    text=True, check=True).stdout.strip())
        return {"git_sha": sha, "git_dirty": dirty, "source": "git"}
    except (OSError, subprocess.CalledProcessError):
        marker = repo / ".commit"
        sha = marker.read_text().strip() if marker.exists() else None
        return {"git_sha": sha, "git_dirty": None, "source": "archive" if sha else "unknown"}


def package_versions(names: Iterable[str] = PACKAGES) -> dict[str, str | None]:
    """Installed version of each package, None when absent."""
    versions: dict[str, str | None] = {}
    for name in names:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return versions


def environment() -> dict[str, Any]:
    """Python, platform, package versions and git state of this process."""
    return {"python": platform.python_version(), "platform": platform.platform(),
            "machine": platform.machine(), "packages": package_versions(), **git_state()}


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _write_json(path: Path, doc: Any) -> None:
    path.write_text(json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


@dataclass
class Run:
    """An open run folder; set `metrics` and append to `timings` while it runs."""

    folder: Path
    kind: str
    config_sha256: str
    started_at: str
    metrics: dict[str, Any] = field(default_factory=dict)
    timings: list[StageTiming] = field(default_factory=list)
    outputs: list[Path] = field(default_factory=list)


def _finish(run: Run, root: Path, status: str, error: str | None, now: Callable[[], datetime]) -> None:
    finished = now().isoformat()
    _write_json(run.folder / "metrics.json", run.metrics)
    _write_json(run.folder / "timings.json", [t.as_dict() for t in run.timings])
    outputs = file_hashes(p for p in run.outputs if Path(p).exists())
    _write_json(run.folder / "outputs.json", outputs)
    _write_json(run.folder / "status.json", {"status": status, "error_type": error,
                                             "started_at": run.started_at, "finished_at": finished})
    row = {"run": run.folder.name, "kind": run.kind, "status": status, "config_sha256": run.config_sha256,
           "started_at": run.started_at, "finished_at": finished, "error_type": error}
    with (root / INDEX_FILE).open("a", encoding="utf-8") as index:
        index.write(json.dumps(row, sort_keys=True) + "\n")


def _new_folder(root: Path, name: str) -> Path:
    """Create `root/name`, or `root/name_2`, `_3`, ... when a run started in the same second."""
    folder, n = root / name, 1
    while folder.exists():
        n += 1
        folder = root / f"{name}_{n}"
    folder.mkdir()
    return folder


@contextmanager
def start_run(root: Path, kind: str, config: Any, inputs: Iterable[Path] = (),
              now: Callable[[], datetime] = _utc_now,
              env: Callable[[], dict[str, Any]] = environment) -> Iterator[Run]:
    """Open a run folder (config, environment, input hashes written first); close it as completed or failed."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    started = now()
    digest = config_hash(config)
    folder = _new_folder(root, f"{kind}_{started.strftime('%Y%m%dT%H%M%SZ')}_{digest[:8]}")
    _write_json(folder / "config.json", {"sha256": digest, "config": to_dict(config)})
    _write_json(folder / "environment.json", env())
    _write_json(folder / "inputs.json", file_hashes(inputs))
    run = Run(folder=folder, kind=kind, config_sha256=digest, started_at=started.isoformat())
    try:
        yield run
    except BaseException as exc:
        _finish(run, root, "failed", type(exc).__name__, now)
        raise
    _finish(run, root, "completed", None, now)
