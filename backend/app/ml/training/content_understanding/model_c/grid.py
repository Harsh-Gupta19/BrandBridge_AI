"""Model-C trial grids (≤ 20 per variant, D66 / D81): 12 base trials + 4 loss/weighting variants
applied to the best base trial; C3 ≤ 6 (only if time allows)."""

import itertools
from dataclasses import replace

from app.ml.training.content_understanding.model_c.config import TrainConfig

BUDGET = {"C1": 20, "C2": 20, "C3": 6}


def base(variant: str, seed: int = 13) -> list[TrainConfig]:
    out = []
    if variant == "C1":
        for r, lr, w in itertools.product([8, 16], [1e-4, 2e-4, 4e-4], [0.1, 0.3]):
            out.append(TrainConfig(variant="C1", seed=seed, lora_rank=r, lr_lora=lr, weak_neg=w))
    elif variant == "C2":
        for lr, lh, w in itertools.product([1e-5, 2e-5, 4e-5], [5e-4, 1e-3], [0.1, 0.3]):
            out.append(TrainConfig(variant="C2", seed=seed, lr_encoder=lr, lr_heads=lh, weak_neg=w))
    else:
        raise ValueError(variant)
    return out


def variants_of(best: TrainConfig) -> list[TrainConfig]:
    return [
        replace(best, multi_loss="focal"),
        replace(best, multi_loss="asymmetric"),
        replace(best, head_weighting="uncertainty"),
        replace(best, weak_neg=1.0),
    ]


def c3_from(best_c2: TrainConfig) -> list[TrainConfig]:
    return [replace(best_c2, variant="C3", lr_encoder=lr) for lr in (1e-5, 2e-5, 3e-5)]
