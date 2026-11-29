"""The hashtag category prior of a post (preprocess_v2, ported unchanged): the mean of the
train-learned per-tag category distributions of its content hashtags."""

import numpy as np


def post_prior(tags, table, k):
    vecs = [table[t] for t in set(tags) if t in table]
    return (np.mean(vecs, axis=0) if vecs else np.zeros(k)), len(vecs)
