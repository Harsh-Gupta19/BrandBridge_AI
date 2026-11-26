"""Colab helpers for the thin notebooks: stage inputs from Drive, verify hashes, environment, seeds.

Only train + validation are staged: the dataset's sealed test file is never copied (refused by
name). Every staged file is checked against the SHA256SUMS it came with.
"""

import hashlib
import json
import platform
import random
import shutil
from pathlib import Path
from typing import Any

DATASET_FOLDER = "dataset_v1_2026-11-26"
FEATURES_FOLDER = "preprocess_v2_2026-11-26"
ENCODER_FOLDER = "encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98"
DATASET_FILES = (
    "dataset_v1/dataset_v1_trainval.parquet",
    "dataset_v1/manifest.json",
    "dataset_v1/brandbridge_taxonomy_v1_1_draft_defs_d1.json",
)
TEST_FILE = "dataset_v1_test.parquet"


class StagingError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_sums(path: Path) -> dict[str, str]:
    sums = {}
    for line in path.read_text().splitlines():
        if line.strip():
            digest, name = line.split(None, 1)
            sums[name.strip().removeprefix("./")] = digest
    return sums


def verify(folder: Path, sums: dict[str, str], only: list[str] | None = None) -> dict[str, str]:
    """Check files of `folder` against `sums` (all, or only the names given)."""
    names = only if only is not None else sorted(sums)
    bad = {n: "missing" for n in names if not (folder / n).is_file()}
    bad |= {n: "mismatch" for n in names if n not in bad and sha256(folder / n) != sums[n]}
    if bad:
        raise StagingError(f"hash check failed: {bad}")
    return {n: "OK" for n in names}


def _copy(src: Path, dst: Path) -> None:
    if TEST_FILE in src.name:
        raise StagingError("the sealed test file is never staged")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.exists() or dst.stat().st_size != src.stat().st_size:
        shutil.copy2(src, dst)


def stage_inputs(drive_root: Path, work: Path, *, encoder: bool = True) -> dict[str, Any]:
    """Copy dataset (train+validation), preprocess_v2 features and the pinned encoder to `work`."""
    drive_root, work = Path(drive_root), Path(work)
    ds_src = drive_root / DATASET_FOLDER
    ds_sums = read_sums(ds_src / "SHA256SUMS")
    for name in DATASET_FILES:
        _copy(ds_src / name, work / "dataset_v1" / Path(name).name)
    verify(work / "dataset_v1", {Path(n).name: ds_sums[n] for n in DATASET_FILES})

    ft_src = drive_root / FEATURES_FOLDER
    ft_sums = read_sums(ft_src / "SHA256SUMS")
    for name in ft_sums:
        _copy(ft_src / name, work / "preprocess_v2" / name)
    shutil.copy2(ft_src / "SHA256SUMS", work / "preprocess_v2" / "SHA256SUMS")
    verify(work / "preprocess_v2", ft_sums)

    if not encoder:  # e.g. approach A (CPU, TF-IDF) needs no encoder
        return {
            "dataset_v1": work / "dataset_v1",
            "preprocess_v2": work / "preprocess_v2",
            "checked": {"dataset": len(DATASET_FILES), "features": len(ft_sums)},
        }
    enc_src = drive_root / "encoder" / ENCODER_FOLDER
    ref = json.loads((enc_src / "encoder_reference.json").read_text())
    enc_sums = {n: f["sha256"] for n, f in ref["files"].items()}
    for name in [*enc_sums, "encoder_reference.json"]:
        _copy(enc_src / name, work / ENCODER_FOLDER / name)
    verify(work / ENCODER_FOLDER, enc_sums)
    if any(TEST_FILE in p.name for p in work.rglob("*")):
        raise StagingError("a test file is present in the work folder")
    return {
        "dataset_v1": work / "dataset_v1",
        "preprocess_v2": work / "preprocess_v2",
        "encoder": work / ENCODER_FOLDER,
        "checked": {
            "dataset": len(DATASET_FILES),
            "features": len(ft_sums),
            "encoder": len(enc_sums),
        },
    }


def environment() -> dict[str, Any]:
    info: dict[str, Any] = {"python": platform.python_version(), "platform": platform.platform()}
    try:
        import torch

        info["torch"] = torch.__version__
        info["cuda"] = torch.cuda.is_available()
        if info["cuda"]:
            info["gpu"] = torch.cuda.get_device_name(0)
            info["gpu_memory_gb"] = round(torch.cuda.get_device_properties(0).total_memory / 1e9, 1)
    except ImportError:
        info["torch"] = None
    for pkg in ("transformers", "sentence_transformers", "sklearn", "pandas", "numpy"):
        try:
            info[pkg] = __import__(pkg).__version__
        except Exception as exc:  # e.g. a torchvision built for another torch breaks imports
            info[pkg] = f"import failed: {type(exc).__name__}: {str(exc)[:120]}"
    return info


def set_seeds(seed: int) -> None:
    random.seed(seed)
    try:
        import numpy as np

        np.random.seed(seed)
    except ImportError:
        pass
    try:
        import torch

        torch.manual_seed(seed)
        torch.cuda.manual_seed_all(seed)
    except ImportError:
        pass


def publish(local: Path, drive_target: Path) -> dict[str, str]:
    """Copy a finished output folder (with its SHA256SUMS) to Drive and verify it there."""
    local, drive_target = Path(local), Path(drive_target)
    sums = read_sums(local / "SHA256SUMS")
    for name in [*sums, "SHA256SUMS"]:
        _copy(local / name, drive_target / name)
    return verify(drive_target, sums)
