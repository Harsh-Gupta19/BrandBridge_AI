"""Hashtag segmentation: camelCase/digit boundaries, then Viterbi over train unigram counts.

Counts come from TRAIN captions only (learn.unigram_counts), so romanised Hindi words seen in
Hinglish captions segment too. Non-Latin tags (e.g. Devanagari) are kept whole. A split is used
only when every piece is a known train word and the split beats keeping the part whole by
`split_margin` (log-probability).
"""

import math
from collections.abc import Mapping

import regex

BOUNDARY = regex.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])|_+")
LATIN = regex.compile(r"[a-z]+")


class Segmenter:
    def __init__(self, counts: Mapping[str, int], cfg: Mapping[str, float]) -> None:
        vocab = {
            w: c for w, c in counts.items() if c >= cfg["min_count"] and (len(w) > 1 or w in "ai")
        }
        total = sum(vocab.values()) or 1
        self.logp = {w: math.log(c / total) for w, c in vocab.items()}
        self.floor = math.log(1 / total)
        self.penalty = cfg["unknown_penalty_per_char"]
        self.max_len = int(cfg["max_word_length"])
        self.min_tag = int(cfg["min_tag_length"])
        self.margin = cfg["split_margin"]

    def _score(self, word: str) -> float:
        return self.logp.get(word, self.floor - self.penalty * len(word))

    def _viterbi(self, s: str) -> tuple[float, list[str]]:
        best = [0.0] + [-math.inf] * len(s)
        back = [0] * (len(s) + 1)
        for i in range(1, len(s) + 1):
            for j in range(max(0, i - self.max_len), i):
                score = best[j] + self._score(s[j:i])
                if score > best[i]:
                    best[i], back[i] = score, j
        words, i = [], len(s)
        while i > 0:
            words.append(s[back[i] : i])
            i = back[i]
        return best[-1], words[::-1]

    def split_part(self, part: str) -> list[str]:
        low = part.lower()
        if len(low) < self.min_tag or not LATIN.fullmatch(low) or low in self.logp:
            return [low]
        whole = self._score(low)
        score, words = self._viterbi(low)
        known = all(w in self.logp for w in words)
        return words if known and score > whole + self.margin else [low]

    def segment(self, tag: str) -> str:
        """`#streetFoodIndia` / `streetfoodindia` -> 'street food india'."""
        parts = [p for p in BOUNDARY.split(tag.lstrip("#")) if p]
        return " ".join(w for p in parts for w in self.split_part(p))
