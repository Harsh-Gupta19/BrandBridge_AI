"""Assemble the v1.1 shadow release: the folder the Azure shadow job downloads (local, no cloud).

    cd backend
    python -m scripts.ops.build_shadow_release \\
        --bundles ../.local/content_bundles/bundles_v1_1 \\
        --encoder ../.local/models/output01/encoder_<hash> \\
        --out ../.local/content_bundles/release --release content_bundles_v1_1_2026-12-02

Result: <out>/<release>/ with
    bundles/{output01,commercial_intent,language}/   the three v1.1 bundles (the reference pack and
                                                     the check_*.json reports are not needed to score)
    encoder/                                         the pinned base e5 the bundles were built on
    README.md                                        what it is and the three bundle ids
    SHA256SUMS                                       "<sha256>  <relative path>" for every other file
Nothing is uploaded. The folder is checked with the same function the job runs after the download
(scripts.fetch_models.verify_release), and the three bundles with verify_set. Upload it yourself:

    az storage blob upload-batch --account-name bbstoarage --destination models \\
        --destination-path <release> --source <out>/<release> --auth-mode login

and give the job the release name (SHADOW_RELEASE). Refuses to write into a folder that exists.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.ml.inference.content_bundles.bundle import NAMES, verify_set
from scripts.fetch_models import SUMS, verify_release

README = """# Content models v1.1, shadow release

The three v1.1 content bundles and the pinned base e5 encoder they were built on, as one release for
the Azure shadow job (`backend/scripts/shadow_job.sh`). Built {built} by
`scripts/ops/build_shadow_release.py`; every file is listed in SHA256SUMS and checked by
`scripts/fetch_models.py` before scoring starts.

| Bundle | id |
|---|---|
{rows}

    bundles/   output01, commercial_intent, language   -> CONTENT_SHADOW_BUNDLES_DIR
    encoder/   the base encoder                          -> CONTENT_SHADOW_ENCODER_DIR

Shadow mode: these models score posts next to the active ones under candidate model versions and
change nothing a user sees.
"""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(4 * 1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _copy_tree(source: Path, destination: Path) -> None:
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))


def build(bundles: Path, encoder: Path, out: Path, release: str) -> dict[str, Any]:
    if not encoder.is_dir() or not any(encoder.iterdir()):
        raise SystemExit(f"The encoder folder {encoder} is missing or empty.")
    manifests = verify_set(bundles)  # raises when a bundle is missing, edited or from another build
    target = out / release
    if target.exists():
        raise SystemExit(f"{target} exists already; choose another --release or remove it.")
    target.mkdir(parents=True)
    try:
        for name in NAMES:
            _copy_tree(bundles / name, target / "bundles" / name)
        _copy_tree(encoder, target / "encoder")
        ids = {name: str(manifests[name]["bundle_id"])[:12] for name in NAMES}
        rows = "\n".join(f"| {name} | `{ids[name]}` |" for name in NAMES)
        (target / "README.md").write_text(
            README.format(built=datetime.now(UTC).date().isoformat(), rows=rows), encoding="utf-8")
        files = sorted(p for p in target.rglob("*") if p.is_file() and p != target / SUMS)
        (target / SUMS).write_text(
            "".join(f"{_sha256(p)}  {p.relative_to(target).as_posix()}\n" for p in files),
            encoding="utf-8")
        problem = verify_release(target)
        if problem:
            raise SystemExit(f"The release does not verify: {problem}")
        verify_set(target / "bundles")  # the copies, not the sources
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)  # never leave a half-built release behind
        raise
    return {"release": release, "path": str(target), "files": len(files) + 1,
            "bytes": sum(p.stat().st_size for p in files), "bundle_ids": ids}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--bundles", type=Path, required=True,
                   help="folder holding output01 / commercial_intent / language")
    p.add_argument("--encoder", type=Path, required=True, help="the pinned base encoder folder")
    p.add_argument("--out", type=Path, required=True, help="where the release folder is created")
    p.add_argument("--release", required=True, help="release name, e.g. content_bundles_v1_1_2026-12-02")
    return p


def main(argv: list[str] | None = None) -> dict[str, Any]:
    args = parser().parse_args(argv)
    result = build(args.bundles, args.encoder, args.out, args.release)
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    main()
    sys.exit(0)
