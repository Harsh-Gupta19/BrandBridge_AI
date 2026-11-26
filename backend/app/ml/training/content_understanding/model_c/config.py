"""One model-C training configuration (hashed into the run id)."""

import hashlib
import json
from dataclasses import asdict, dataclass, field

from app.ml.training.content_understanding.model_c import HEADS

LORA_TARGETS = ("query", "key", "value", "attention.output.dense")  # attention q, k, v, o (D80)


@dataclass(frozen=True)
class TrainConfig:
    variant: str = "C1"  # C1 LoRA | C2 top-k layers | C3 full fine-tune
    seed: int = 13
    heads: tuple[str, ...] = HEADS
    # optimisation
    lr_encoder: float = 2e-5  # C2 / C3 trainable encoder layers
    lr_lora: float = 2e-4  # C1 adapters
    lr_heads: float = 1e-3
    weight_decay: float = 0.01
    warmup_share: float = 0.06
    max_epochs: int = 5
    patience: int = 2
    batch_size: int = 64
    max_length: int = 256
    grad_clip: float = 1.0
    fp16: bool = True
    # architecture
    lora_rank: int = 8
    lora_alpha: int | None = None  # default 2 × rank
    lora_dropout: float = 0.1
    lora_targets: tuple[str, ...] = LORA_TARGETS
    unfreeze_top: int = 4
    use_structured: bool = False
    # loss
    label_smoothing: float = 0.05
    class_weight: str = "sqrt"  # sqrt inverse frequency | none
    weak_neg: float = 0.3
    multi_loss: str = "bce"  # bce | focal | asymmetric
    head_weighting: str = "equal"  # equal | uncertainty
    # data
    hashtag_dropout: float = 0.3
    train_fraction: float = 1.0
    notes: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.variant not in ("C1", "C2", "C3"):
            raise ValueError("variant must be C1, C2 or C3")
        if not set(self.heads) <= set(HEADS):
            raise ValueError("unknown head")
        if self.multi_loss not in ("bce", "focal", "asymmetric") or self.head_weighting not in (
            "equal",
            "uncertainty",
        ):
            raise ValueError("unknown loss option")

    @property
    def alpha(self) -> int:
        return self.lora_alpha or 2 * self.lora_rank

    def to_dict(self) -> dict:
        d = asdict(self)
        d["heads"], d["lora_targets"] = list(self.heads), list(self.lora_targets)
        return d

    def hash(self) -> str:
        return hashlib.sha256(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()[:8]

    @classmethod
    def from_dict(cls, d: dict) -> "TrainConfig":
        d = dict(d)
        d["heads"], d["lora_targets"] = tuple(d["heads"]), tuple(d["lora_targets"])
        return cls(**d)
