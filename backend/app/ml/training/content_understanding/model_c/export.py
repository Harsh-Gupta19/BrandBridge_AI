"""Export the best model C as one bundle: base reference + adapter or trained layers + heads +
label maps + config, with SHA256SUMS. Refuses if the pinned base weights changed."""

import hashlib
import json
import shutil
from pathlib import Path

import torch
import yaml

from app.core import content_policy as policy
from app.ml.inference.content_encoder import ENCODER_WEIGHTS_SHA256
from app.ml.training.content_understanding.experiments.labels import spec
from app.ml.training.content_understanding.model_c.config import TrainConfig
from app.ml.training.content_understanding.model_c.model import MultiTaskModel, load_encoder


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def export(run_folder: Path, encoder_dir: Path, out_dir: Path, *, verify: bool = True) -> dict:
    from safetensors.torch import save_file

    cfg = TrainConfig.from_dict(
        yaml.safe_load((Path(run_folder) / "config.yaml").read_text())["params"]
    )
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise FileExistsError(out_dir)
    out_dir.mkdir(parents=True)
    model = MultiTaskModel(load_encoder(encoder_dir, cfg, verify=verify), cfg)
    model.load_state_dict(torch.load(run_folder / "best.pt", map_location="cpu"), strict=False)
    if cfg.variant == "C1":
        model.encoder.save_pretrained(out_dir / "adapter")
    else:
        layers = {
            n: p.detach().contiguous()
            for n, p in model.encoder.named_parameters()
            if p.requires_grad
        }
        save_file(layers, out_dir / "encoder_trained.safetensors")
    save_file(
        {n: p.detach().contiguous() for n, p in model.heads.named_parameters()},
        out_dir / "heads.safetensors",
    )
    (out_dir / "label_maps.json").write_text(
        json.dumps({h: list(spec(h).labels) for h in cfg.heads}, indent=1) + "\n"
    )
    shutil.copy2(
        Path(encoder_dir) / "encoder_reference.json", out_dir / "base_encoder_reference.json"
    )
    if _sha(Path(encoder_dir) / "model.safetensors") != ENCODER_WEIGHTS_SHA256:
        raise RuntimeError("the pinned base weights changed; refusing to export")
    meta = {
        "kind": "model_c_bundle_v1",
        "base": f"{policy.ENCODER_NAME}@{policy.ENCODER_REVISION}",
        "base_weights_sha256": ENCODER_WEIGHTS_SHA256,
        "variant": cfg.variant,
        "config": cfg.to_dict(),
        "run_id": run_folder.name,
        "subcategory_inference": "p(category) * p(subcategory | category)",
        "input": "preprocess_v2 model_input (query: …), max_length 256, mean pooling",
    }
    (out_dir / "config.json").write_text(json.dumps(meta, indent=1) + "\n")
    files = sorted(p for p in out_dir.rglob("*") if p.is_file())
    (out_dir / "SHA256SUMS").write_text(
        "".join(f"{_sha(p)}  {p.relative_to(out_dir)}\n" for p in files)
    )
    return {
        "bundle": str(out_dir),
        "files": len(files),
        "bytes": sum(p.stat().st_size for p in files),
        "sha256sums": _sha(out_dir / "SHA256SUMS"),
    }
