"""Frozen-vector multi-task heads, TRAIN-only weights and finite masked losses."""

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from .annotation_loss import weighted_bce
from .head_data import MULTI
from .schema import HEADS

COEFFICIENTS = {
    "category": 1.0,
    "subcategory": 1.0,
    "subject_tags": 0.5,
    "editorial_format": 0.5,
    "intent": 1.0,
}


class MultiTaskMLP(nn.Module):
    def __init__(self, widths):
        super().__init__()
        self.trunk = nn.Sequential(
            nn.Linear(384, 512), nn.LayerNorm(512), nn.GELU(), nn.Dropout(0.2)
        )
        self.heads = nn.ModuleDict({h: nn.Linear(512, widths[h]) for h in HEADS})

    def forward(self, x):
        shared = self.trunk(x)
        return {h: self.heads[h](shared) for h in HEADS}


def training_weights(data, config=None):
    if data["split"] != "train":
        raise ValueError("class weights may be fitted only on TRAIN")
    config = config or {}
    weights = {}
    status = {}
    for h in HEADS:
        k = len(data["labels"][h])
        rows = data["eligible"][h]
        if h in MULTI:
            observed = rows[:, None] & data["mask"][h]
            positive = ((data["y"][h] > 0) & observed).sum(axis=0)
            negative = ((data["y"][h] == 0) & observed).sum(axis=0)
            w = np.divide(
                negative,
                positive,
                out=np.ones(k, float),
                where=(positive > 0) & (negative > 0),
            )
            if h == "subject_tags" and config.get("tag_class_balancing", True) is False:
                w = np.ones(k)
            weights[h] = w.astype(np.float32)
            status[h] = {
                "available": bool(observed.any()),
                "observed_elements": int(observed.sum()),
                "observed_rows": int(rows.sum()),
                "positive_counts": positive.tolist(),
                "negative_counts": negative.tolist(),
                "unsupported_positive_labels": [
                    data["labels"][h][j] for j in range(k) if not positive[j]
                ],
                "constant_labels": [
                    data["labels"][h][j]
                    for j in range(k)
                    if (positive[j] + negative[j]) > 0
                    and (positive[j] == 0 or negative[j] == 0)
                ],
                "weighting": "pos_weight=negative/positive if both observed classes, else1; elementwise finite BCE",
            }
        else:
            valid = rows & (data["y"][h] >= 0)
            counts = np.bincount(data["y"][h][valid], minlength=k)
            present = counts > 0
            weights[h] = (
                np.divide(
                    valid.sum(),
                    present.sum() * counts,
                    out=np.zeros(k, float),
                    where=present,
                ).astype(np.float32)
                if present.any()
                else np.zeros(k, np.float32)
            )
            status[h] = {
                "available": bool(valid.any()),
                "observed_rows": int(valid.sum()),
                "positive_counts": counts.tolist(),
                "unsupported_positive_labels": [
                    data["labels"][h][j] for j in range(k) if not counts[j]
                ],
                "weighting": "n/(number_observed_classes*class_count), then mean of weighted per-row CE",
            }
    if config.get("intent_class_weighting", "balanced") == "sqrt_inverse_frequency":
        counts = np.array(status["intent"]["positive_counts"], dtype=float)
        base = np.sqrt(weights["intent"])
        mean = float((base * counts).sum() / counts.sum()) if counts.sum() else 0
        weights["intent"] = (base / mean if mean else base).astype(np.float32)
        status["intent"]["weighting"] = (
            "sqrt inverse frequency, normalized to mean TRAIN row weight1; unsupported class0"
        )
    status["subject_tags"]["class_balancing_enabled"] = config.get(
        "tag_class_balancing", True
    )
    return weights, status


def masked_loss(logits, batch, weights, subcategory_parents, coefficients=None):
    coefficients = coefficients or COEFFICIENTS
    total = next(iter(logits.values())).reshape(-1)[:1].sum() * 0
    counts = {}
    terms = {}
    for h in HEADS:
        raw = logits[h]
        if not torch.isfinite(raw).all():
            raise ValueError("nonfinite raw logits; no masked NaN arithmetic allowed")
        eligible = batch["eligible"][h]
        if h in MULTI:
            mask = batch["mask"][h] & eligible[:, None]
            count = int(mask.sum().item())
            # Never pass disallowed -inf logits to BCE; select finite raw values.
            if count:
                term = weighted_bce(
                    raw,
                    batch["y"][h],
                    mask,
                    batch["cell_weights"][h],
                    pos_weight=weights[h],
                )
            else:
                term = raw.reshape(-1)[:1].sum() * 0
        else:
            rows = eligible & (batch["y"][h] >= 0)
            count = int(rows.sum().item())
            if count:
                chosen = raw[rows]
                truth = batch["y"][h][rows]
                if h == "subcategory":
                    parent = batch["y"]["category"][rows]
                    if (parent < 0).any():
                        raise ValueError("missing true parent")
                    allowed = (subcategory_parents[None, :] == parent[:, None]) & batch[
                        "mask"
                    ][h][rows]
                    if not allowed.gather(1, truth[:, None]).all():
                        raise ValueError("true parent conflict")
                    chosen = chosen.masked_fill(~allowed, -torch.inf)
                term = F.cross_entropy(
                    chosen, truth, weight=weights[h], reduction="none"
                ).mean()
            else:
                term = raw.reshape(-1)[:1].sum() * 0
        counts[h] = count
        terms[h] = term
        total = total + coefficients[h] * term
    if not torch.isfinite(total):
        raise ValueError("nonfinite masked loss")
    return total, counts, terms


def tensor_batch(data, indices, device):
    return {
        "cell_weights": {
            h: torch.as_tensor(
                data["cell_weights"][h][indices], dtype=torch.float32, device=device
            )
            for h in HEADS
        },
        "x": torch.as_tensor(
            np.array(data["x"][indices], copy=True), dtype=torch.float32, device=device
        ),
        "y": {h: torch.as_tensor(data["y"][h][indices], device=device) for h in HEADS},
        "mask": {
            h: torch.as_tensor(
                data["mask"][h][indices], dtype=torch.bool, device=device
            )
            for h in HEADS
        },
        "eligible": {
            h: torch.as_tensor(
                data["eligible"][h][indices], dtype=torch.bool, device=device
            )
            for h in HEADS
        },
    }


def mlp_logits(model, x, device, batch_size=1024):
    result = {h: [] for h in HEADS}
    model.eval()
    with torch.inference_mode():
        for start in range(0, len(x), batch_size):
            v = model(
                torch.as_tensor(
                    np.array(x[start : start + batch_size], copy=True),
                    dtype=torch.float32,
                    device=device,
                )
            )
            for h in HEADS:
                result[h].append(v[h].cpu().numpy())
    return {
        h: np.concatenate(v)
        if v
        else np.empty((0, model.heads[h].out_features), np.float32)
        for h, v in result.items()
    }
