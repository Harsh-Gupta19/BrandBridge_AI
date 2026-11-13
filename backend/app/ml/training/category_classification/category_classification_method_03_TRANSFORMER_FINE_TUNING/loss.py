"""Weighted effective-batch cross-entropy with mathematically correct accumulation."""

from __future__ import annotations

import pandas as pd
import torch
from torch.nn import functional as F


def train_class_weights(data: pd.DataFrame, labels: list[str], mode: str | None) -> torch.Tensor:
    train = data.loc[data.split.eq("Train")]
    counts = train.category.value_counts().reindex(labels, fill_value=0)
    if (counts == 0).any():
        raise ValueError("Every original category needs Train support")
    if mode not in {None, "balanced"}:
        raise ValueError("Unsupported class weighting")
    return torch.tensor(
        (len(train) / (len(labels) * counts)).to_numpy() if mode else [1.0] * len(labels),
        dtype=torch.float32,
    )


def denominator(targets: torch.Tensor, weights: torch.Tensor) -> torch.Tensor:
    """One sum across the complete actual accumulation window, including partial tails."""
    return weights.to(targets.device)[targets].sum()


def loss_sum(logits: torch.Tensor, targets: torch.Tensor, weights: torch.Tensor) -> torch.Tensor:
    return F.cross_entropy(logits, targets, weight=weights.to(logits), reduction="sum")


def accumulated_loss(
    logits: torch.Tensor,
    targets: torch.Tensor,
    weights: torch.Tensor,
    window_denominator: torch.Tensor,
) -> torch.Tensor:
    # Dividing each *sum* by the same denominator exactly matches weighted CE over
    # the concatenated effective batch. Averaging microbatch means does not.
    return loss_sum(logits, targets, weights) / window_denominator.to(logits)
