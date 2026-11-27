"""One model-C training configuration (hashed into the run id)."""

import hashlib
import json
from dataclasses import asdict, dataclass, field

from app.ml.training.content_understanding.model_c import HEADS

LORA_TARGETS = ("query", "key", "value", "attention.output.dense")  # attention q, k, v, o (D80)
INPUT_VARIANTS = ("default", "tags_off", "boilerplate_off", "len512")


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
    use_structured: bool = False  # A's structured features before every head
    # A's structured features before these heads only; the encoder stays text-only (D109)
    structured_heads: tuple[str, ...] = ()
    # loss
    label_smoothing: float = 0.05
    class_weight: str = "sqrt"  # sqrt inverse frequency | none
    weak_neg: float = 0.3
    multi_loss: str = "bce"  # bce | focal | asymmetric
    head_weighting: str = "equal"  # equal | uncertainty
    # data
    hashtag_dropout: float = 0.3
    train_fraction: float = 1.0
    # Phase 6 input ablation confirmed on C (D140): default | tags_off | boilerplate_off | len512
    input_variant: str = "default"
    # Phase 8 (D157): labels hidden from the training targets (C-p8 run); empty = none
    hidden_labels: tuple[str, ...] = ()
    notes: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.variant not in ("C1", "C2", "C3"):
            raise ValueError("variant must be C1, C2 or C3")
        if not set(self.heads) <= set(HEADS):
            raise ValueError("unknown head")
        if not set(self.structured_heads) <= set(self.heads):
            raise ValueError("structured_heads must be heads of the model")
        if self.input_variant not in INPUT_VARIANTS:
            raise ValueError(f"unknown input_variant {self.input_variant!r}")
        if self.use_structured and self.structured_heads:
            raise ValueError("use_structured already feeds every head")
        if self.multi_loss not in ("bce", "focal", "asymmetric") or self.head_weighting not in (
            "equal",
            "uncertainty",
        ):
            raise ValueError("unknown loss option")

    def structured_for(self, head: str) -> bool:
        return self.use_structured or head in self.structured_heads

    @property
    def wants_structured(self) -> bool:
        return self.use_structured or bool(self.structured_heads)

    @property
    def alpha(self) -> int:
        return self.lora_alpha or 2 * self.lora_rank

    def to_dict(self) -> dict:
        d = asdict(self)
        d["heads"], d["lora_targets"] = list(self.heads), list(self.lora_targets)
        if self.structured_heads:
            d["structured_heads"] = list(self.structured_heads)
        else:  # absent when unused: text-only configs keep the hashes (run ids) they had before
            del d["structured_heads"]
        if d["input_variant"] == "default":  # absent by default: hashes unchanged
            del d["input_variant"]
        if d["hidden_labels"]:
            d["hidden_labels"] = list(d["hidden_labels"])
        else:  # absent by default: hashes unchanged
            del d["hidden_labels"]
        return d

    def hash(self) -> str:
        return hashlib.sha256(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()[:8]

    @classmethod
    def from_dict(cls, d: dict) -> "TrainConfig":
        d = dict(d)
        d["heads"], d["lora_targets"] = tuple(d["heads"]), tuple(d["lora_targets"])
        d["structured_heads"] = tuple(d.get("structured_heads", ()))
        d.setdefault("input_variant", "default")
        d["hidden_labels"] = tuple(d.get("hidden_labels", ()))
        return cls(**d)
