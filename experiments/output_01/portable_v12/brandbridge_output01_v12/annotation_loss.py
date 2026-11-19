"""Policy-weighted finite BCE reduction; no fitting or encoder dependency."""


def weighted_bce(logits, targets, mask, cell_weights, pos_weight=None):
    """Weights scale TRAIN loss only; caller must not pass them to metrics.

    Reduction is sum(weight * loss on observed cells) / sum(observed weights).
    Optional TRAIN-derived class balancing is a separate BCE pos_weight factor.
    """
    import torch
    from torch.nn import functional as F

    if not (logits.shape == targets.shape == mask.shape == cell_weights.shape):
        raise ValueError("BCE shape mismatch")
    if not torch.isfinite(logits).all() or not torch.isfinite(cell_weights).all():
        raise ValueError("nonfinite BCE input")
    if (cell_weights < 0).any():
        raise ValueError("negative cell weights")
    selected = mask.bool() & (cell_weights > 0)
    if not selected.any():
        return logits.sum() * 0
    if (
        not torch.isfinite(targets[selected]).all()
        or ((targets[selected] < 0) | (targets[selected] > 1)).any()
    ):
        raise ValueError("invalid observed BCE target")
    safe_targets = torch.where(selected, targets, torch.zeros_like(targets))
    raw = F.binary_cross_entropy_with_logits(
        logits, safe_targets, pos_weight=pos_weight, reduction="none"
    )
    weights = cell_weights[selected]
    return (raw[selected] * weights).sum() / weights.sum()
