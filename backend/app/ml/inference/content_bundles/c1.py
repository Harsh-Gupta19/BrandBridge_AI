"""C1 of bundles v1.1 (D202): the pinned base e5 + the LoRA update added at load time in plain
PyTorch (W ← W + (lora_alpha / r)·B·A) + six linear heads on mean-pooled tokens. peft is never
imported. Subcategory = p(category) · p(subcategory | category)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from app.ml.inference.content_bundles.bundle import BundleError, read_sums, sha256

LORA_PREFIX = "base_model.model."
MULTI = ("subject_tags", "editorial_format")
PLAIN_LORA = {"peft_type": "LORA", "use_rslora": False, "use_dora": False, "fan_in_fan_out": False,
              "bias": "none", "rank_pattern": {}, "alpha_pattern": {}, "modules_to_save": None,
              "layers_to_transform": None}


def apply_lora(encoder, adapter_dir: Path) -> dict[str, Any]:
    """Add the adapter's update to every target Linear in place; refuse anything but plain LoRA
    and any adapter that does not cover every target module of the base exactly once."""
    import torch
    from safetensors.torch import load_file

    conf = json.loads((adapter_dir / "adapter_config.json").read_text())
    for k, v in PLAIN_LORA.items():
        if conf.get(k, v) != v:
            raise BundleError(f"LoRA adapter: {k} = {conf.get(k)!r} is not supported")
    scale = conf["lora_alpha"] / conf["r"]
    state = load_file(str(adapter_dir / "adapter_model.safetensors"))
    params = dict(encoder.named_parameters())
    done = []
    for key in sorted(state):
        if not key.endswith(".lora_A.weight"):
            continue
        module = key[len(LORA_PREFIX):-len(".lora_A.weight")]
        a, b = state[key], state[f"{LORA_PREFIX}{module}.lora_B.weight"]
        w = params[f"{module}.weight"]
        if a.shape != (conf["r"], w.shape[1]) or b.shape != (w.shape[0], conf["r"]):
            raise BundleError(f"LoRA adapter: shapes do not fit {module}")
        with torch.no_grad():
            w += (b.to(w.dtype) @ a.to(w.dtype)) * scale
        done.append(module)
    targets = {n[: -len(".weight")] for n in params if n.endswith(".weight")
               and any(n[: -len(".weight")].endswith(t) for t in conf["target_modules"])}
    if set(done) != targets or len(state) != 2 * len(done):
        raise BundleError(f"LoRA adapter covers {len(done)} modules, the base has {len(targets)}")
    return {"applied_by": "plain PyTorch at load time", "modules": len(done), "rank": conf["r"],
            "alpha": conf["lora_alpha"], "scale": scale}


def verify_base_encoder(encoder_dir: Path, weights_sha256: str) -> None:
    """The local base e5 folder is the pinned one: model id, revision and weights SHA-256."""
    from app.core import content_policy as policy

    ref_file = encoder_dir / "encoder_reference.json"
    if not ref_file.is_file():
        raise BundleError("the base e5 folder has no encoder_reference.json")
    ref = json.loads(ref_file.read_text())
    if ref.get("model_id") != policy.ENCODER_NAME or ref.get("encoder_revision") != policy.ENCODER_REVISION:
        raise BundleError("the base e5 folder is not the pinned model and revision")
    if sha256(encoder_dir / "model.safetensors") != weights_sha256:
        raise BundleError("the base e5 weights differ from the pinned SHA-256")


class C1Model:
    def __init__(self, folder: Path, encoder_dir: Path, *, batch_size: int = 64) -> None:
        import torch
        from safetensors.torch import load_file
        from transformers import AutoModel, AutoTokenizer

        for name, digest in read_sums(folder).items():
            if sha256(folder / name) != digest:
                raise BundleError(f"c1: {name} changed")
        meta = json.loads((folder / "config.json").read_text())
        if meta.get("variant") != "C1":
            raise BundleError("c1: not a LoRA (C1) bundle")
        verify_base_encoder(encoder_dir, meta["base_weights_sha256"])
        cfg = meta["config"]
        self.heads_order = list(cfg["heads"])
        self.max_length = int(cfg["max_length"])
        self.batch_size = batch_size
        self.labels = json.loads((folder / "label_maps.json").read_text())
        torch.set_grad_enabled(False)
        self.encoder = AutoModel.from_pretrained(str(encoder_dir), local_files_only=True)
        self.lora = apply_lora(self.encoder, folder / "adapter")
        self.encoder.eval()
        hidden = self.encoder.config.hidden_size
        self.heads = torch.nn.ModuleDict(
            {h: torch.nn.Linear(hidden, len(self.labels[h])) for h in self.heads_order})
        self.heads.load_state_dict(load_file(str(folder / "heads.safetensors")))
        self.heads.eval()
        self.tokenizer = AutoTokenizer.from_pretrained(str(encoder_dir), local_files_only=True)
        cats, subs = self.labels["category"], self.labels["subcategory"]
        self.children = np.array([[s.split("__")[0] == c for s in subs] for c in cats])

    def proba(self, texts: list[str]) -> dict[str, np.ndarray]:
        import torch

        with torch.inference_mode():
            return self._proba(texts)

    def _proba(self, texts: list[str]) -> dict[str, np.ndarray]:
        import torch

        enc = self.tokenizer(list(texts), truncation=True, max_length=self.max_length)["input_ids"]
        order = np.argsort([len(x) for x in enc], kind="stable")
        parts: dict[str, list] = {h: [] for h in self.heads_order}
        pad = self.tokenizer.pad_token_id
        for start in range(0, len(order), self.batch_size):
            idx = order[start: start + self.batch_size]
            n = max(len(enc[i]) for i in idx)
            ids = np.full((len(idx), n), pad, dtype=np.int64)
            mask = np.zeros((len(idx), n), dtype=np.int64)
            for r, i in enumerate(idx):
                ids[r, : len(enc[i])] = enc[i]
                mask[r, : len(enc[i])] = 1
            ids_t, mask_t = torch.from_numpy(ids), torch.from_numpy(mask)
            out = self.encoder(input_ids=ids_t, attention_mask=mask_t).last_hidden_state
            m = mask_t.unsqueeze(-1).to(out.dtype)
            pooled = (out * m).sum(1) / m.sum(1).clamp(min=1e-9)
            for h, v in self._scores({h: head(pooled) for h, head in self.heads.items()}).items():
                parts[h].append(v)
        back = np.empty(len(order), dtype=np.int64)
        back[order] = np.arange(len(order))
        return {h: np.concatenate(v)[back] for h, v in parts.items()}

    def _scores(self, logits) -> dict[str, np.ndarray]:
        import torch

        out = {}
        cm = torch.from_numpy(self.children)
        for h, lg in logits.items():
            lg = lg.float()
            if h in MULTI:
                out[h] = torch.sigmoid(lg).cpu().numpy()
            elif h == "subcategory" and "category" in logits:
                pc = torch.softmax(logits["category"].float(), 1)
                joint = torch.zeros_like(lg)
                for c in range(cm.shape[0]):
                    kids = cm[c]
                    joint[:, kids] = pc[:, c: c + 1] * torch.softmax(lg[:, kids], 1)
                out[h] = joint.cpu().numpy()
            else:
                out[h] = torch.softmax(lg, 1).cpu().numpy()
        return out
