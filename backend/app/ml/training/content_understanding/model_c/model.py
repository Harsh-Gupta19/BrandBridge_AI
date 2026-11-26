"""Shared encoder (mean pooling) + heads, losses, and joint subcategory inference.

The pinned folder is only read: C1 keeps every base weight frozen (LoRA adapters on attention
q, k, v, o); C2 unfreezes the top `unfreeze_top` layers in this model's own copy; C3 trains all.
"""

from pathlib import Path

import numpy as np
import torch
from torch import nn

from app.ml.training.content_understanding.experiments.approaches import _parent_matrix
from app.ml.training.content_understanding.experiments.labels import spec
from app.ml.training.content_understanding.model_c.config import TrainConfig

MULTI = {"subject_tags", "editorial_format"}


def load_encoder(encoder_dir: Path, cfg: TrainConfig, *, verify: bool = True) -> nn.Module:
    from transformers import AutoModel

    if verify:
        from app.ml.inference.content_encoder import PinnedContentEncoder

        PinnedContentEncoder(Path(encoder_dir))  # id, revision and weights SHA-256 must match
    enc = AutoModel.from_pretrained(str(encoder_dir), local_files_only=True)
    for p in enc.parameters():
        p.requires_grad = False
    if cfg.variant == "C1":
        from peft import LoraConfig, get_peft_model

        enc = get_peft_model(
            enc,
            LoraConfig(
                r=cfg.lora_rank,
                lora_alpha=cfg.alpha,
                lora_dropout=cfg.lora_dropout,
                target_modules=list(cfg.lora_targets),
                bias="none",
            ),
        )
    elif cfg.variant == "C2":
        for layer in enc.encoder.layer[-cfg.unfreeze_top :]:
            for p in layer.parameters():
                p.requires_grad = True
    else:
        for p in enc.parameters():
            p.requires_grad = True
    return enc


