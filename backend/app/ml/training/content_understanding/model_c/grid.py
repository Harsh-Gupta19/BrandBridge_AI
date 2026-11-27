"""Model-C trial grids (≤ 20 per variant, D66 / D81): C1 = 12 base trials + 4 loss/weighting
variants applied to the best base trial. C2 is trimmed from C1's results (D126): weak-negative
weight fixed at 0.1, encoder lr {1e-5, 2e-5, 4e-5} × head lr {5e-4, 1e-3} = 6 base trials, plus C1's
best variant overall (uncertainty head weighting, D128) on the best C2 base trial = 7. C2 trials
and ONE extended C1 trial (C1's best single configuration) run up to 10 epochs with early stopping
(patience 2) on the creator holdout (D127); C1 budget 17 ≤ 20. C3 ≤ 6 (only if time allows)."""

import itertools
from dataclasses import replace

from app.ml.training.content_understanding.model_c.config import TrainConfig

BUDGET = {"C1": 20, "C2": 20, "C3": 6}
C2_WEAK_NEG = 0.1  # D126: C1's best (0.1 >= 0.3 > 1.0 at every learning rate)
C1_BEST_LOSS = "asymmetric"  # D126: best C1 loss variant (0.7447 vs focal 0.7401, BCE 0.7386)
EXTENDED_EPOCHS = 10  # D127: every C1 trial peaked at its last (5th) epoch on the holdout


def base(variant: str, seed: int = 13) -> list[TrainConfig]:
    out = []
    if variant == "C1":
        for r, lr, w in itertools.product([8, 16], [1e-4, 2e-4, 4e-4], [0.1, 0.3]):
            out.append(TrainConfig(variant="C1", seed=seed, lora_rank=r, lr_lora=lr, weak_neg=w))
    elif variant == "C2":
        for lr, lh in itertools.product([1e-5, 2e-5, 4e-5], [5e-4, 1e-3]):
            out.append(
                TrainConfig(
                    variant="C2",
                    seed=seed,
                    lr_encoder=lr,
                    lr_heads=lh,
                    weak_neg=C2_WEAK_NEG,
                    max_epochs=EXTENDED_EPOCHS,
                    patience=2,
                )
            )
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


def variants_for(variant: str, best: TrainConfig) -> list[TrainConfig]:
    """Trials applied to the best base trial: C1 all four, C2 only C1's best variant overall,
    uncertainty head weighting (D128; replaces D126's asymmetric loss)."""
    if variant == "C2":
        return [replace(best, head_weighting="uncertainty")]
    return variants_of(best)


C2_EDGE = ((8e-5, 1e-3), (4e-5, 2e-3))  # D136: C2's best (4e-5, 1e-3) sat on the grid edge


def c2_edge(seed: int = 13) -> list[TrainConfig]:
    """Two edge-extension trials beyond C2's best base learning rates (BCE, equal weighting,
    weak-neg 0.1, up to 10 epochs, as the C2 base grid), run before the structured trial."""
    return [
        TrainConfig(
            variant="C2",
            seed=seed,
            lr_encoder=lr,
            lr_heads=lh,
            weak_neg=C2_WEAK_NEG,
            max_epochs=EXTENDED_EPOCHS,
            patience=2,
        )
        for lr, lh in C2_EDGE
    ]


def extended(best_overall: TrainConfig) -> TrainConfig:
    """C1's extra trial: its best single configuration with up to 10 epochs (D127)."""
    return replace(best_overall, max_epochs=EXTENDED_EPOCHS, patience=2)


C1_LONG_EPOCHS = 15  # D142: the 10-epoch C1 trial also peaked at its last epoch


def c1_long(best_c1: TrainConfig) -> TrainConfig:
    """C1's best single configuration with up to 15 epochs, patience 2 (C1 budget 18 <= 20)."""
    return replace(best_c1, max_epochs=C1_LONG_EPOCHS, patience=2)


N_VARIANTS = {"C1": 4, "C2": 1}
N_EXTENDED = {"C1": 1, "C2": 0}


def c3_from(best_c2: TrainConfig) -> list[TrainConfig]:
    return [replace(best_c2, variant="C3", lr_encoder=lr) for lr in (1e-5, 2e-5, 3e-5)]
