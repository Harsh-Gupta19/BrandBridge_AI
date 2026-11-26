"""Language (Phase 5): romanised-Hindi word list, extra features and the two language models.

Word list (D115): built from TRAIN only, on language-labelled posts marked hinglish or english;
per-post log-odds (hinglish vs english, +0.5 smoothing); a word is kept with log-odds >= 1, in at
least 20 posts and at least 10 train creators (keeps names and handles out). The committed list is
built from all of train; the ratio feature for train posts is cross-fitted (each creator fold uses
the list built from the other fold) so train rows never see a list built on themselves.

Models (all language-labelled posts; the script rules decide first where they are kept, D118):
  char_lr   char 1-4 TF-IDF of language_input + extras -> logistic regression
  e5_probe  frozen e5 vector of language_input + extras -> logistic regression
Extras: romanised-Hindi ratio, has_language_hashtag, script shares (Devanagari, Latin, other
Indic), no-letters flag; standardised with train mean / SD.
"""

import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import regex
import scipy.sparse as sp

from app.ml.training.content_understanding.experiments.data import Data, script_shares
from app.ml.training.content_understanding.experiments.phase5.calibrate import folds_of

WORD = regex.compile(r"[a-z]{2,}")
LEXICON = Path(__file__).resolve().parents[2] / "config" / "romanised_hindi_v1.json"
MIN_CREATORS, MIN_POSTS, MIN_LOG_ODDS = 10, 20, 1.0


def words(text: str) -> set[str]:
    return set(WORD.findall((text or "").lower()))


def build_lexicon(
    texts, labels, creators, *, min_creators=MIN_CREATORS, min_posts=MIN_POSTS
) -> dict[str, float]:
    posts = {"hinglish": defaultdict(int), "english": defaultdict(int)}
    who: dict[str, set] = defaultdict(set)
    totals = {"hinglish": 0, "english": 0}
    for t, y, c in zip(texts, labels, creators, strict=True):
        if y not in totals:
            continue
        totals[y] += 1
        for w in words(t):
            posts[y][w] += 1
            who[w].add(c)
    out = {}
    for w, cs in who.items():
        h, e = posts["hinglish"][w], posts["english"][w]
        if len(cs) < min_creators or h + e < min_posts:
            continue
        lo = np.log((h + 0.5) / (totals["hinglish"] + 0.5)) - np.log(
            (e + 0.5) / (totals["english"] + 0.5)
        )
        if lo >= MIN_LOG_ODDS:
            out[w] = round(float(lo), 3)
    return dict(sorted(out.items()))


def ratio(text: str, lexicon) -> float:
    toks = WORD.findall((text or "").lower())
    return sum(t in lexicon for t in toks) / len(toks) if toks else 0.0


def lexicon_ratio(data: Data) -> tuple[np.ndarray, dict[str, float]]:
    """Ratio feature for every post: train rows cross-fitted by creator fold, others from the
    full-train list. Returns (ratio, full-train list)."""
    f = data.frame
    lab = f.language.where(f.language_state == "labeled")
    tr = data.split("train")
    full = build_lexicon(f.language_input[tr], lab[tr], f.creator_pid[tr])
    out = np.array([ratio(t, full) for t in f.language_input.fillna("")])
    folds = folds_of(f.creator_pid)
    for k in (0, 1):
        src = tr & (folds != k)
        lex = build_lexicon(f.language_input[src], lab[src], f.creator_pid[src])
        rows = np.flatnonzero(tr & (folds == k))
        out[rows] = [ratio(t, lex) for t in f.language_input.iloc[rows].fillna("")]
    return out, full


def extras(data: Data, hindi_ratio: np.ndarray) -> np.ndarray:
    f = data.frame
    texts = f.language_input.fillna("")
    sh = np.array([script_shares(t) for t in texts])
    no_letters = np.array([not regex.search(r"\p{L}", t) for t in texts], dtype=float)
    E = np.column_stack(
        [hindi_ratio, f.has_language_hashtag.to_numpy(float), sh, no_letters]
    ).astype(np.float32)
    tr = data.split("train")
    return (E - E[tr].mean(0)) / (E[tr].std(0) + 1e-6)


def char_features(data: Data, E: np.ndarray, max_features: int = 300_000) -> sp.csr_matrix:
    from sklearn.feature_extraction.text import TfidfVectorizer

    texts = data.frame.language_input.fillna("").to_numpy()
    vec = TfidfVectorizer(
        analyzer="char_wb",
        ngram_range=(1, 4),
        min_df=3,
        sublinear_tf=True,
        max_features=max_features,
        dtype=np.float32,
    )
    vec.fit(texts[data.split("train")])
    return sp.hstack([vec.transform(texts), sp.csr_matrix(E)], format="csr", dtype=np.float32)


def e5_features(data: Data, E: np.ndarray) -> np.ndarray:
    return np.hstack([data.vectors["language_input"], E]).astype(np.float32)


def save_lexicon(lexicon: dict[str, float], path: Path = LEXICON) -> None:
    payload = {
        "version": "romanised_hindi_v1",
        "built_from": "train only; language-labelled hinglish vs english posts",
        "rule": f"log-odds >= {MIN_LOG_ODDS}, >= {MIN_POSTS} posts, >= {MIN_CREATORS} creators",
        "words": lexicon,
    }
    Path(path).write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n")
