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


def export(
    run_folder: Path,
    encoder_dir: Path,
    out_dir: Path,
    *,
    verify: bool = True,
    structured_stats: tuple | None = None,
) -> dict:
    """`structured_stats` = (train mean, train SD) of A's structured features, needed (and saved in
    the bundle) when the configuration feeds them to some heads (D109)."""
    from safetensors.torch import save_file

    cfg = TrainConfig.from_dict(
        yaml.safe_load((Path(run_folder) / "config.yaml").read_text())["params"]
    )
    if cfg.wants_structured and structured_stats is None:
        raise ValueError("this configuration uses structured features: pass structured_stats")
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise FileExistsError(out_dir)
    out_dir.mkdir(parents=True)
    n_structured = len(structured_stats[0]) if cfg.wants_structured else 0
    model = MultiTaskModel(load_encoder(encoder_dir, cfg, verify=verify), cfg, n_structured)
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
    if cfg.wants_structured:
        from app.ml.training.content_understanding.experiments.data import STRUCTURED

        mu, sd = structured_stats
        (out_dir / "structured_features.json").write_text(
            json.dumps(
                {
                    "heads": [h for h in cfg.heads if cfg.structured_for(h)],
                    "columns": list(STRUCTURED),
                    "prior_columns": int(len(mu) - len(STRUCTURED)),
                    "standardise": "(x - train_mean) / train_sd",
                    "train_mean": [float(x) for x in mu],
                    "train_sd": [float(x) for x in sd],
                },
                indent=1,
            )
            + "\n"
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


def load_bundle(bundle_dir: Path, encoder_dir: Path, *, verify: bool = True):
    """Rebuild the exported model (D166): checks SHA256SUMS, rebuilds the pinned base encoder,
    loads the LoRA adapter (C1) or the trained encoder layers (C2 / C3) and the heads. Returns
    (model in eval mode, TrainConfig). Structured-feature bundles are not supported here."""
    from peft import set_peft_model_state_dict
    from safetensors.torch import load_file

    bundle_dir = Path(bundle_dir)
    for line in (bundle_dir / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split(None, 1)
        if _sha(bundle_dir / name) != digest:
            raise RuntimeError(f"bundle file changed: {name}")
    meta = json.loads((bundle_dir / "config.json").read_text())
    cfg = TrainConfig.from_dict(meta["config"])
    if cfg.wants_structured:
        raise NotImplementedError("bundles with structured features need their feature stats")
    model = MultiTaskModel(load_encoder(encoder_dir, cfg, verify=verify), cfg)
    if cfg.variant == "C1":
        adapter = bundle_dir / "adapter"
        weights = adapter / "adapter_model.safetensors"
        state = (
            load_file(str(weights))
            if weights.exists()
            else torch.load(adapter / "adapter_model.bin")
        )
        set_peft_model_state_dict(model.encoder, state)
    else:
        model.encoder.load_state_dict(
            load_file(str(bundle_dir / "encoder_trained.safetensors")), strict=False
        )
    model.heads.load_state_dict(load_file(str(bundle_dir / "heads.safetensors")))
    return model.eval(), cfg
