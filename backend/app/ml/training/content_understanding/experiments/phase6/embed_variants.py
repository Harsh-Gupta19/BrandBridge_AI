"""Embed the Phase 6 input variants with the pinned e5-small (D131, D133).

CPU and GPU vectors are never mixed: each device writes its own root (`ROOTS`), every manifest
records its device, and `embed_variant` refuses a root that belongs to the other device. The GPU
run (T4, fp16 as in Phase 3) re-embeds `default` first and is the one the ablations use; the CPU
`default` is kept as a record and a parity check.

Called by notebooks/.../04_embed_ablations.ipynb. Per variant: inputs/<variant>.parquet ->
vectors/<variant>/model_input.npy (+ language_input.npy when the variant changes the cleaned body),
index.parquet (post_id order), manifest.json and SHA256SUMS. Resume-safe: a variant whose
SHA256SUMS verifies is skipped. Same encoder path as Phase 3 (PinnedContentEncoder check,
sentence-transformers, mean pooling, L2-normalised), on CPU in float32, stored as float16; the
chunk_pool variant averages its window vectors per post and renormalises. Every ablation is
compared with the `default` variant embedded the same way, never with the GPU vectors.
"""

import hashlib
import json
import os
import platform
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.core import content_policy as policy
from app.ml.training.content_understanding.embed import QUERY, encode, load_model
from app.ml.training.content_understanding.experiments.phase6.render import MAX_SEQ

ROOTS = {"cpu": "phase6", "cuda": "phase6_gpu"}  # vectors/<root>/<variant> on Drive
BATCH = {"cpu": 64, "cuda": 256}
BATCH_LONG = {"cpu": 32, "cuda": 96}  # len512


def root_for(device: str) -> str:
    return ROOTS["cuda" if str(device).startswith("cuda") else "cpu"]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sums_ok(folder: Path) -> bool:
    sums = folder / "SHA256SUMS"
    if not sums.exists():
        return False
    for line in sums.read_text().splitlines():
        digest, name = line.split(None, 1)
        if not (folder / name).exists() or sha256(folder / name) != digest:
            return False
    return True


def check_prefix(texts: list[str]) -> None:
    if not all(t.startswith(QUERY) or t == QUERY.strip() for t in texts):
        raise ValueError("every input must already start with 'query: '")


def pool(post_ids: np.ndarray, vectors: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Mean of the L2-normalised window vectors per post, renormalised; posts in sorted order."""
    codes, inv = np.unique(post_ids, return_inverse=True)
    out = np.zeros((len(codes), vectors.shape[1]), dtype=np.float64)
    np.add.at(out, inv, vectors.astype(np.float64))
    out /= np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-12)
    return codes, out.astype(np.float16)


def embed_variant(
    inputs: Path,
    encoder_dir: Path,
    out_root: Path,
    *,
    device: str = "cpu",
    batch_size: int | None = None,
    threads: int | None = None,
) -> dict[str, Any]:
    import torch

    name = Path(inputs).stem
    if Path(out_root).name not in ROOTS.values() or Path(out_root).name != root_for(device):
        raise ValueError(f"{device} vectors must go to a '{root_for(device)}' folder (D133)")
    out = Path(out_root) / name
    if _sums_ok(out):
        return {"variant": name, "skipped": "already embedded (SHA256SUMS verified)"}
    out.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(threads or os.cpu_count() or 1)
    frame = pd.read_parquet(inputs).sort_values(["post_id", "chunk"]).reset_index(drop=True)
    check_prefix(frame.text.tolist())
    model, revision = load_model(Path(encoder_dir), device)
    if revision != policy.ENCODER_REVISION:
        raise ValueError("encoder revision differs from the pinned revision")
    model.max_seq_length = MAX_SEQ.get(name, 256)
    kind = "cuda" if str(device).startswith("cuda") else "cpu"
    batch_size = batch_size or (BATCH_LONG if name == "len512" else BATCH)[kind]
    t0 = time.time()
    vecs = encode(model, frame.text.tolist(), batch_size)
    post_ids, vecs = pool(frame.post_id.to_numpy(), vecs)
    files = {}
    pd.DataFrame({"post_id": post_ids}).to_parquet(out / "index.parquet", index=False)
    np.save(out / "model_input.npy", vecs)
    if "language_text" in frame:
        first = frame[frame.chunk == 0].set_index("post_id").loc[post_ids]
        lv = encode(model, [QUERY + t for t in first.language_text.fillna("")], batch_size)
        np.save(out / "language_input.npy", lv)
    for f in ("index.parquet", "model_input.npy", "language_input.npy"):
        if (out / f).exists():
            files[f] = sha256(out / f)
    manifest = {
        "kind": "phase6_ablation_vectors_v1",
        "variant": name,
        "built_at": datetime.now(UTC).isoformat(),
        "encoder": f"{policy.ENCODER_NAME}@{revision}",
        "max_seq_length": model.max_seq_length,
        "device": device,
        "threads": torch.get_num_threads(),
        "dtype": "float16 (fp16 model on GPU)"
        if kind == "cuda"
        else "float32 compute, float16 stored",
        "gpu": torch.cuda.get_device_name(0) if kind == "cuda" else None,
        "batch_size": batch_size,
        "python": platform.python_version(),
        "torch": torch.__version__,
        "inputs_sha256": sha256(inputs),
        "rows_embedded": int(len(frame)),
        "posts": int(len(post_ids)),
        "seconds": round(time.time() - t0, 1),
        "files": files,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    lines = [f"{h}  {n}" for n, h in sorted(files.items())]
    lines.append(f"{sha256(out / 'manifest.json')}  manifest.json")
    (out / "SHA256SUMS").write_text("\n".join(lines) + "\n")
    return {k: manifest[k] for k in ("variant", "posts", "rows_embedded", "seconds", "threads")}


def parity(default_dir: Path, frozen_dir: Path) -> dict[str, float]:
    """Cosine between two vector folders on the same posts (e.g. GPU default vs CPU default, or
    vs the Phase 3 GPU vectors)."""
    a_idx = pd.read_parquet(Path(default_dir) / "index.parquet").post_id
    b_idx = pd.read_parquet(Path(frozen_dir) / "index.parquet").post_id
    pos = pd.Series(np.arange(len(b_idx)), index=b_idx)[a_idx].to_numpy()
    a = np.load(Path(default_dir) / "model_input.npy").astype(np.float32)
    b = np.load(Path(frozen_dir) / "model_input.npy")[pos].astype(np.float32)
    cos = (a * b).sum(1) / (np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1)).clip(1e-12)
    return {"posts": int(len(cos)), "cos_mean": float(cos.mean()), "cos_min": float(cos.min()),
            "share_below_0_9995": float((cos < 0.9995).mean())}  # fmt: skip