class MultiTaskModel(nn.Module):
    def __init__(self, encoder: nn.Module, cfg: TrainConfig, n_structured: int = 0):
        super().__init__()
        self.encoder, self.cfg = encoder, cfg
        hidden = encoder.config.hidden_size
        self.heads = nn.ModuleDict(
            {
                h: nn.Linear(
                    hidden + (n_structured if cfg.structured_for(h) else 0), len(spec(h).labels)
                )
                for h in cfg.heads
            }
        )
        self.log_vars = (
            nn.Parameter(torch.zeros(len(cfg.heads)))
            if cfg.head_weighting == "uncertainty"
            else None
        )

    def forward(self, input_ids, attention_mask, structured=None) -> dict[str, torch.Tensor]:
        out = self.encoder(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state
        m = attention_mask.unsqueeze(-1).to(out.dtype)
        pooled = (out * m).sum(1) / m.sum(1).clamp(min=1e-9)  # mean pooling
        joined = (
            torch.cat([pooled, structured.to(pooled.dtype)], 1) if structured is not None else None
        )
        return {
            h: head(joined if joined is not None and self.cfg.structured_for(h) else pooled)
            for h, head in self.heads.items()
        }

    def trainable(self) -> tuple[list, list]:
        enc = [p for p in self.encoder.parameters() if p.requires_grad]
        heads = list(self.heads.parameters()) + (
            [self.log_vars] if self.log_vars is not None else []
        )
        return enc, heads


# ---------- losses ----------


def children_mask(device=None) -> torch.Tensor:
    """(14 categories, 74 subcategories) bool: allowed children."""
    return torch.from_numpy(_parent_matrix().T.astype(bool)).to(device)


def single_loss(logits, y, w, class_w, smoothing, allowed=None) -> torch.Tensor:
    ok = y >= 0
    if not ok.any():
        return logits.sum() * 0
    lg = logits[ok].float()
    if allowed is not None:  # subcategory: softmax over the gold category's children only
        lg = lg.masked_fill(~allowed[ok], -1e4)
    ce = nn.functional.cross_entropy(
        lg, y[ok], weight=class_w, label_smoothing=smoothing, reduction="none"
    )
    if allowed is not None and smoothing > 0:
        # label smoothing must not put mass on masked classes: recompute over allowed classes only
        logp = torch.log_softmax(lg, 1)
        n_allowed = allowed[ok].sum(1).clamp(min=1)
        smooth = -(logp * allowed[ok]).sum(1) / n_allowed
        nll = -logp.gather(1, y[ok][:, None]).squeeze(1)
        cw = class_w[y[ok]] if class_w is not None else 1.0
        ce = cw * ((1 - smoothing) * nll + smoothing * smooth)
    ww = w[ok]
    return (ce * ww).sum() / ww.sum()


def multi_loss(logits, Y, row_mask, w, weak_neg, kind) -> torch.Tensor:
    if not row_mask.any():
        return logits.sum() * 0
    lg, y, ww = logits[row_mask].float(), Y[row_mask], w[row_mask]
    pw = torch.where(y > 0, torch.ones_like(y), torch.full_like(y, weak_neg)) * ww[:, None]
    if kind == "bce":
        per = nn.functional.binary_cross_entropy_with_logits(lg, y, reduction="none")
    elif kind == "focal":  # gamma 2
        p = torch.sigmoid(lg)
        pt = torch.where(y > 0, p, 1 - p)
        per = (
            nn.functional.binary_cross_entropy_with_logits(lg, y, reduction="none") * (1 - pt) ** 2
        )
    else:  # asymmetric: gamma_pos 0, gamma_neg 4, probability shift 0.05
        p = torch.sigmoid(lg)
        pm = (p - 0.05).clamp(min=0)
        per = -(
            y * torch.log(p.clamp(min=1e-8)) + (1 - y) * pm**4 * torch.log((1 - pm).clamp(min=1e-8))
        )
    return (per * pw).sum() / pw.sum()


def total_loss(
    model, logits, batch, class_w, cfg: TrainConfig
) -> tuple[torch.Tensor, dict[str, float]]:
    losses = {}
    allowed = None
    if "subcategory" in logits:
        cats = batch["category_gold"]
        cm = children_mask(cats.device)
        allowed = torch.zeros(len(cats), cm.shape[1], dtype=torch.bool, device=cats.device)
        allowed[cats >= 0] = cm[cats[cats >= 0]]
    for h, lg in logits.items():
        if h in MULTI:
            losses[h] = multi_loss(
                lg, batch[h], batch[f"{h}_mask"], batch["weights"], cfg.weak_neg, cfg.multi_loss
            )
        else:
            y = batch[h]
            if h == "subcategory":
                y = torch.where(batch["category_gold"] >= 0, y, torch.full_like(y, -1))
            losses[h] = single_loss(
                lg,
                y,
                batch["weights"],
                class_w.get(h),
                cfg.label_smoothing,
                allowed if h == "subcategory" else None,
            )
    vals = torch.stack([losses[h] for h in model.cfg.heads])
    if model.log_vars is not None:
        total = (torch.exp(-model.log_vars) * vals + model.log_vars).sum()
    else:
        total = vals.mean()
    return total, {h: float(v.detach()) for h, v in losses.items()}


# ---------- inference ----------


def head_scores(logits: dict[str, torch.Tensor]) -> dict[str, np.ndarray]:
    """Probabilities per head; subcategory = p(cat) · p(sub | cat) (sums to 1 over subcategories)."""
    out = {}
    for h, lg in logits.items():
        lg = lg.float()
        if h in MULTI:
            out[h] = torch.sigmoid(lg).cpu().numpy()
        elif h == "subcategory" and "category" in logits:
            cm = children_mask(lg.device)  # (C, S)
            pc = torch.softmax(logits["category"].float(), 1)  # (n, C)
            joint = torch.zeros_like(lg)
            for c in range(cm.shape[0]):
                kids = cm[c]
                joint[:, kids] = pc[:, c : c + 1] * torch.softmax(lg[:, kids], 1)
            out[h] = joint.cpu().numpy()
        else:
            out[h] = torch.softmax(lg, 1).cpu().numpy()
    return out
