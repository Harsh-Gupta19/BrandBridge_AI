"""Everything preprocess_v2 learns comes from TRAIN rows only (pure functions on frames).

- unigram_counts: Latin word counts for the hashtag segmenter;
- generic_candidates: hashtags spread evenly across categories (stoplist candidates for review);
- domain_stats: link domains with posts / creators / type;
- hashtag_prior: per-tag category distribution, smoothed, with creator-level cross-fitting so a
  train post's own creator never feeds its prior; validation posts use all of train.
"""

import hashlib
import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from typing import Any

import numpy as np
import regex

from app.ml.training.content_understanding.preprocess.text import HANDLE, HASHTAG, URL, normalise

LATIN_WORD = regex.compile(r"[a-z]+")


def unigram_counts(captions: Iterable[str], min_count: int) -> dict[str, int]:
    counts: Counter = Counter()
    for caption in captions:
        text = normalise(caption)
        for pattern in (URL, HASHTAG, HANDLE):
            text = pattern.sub(" ", text)
        counts.update(LATIN_WORD.findall(text.lower()))
    return {w: c for w, c in counts.items() if c >= min_count}


def normalised_entropy(counts: Counter, n_classes: int) -> float:
    total = sum(counts.values())
    if total == 0 or n_classes < 2:
        return 0.0
    h = -sum((c / total) * math.log(c / total) for c in counts.values() if c)
    return h / math.log(n_classes)


def generic_candidates(
    posts: Sequence[dict[str, Any]], categories: Sequence[str], cfg: dict[str, float]
) -> list[dict[str, Any]]:
    """posts: train rows with `content_tags`, `creator_pid`, `category` (None if not trained)."""
    n_posts, creators, dist = Counter(), defaultdict(set), defaultdict(Counter)
    for p in posts:
        for tag in set(p["content_tags"]):
            n_posts[tag] += 1
            creators[tag].add(p["creator_pid"])
            if p["category"] in categories:
                dist[tag][p["category"]] += 1
    out = []
    for tag, n in n_posts.items():
        ent = normalised_entropy(dist[tag], len(categories))
        if (
            n >= cfg["min_posts"]
            and len(creators[tag]) >= cfg["min_creators"]
            and ent >= cfg["min_normalised_entropy"]
        ):
            top = dict(dist[tag].most_common(3))
            out.append(
                {
                    "tag": tag,
                    "posts": n,
                    "creators": len(creators[tag]),
                    "normalised_entropy": round(ent, 3),
                    "top_categories": top,
                    "reviewed": False,
                    "generic": True,
                }
            )
    return sorted(out, key=lambda c: (-c["posts"], c["tag"]))


def domain_stats(posts: Sequence[dict[str, Any]], top: int = 200) -> list[dict[str, Any]]:
    """posts: train rows with `links` (domain, type, source) and `creator_pid`."""
    n, creators, kind = Counter(), defaultdict(set), {}
    for p in posts:
        for link in p["links"]:
            n[link["domain"]] += 1
            creators[link["domain"]].add(p["creator_pid"])
            kind[link["domain"]] = (link["type"], link["source"])
    return [
        {
            "domain": d,
            "links": c,
            "creators": len(creators[d]),
            "type": kind[d][0],
            "source": kind[d][1],
        }
        for d, c in n.most_common(top)
    ]


def creator_fold(creator_pid: str, folds: int) -> int:
    return int(hashlib.sha256(creator_pid.encode()).hexdigest(), 16) % folds


def _tag_tables(posts, categories, min_posts, strength, prior_vec):
    counts, n = defaultdict(lambda: np.zeros(len(categories))), Counter()
    index = {c: i for i, c in enumerate(categories)}
    for p in posts:
        if p["category"] not in index:
            continue
        for tag in set(p["content_tags"]):
            counts[tag][index[p["category"]]] += 1
            n[tag] += 1
    return {
        t: (counts[t] + strength * prior_vec) / (n[t] + strength)
        for t in counts
        if n[t] >= min_posts
    }


def _post_prior(tags, table, k):
    vecs = [table[t] for t in set(tags) if t in table]
    return (np.mean(vecs, axis=0) if vecs else np.zeros(k)), len(vecs)


def hashtag_prior(
    train: Sequence[dict[str, Any]],
    other: Sequence[dict[str, Any]],
    categories: Sequence[str],
    cfg: dict[str, float],
) -> tuple[dict[str, tuple[list[float], int]], dict[str, list[float]]]:
    """Per-post prior vectors: train cross-fitted by creator fold; `other` (validation) from all
    of train. Returns ({post_id: (vector, n_tags_used)}, full-train tag table)."""
    k = len(categories)
    index = {c: i for i, c in enumerate(categories)}
    base = np.zeros(k)
    for p in train:
        if p["category"] in index:
            base[index[p["category"]]] += 1
    base = base / base.sum() if base.sum() else np.full(k, 1 / k)
    folds = int(cfg["folds"])
    by_fold = defaultdict(list)
    for p in train:
        by_fold[creator_fold(p["creator_pid"], folds)].append(p)
    out = {}
    for f in range(folds):
        fit = [p for g, ps in by_fold.items() if g != f for p in ps]
        table = _tag_tables(fit, categories, cfg["min_posts"], cfg["smoothing_strength"], base)
        for p in by_fold[f]:
            vec, used = _post_prior(p["content_tags"], table, k)
            out[p["post_id"]] = ([round(float(x), 6) for x in vec], used)
    full = _tag_tables(train, categories, cfg["min_posts"], cfg["smoothing_strength"], base)
    for p in other:
        vec, used = _post_prior(p["content_tags"], full, k)
        out[p["post_id"]] = ([round(float(x), 6) for x in vec], used)
    return out, {t: [round(float(x), 6) for x in v] for t, v in full.items()}


def language_hashtags(
    posts: Sequence[dict[str, Any]], names: Sequence[str], min_posts: int, min_creators: int
) -> list[dict[str, Any]]:
    """Train hashtags that name a language (equal to, or starting / ending with, a language name,
    e.g. hindi, hindishorts, tamilsong), seen in >= min_posts posts from >= min_creators creators.
    posts: train rows with `tags` (all classes) and `creator_pid`."""
    n, creators = Counter(), defaultdict(set)
    for p in posts:
        for tag in set(p["tags"]):
            if any(tag == x or tag.startswith(x) or tag.endswith(x) for x in names):
                n[tag] += 1
                creators[tag].add(p["creator_pid"])
    return [
        {"tag": t, "posts": c, "creators": len(creators[t])}
        for t, c in sorted(n.items(), key=lambda kv: (-kv[1], kv[0]))
        if c >= min_posts and len(creators[t]) >= min_creators
    ]
