"""One frame for experiments: dataset_v1 (train + validation) + preprocess_v2 features + prior.

The sealed test file is never read (load_dataset without allow_test). Vectors, when asked for,
are aligned to the frame by post_id. `holdout` marks the 10% creator slice of train used only
for early stopping (D68); validation is for tuning and selection.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import regex

from app.ml.training.content_understanding.dataset_io import load_dataset
from app.ml.training.content_understanding.preprocess.run import FEATURES_FILE

FEATURE_COLUMNS = [
    "post_id",
    "model_input_256",
    "language_input",
    "n_hashtags",
    "n_hashtags_disclosure",
    "n_hashtags_generic",
    "n_hashtags_content",
    "has_language_hashtag",
    "mention_count",
    "n_links",
    "n_links_marketplace",
    "n_links_affiliate",
    "n_links_social",
    "n_links_video",
    "n_links_payment_booking",
    "n_links_course_shop",
    "n_links_news_blog",
    "n_links_shortener",
    "n_links_other",
    "affiliate_flag",
    "disclosure_present",
    "coupon_present",
    "body_tokens",
    "chars_body",
    "truncated_256",
    "gate_unclear",
    "body_clean",
]
HOLDOUT_SHARE = 0.10
SCRIPTS = {
    "devanagari": r"\p{Devanagari}",
    "latin": r"\p{Latin}",
    "other_indic": r"[\p{Bengali}\p{Gurmukhi}\p{Gujarati}\p{Oriya}\p{Tamil}\p{Telugu}\p{Kannada}\p{Malayalam}]",
}
_SCRIPT_RE = {k: regex.compile(v) for k, v in SCRIPTS.items()}
_LETTER = regex.compile(r"\p{L}")


def in_holdout(creator_pid: str) -> bool:
    return (
        int(hashlib.sha256(("holdout:" + creator_pid).encode()).hexdigest(), 16) % 100
        < HOLDOUT_SHARE * 100
    )


def script_shares(text: str) -> tuple[float, float, float]:
    letters = len(_LETTER.findall(text)) or 1
    return tuple(len(_SCRIPT_RE[k].findall(text)) / letters for k in SCRIPTS)


@dataclass
class Data:
    frame: pd.DataFrame
    prior: np.ndarray  # (n, 14) hashtag prior (train cross-fitted, validation from all train)
    vectors: dict[str, np.ndarray]  # kind -> (n, 384) float32, rows aligned with frame

    def split(self, name: str) -> np.ndarray:
        return (self.frame.split == name).to_numpy()

    @property
    def train(self) -> np.ndarray:
        return self.split("train") & ~self.frame.holdout.to_numpy()

    @property
    def holdout(self) -> np.ndarray:
        return self.split("train") & self.frame.holdout.to_numpy()

    @property
    def validation(self) -> np.ndarray:
        return self.split("validation")


def load(dataset_dir: Path, features_dir: Path, vectors_dir: Path | None = None) -> Data:
    ds = load_dataset(Path(dataset_dir))  # train + validation only
    feats = pd.read_parquet(Path(features_dir) / FEATURES_FILE, columns=FEATURE_COLUMNS)
    frame = ds.merge(feats, on="post_id", how="inner", validate="one_to_one")
    if len(frame) != len(ds):
        raise ValueError("features do not cover the dataset")
    frame = frame.sort_values("post_id").reset_index(drop=True)
    frame["holdout"] = frame.creator_pid.map(in_holdout) & (frame.split == "train")
    shares = np.array([script_shares(t) for t in frame.body_clean])
    for i, k in enumerate(SCRIPTS):
        frame[f"script_{k}"] = shares[:, i]
    pr = pd.read_parquet(Path(features_dir) / "artifacts" / "hashtag_prior_v1.parquet").set_index(
        "post_id"
    )
    prior = np.stack(pr.loc[frame.post_id, "prior"].to_numpy()).astype(np.float32)
    vectors = {}
    if vectors_dir is not None:
        idx = pd.read_parquet(Path(vectors_dir) / "index.parquet")
        pos = pd.Series(np.arange(len(idx)), index=idx.post_id)[frame.post_id].to_numpy()
        for kind in ("model_input", "language_input"):
            vectors[kind] = np.load(Path(vectors_dir) / f"{kind}.npy")[pos].astype(np.float32)
    return Data(frame=frame, prior=prior, vectors=vectors)


STRUCTURED = [
    "n_hashtags",
    "n_hashtags_disclosure",
    "n_hashtags_generic",
    "n_hashtags_content",
    "mention_count",
    "n_links",
    "n_links_marketplace",
    "n_links_affiliate",
    "n_links_social",
    "n_links_video",
    "n_links_payment_booking",
    "n_links_course_shop",
    "n_links_news_blog",
    "n_links_shortener",
    "n_links_other",
    "affiliate_flag",
    "disclosure_present",
    "coupon_present",
    "body_tokens",
    "chars_body",
    "script_devanagari",
    "script_latin",
    "script_other_indic",
]


def structured(data: Data, dimension: str) -> np.ndarray:
    """A's structured features: counts log-scaled, flags, script shares, hashtag prior (14);
    `has_language_hashtag` only for the language dimension (feature for the language model only)."""
    f = data.frame
    cols = []
    for c in STRUCTURED:
        x = f[c].to_numpy(dtype=np.float32)
        cols.append(np.log1p(x) if c.startswith(("n_", "mention", "body_tokens", "chars")) else x)
    if dimension == "language":
        cols.append(f.has_language_hashtag.to_numpy(dtype=np.float32))
    return np.hstack([np.column_stack(cols), data.prior]).astype(np.float32)
