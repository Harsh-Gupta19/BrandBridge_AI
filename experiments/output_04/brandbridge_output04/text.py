"""Unicode tokenisation, whole hashtags, shared preprocessing and global phrases."""

import unicodedata
from collections import Counter

import regex

from experiments.output_01.portable.brandbridge_output01.preprocessing import (
    HANDLE,
    remove_emoji,
)


def tokens(row, stopwords):
    # Shared body has already removed trailing hashtag blocks/reach logic. Remove
    # handles/placeholders, then add whole merged hashtags without splitting them.
    body = HANDLE.sub(" ", regex.sub(r"(?i)\[URL\]", " ", row["body"]))
    body = remove_emoji(body)
    words = regex.findall(r"\w+", unicodedata.normalize("NFC", body).casefold())
    # regex's Unicode \w includes Indic combining marks (stdlib re would split them).
    words = [w for w in words if regex.search(r"\p{L}", w)]
    tags = [t.lstrip("#").casefold() for t in row["hashtags"]]
    return [w for w in words + tags if w not in stopwords]


def phrases(words, max_n=3):
    return {
        " ".join(words[i : i + n])
        for n in range(1, max_n + 1)
        for i in range(len(words) - n + 1)
    }


def phrase_vocabulary(token_rows, min_df=3):
    count = Counter()
    for words in token_rows:
        count.update(phrases(words))
    return {word: n for word, n in sorted(count.items()) if n >= min_df}


def topic_candidates(token_rows, vocabulary, cap=300):
    count = Counter()
    for words in token_rows:
        count.update(phrases(words))
    return sorted(
        [p for p, n in count.items() if n >= 3 and p in vocabulary],
        key=lambda p: (-count[p], p),
    )[:cap]
