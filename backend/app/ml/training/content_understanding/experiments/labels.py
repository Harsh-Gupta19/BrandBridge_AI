"""Per-dimension label spaces, gold labels and evaluation masks (field_state_v1 + protocol).

- Head classes: category 14 (`unclear` is the gate, not a class), intent 6 (`unclear` left out
  of training and scoring; used for abstain in Phase 5), the rest as in the taxonomy.
- A post is trained / scored on a dimension only when its state is `labeled` (and its label is
  a head class). Tags and formats: only posts with at least one tag (format).
- Headline metrics use measurable labels from support_policy_v1.json; the rest are low support.
"""

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.taxonomy import GATE_CATEGORY, term_ids

SUPPORT_FILE = (
    Path(__file__).resolve().parents[6] / "docs/ml/content-understanding/support_policy_v1.json"
)
KIND = {
    "category": "category",
    "subcategory": "subcategory",
    "subject_tags": "subject_tag",
    "editorial_format": "editorial_format",
    "intent": "intent",
    "commercial_intent": "commercial_intent",
    "language": "language",
}
MULTI = {"subject_tags", "editorial_format"}
DIMENSIONS = tuple(KIND)
PRIMARY = {
    "category": "macro_f1",
    "subcategory": "macro_f1",
    "subject_tags": "macro_f1",
    "editorial_format": "micro_f1",
    "intent": "macro_f1",
    "commercial_intent": "macro_f1",
    "language": "macro_f1",
}
MAX_LABELS = {"editorial_format": 2}


@lru_cache(maxsize=1)
def support() -> dict:
    return json.loads(SUPPORT_FILE.read_text())["dimensions"]


@dataclass(frozen=True)
class DimSpec:
    name: str
    labels: tuple[str, ...]
    measurable: tuple[bool, ...]

    @property
    def multi(self) -> bool:
        return self.name in MULTI

    @property
    def index(self) -> dict[str, int]:
        return {x: i for i, x in enumerate(self.labels)}

    def mask(self, frame: pd.DataFrame) -> np.ndarray:
        """Posts this dimension is trained / scored on."""
        ok = (frame[f"{self.name}_state"] == "labeled").to_numpy()
        if not self.multi:
            ok &= frame[self.name].isin(self.labels).to_numpy()
        else:
            ok &= frame[self.name].map(lambda v: v is not None and len(v) > 0).to_numpy()
        return ok

    def gold(self, frame: pd.DataFrame) -> np.ndarray:
        """Single: label index (-1 if none). Multi: bool matrix (n, L)."""
        idx = self.index
        if not self.multi:
            return frame[self.name].map(lambda v: idx.get(v, -1)).to_numpy(dtype=np.int64)
        out = np.zeros((len(frame), len(self.labels)), dtype=bool)
        for i, vals in enumerate(frame[self.name]):
            for v in vals if vals is not None else []:
                if v in idx:
                    out[i, idx[v]] = True
        return out


def spec(name: str) -> DimSpec:
    labels = [
        x
        for x in term_ids(KIND[name])
        if not (name in ("category", "intent") and x == GATE_CATEGORY)
    ]
    sup = support()[name]
    return DimSpec(
        name,
        tuple(labels),
        tuple(bool(sup[x]["trainable"] and sup[x]["measurable"]) for x in labels),
    )
