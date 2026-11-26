"""Model-C data: per-head targets and masks, token cache, length-bucketed batches, hashtag dropout.

- Targets come from the Phase 3 label specs (field_state_v1 masks, head classes). Single-label
  heads: index or -1 (masked). Tags / format: 0/1 matrix + row mask (posts with ≥ 1 label).
- Inputs: validation always uses `model_input_256` unchanged. In training, each content tag of
  the Tags section is dropped with p = hashtag_dropout, decided by sha256(seed, epoch, post, j)
  (deterministic, resume-safe); a post that loses tags is re-rendered with the frozen
  preprocess_v2 `build_input` and the pinned tokenizer, so budgets stay exact.
- Batches: indices shuffled by (seed, epoch), sorted by length within chunks of 50 batches,
  batch order shuffled again (length bucketing, deterministic).
"""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from app.ml.training.content_understanding.experiments.data import Data
from app.ml.training.content_understanding.experiments.labels import spec
from app.ml.training.content_understanding.model_c import HEADS
from app.ml.training.content_understanding.preprocess.run import FEATURES_FILE

RENDER_COLUMNS = ["post_id", "body_clean", "tags_section", "links_section", "model_input_256"]


@dataclass
class Targets:
    single: dict[str, np.ndarray]  # head -> (n,) int64, -1 = masked
    multi: dict[str, np.ndarray]  # head -> (n, L) float32
    multi_mask: dict[str, np.ndarray]  # head -> (n,) bool
    category_gold: np.ndarray  # (n,) category index (-1 if none): restricts subcategory training
    weights: np.ndarray  # (n,) 1/n prose weights


def targets(data: Data, heads=HEADS) -> Targets:
    f = data.frame
    single, multi, mmask = {}, {}, {}
    for h in heads:
        s = spec(h)
        m = s.mask(f)
        g = s.gold(f)
        if s.multi:
            multi[h] = g.astype(np.float32)
            mmask[h] = m
        else:
            single[h] = np.where(m, g, -1).astype(np.int64)
    cat = spec("category")
    cg = cat.gold(f)
    return Targets(
        single,
        multi,
        mmask,
        np.where(cat.mask(f), cg, -1).astype(np.int64),
        f.sample_weight.to_numpy(dtype=np.float32),
    )


def class_weights(y: np.ndarray, w: np.ndarray, n_classes: int, mode: str) -> np.ndarray:
    """√-inverse-frequency (weighted counts over labelled train rows), mean 1 over those rows."""
    if mode == "none":
        return np.ones(n_classes, dtype=np.float32)
    ok = y >= 0
    counts = np.bincount(y[ok], weights=w[ok], minlength=n_classes)
    cw = 1.0 / np.sqrt(np.maximum(counts, 1e-6))
    cw /= np.average(cw[y[ok]], weights=w[ok])
    return cw.astype(np.float32)


# ---------- texts and tokens ----------


def render_frame(features_dir: Path, post_ids: pd.Series) -> pd.DataFrame:
    f = pd.read_parquet(Path(features_dir) / FEATURES_FILE, columns=RENDER_COLUMNS).set_index(
        "post_id"
    )
    return f.loc[post_ids].reset_index()


def dropped_tags(tags: list[str], seed: int, epoch: int, post_id: str, p: float) -> list[str]:
    keep = []
    for j, t in enumerate(tags):
        u = (
            int(hashlib.sha256(f"{seed}:{epoch}:{post_id}:{j}".encode()).hexdigest()[:8], 16)
            / 0xFFFFFFFF
        )
        if u >= p:
            keep.append(t)
    return keep


class Renderer:
    """Re-renders a post with fewer tags exactly as preprocess_v2 would (frozen code)."""

    def __init__(self, encoder_dir: Path):
        from app.ml.training.content_understanding.preprocess import CONFIG_FILE
        from app.ml.training.content_understanding.preprocess.tokenizer import PinnedTokenizer

        self.cfg = json.loads(CONFIG_FILE.read_text())
        self.tok = PinnedTokenizer(Path(encoder_dir))

    def text(self, body: str, tags: list[str], links: list[str], max_length: int) -> str:
        from app.ml.training.content_understanding.preprocess import build_input

        return build_input.build(body, tags, links, self.tok, max_length, self.cfg)["text"]


class TokenCache:
    """input_ids for the unchanged model_input_256 of every row (concatenated + offsets)."""

    def __init__(self, ids: np.ndarray, offsets: np.ndarray):
        self.ids, self.offsets = ids, offsets

    def __getitem__(self, i: int) -> np.ndarray:
        return self.ids[self.offsets[i] : self.offsets[i + 1]]

    def lengths(self) -> np.ndarray:
        return np.diff(self.offsets)

    @classmethod
    def build(cls, hf_tokenizer, texts: list[str], max_length: int) -> "TokenCache":
        enc = hf_tokenizer(texts, truncation=True, max_length=max_length, add_special_tokens=True)[
            "input_ids"
        ]
        lengths = np.array([len(x) for x in enc], dtype=np.int64)
        offsets = np.concatenate([[0], np.cumsum(lengths)])
        return cls(np.concatenate([np.asarray(x, dtype=np.int32) for x in enc]), offsets)

    def save(self, path: Path, key: str) -> None:
        np.savez(path, ids=self.ids, offsets=self.offsets, key=np.array(key))

    @classmethod
    def load(cls, path: Path, key: str) -> "TokenCache | None":
        if not Path(path).exists():
            return None
        z = np.load(path)
        return cls(z["ids"], z["offsets"]) if str(z["key"]) == key else None


# ---------- batching ----------


def batches(
    indices: np.ndarray, lengths: np.ndarray, batch_size: int, seed: int, epoch: int
) -> list[np.ndarray]:
    rng = np.random.default_rng([seed, epoch])
    order = rng.permutation(indices)
    chunk = batch_size * 50
    out = []
    for start in range(0, len(order), chunk):
        part = order[start : start + chunk]
        part = part[np.argsort(lengths[part], kind="stable")]
        out += [part[i : i + batch_size] for i in range(0, len(part), batch_size)]
    return [out[i] for i in rng.permutation(len(out))]


def pad(seqs: list[np.ndarray], pad_id: int) -> tuple[np.ndarray, np.ndarray]:
    n = max(len(s) for s in seqs)
    ids = np.full((len(seqs), n), pad_id, dtype=np.int64)
    mask = np.zeros((len(seqs), n), dtype=np.int64)
    for i, s in enumerate(seqs):
        ids[i, : len(s)] = s
        mask[i, : len(s)] = 1
    return ids, mask
