"""Which languages a creator works in, read from their posts (Build Manual F5 metadata).

Two signals, kept apart because they disagree often (half the videos spoken in Hindi carry a
Latin-script caption):

- **spoken**: the platform's own tag for the audio language (YouTube ``default_audio_language``),
  normalised (``en-IN`` -> ``en``; ``zxx`` = no linguistic content, ignored).
- **caption**: detected from the caption text. Script decides deterministically for the Indic
  languages (Devanagari, Bengali, Gurmukhi, Gujarati, Tamil, Telugu, Kannada, Malayalam); Latin
  text is ``hi-Latn`` (romanised Hindi, "bahut tasty tha yaar") when it carries enough Hindi
  function words, else ``en`` unless an optional fastText model says otherwise. fastText also
  splits Devanagari into Hindi / Marathi / Nepali when it is available.

``language_profile`` turns a creator's posts into shares per language plus one dominant
language, stored in ``creator_representations.topic_metadata`` by the representation service.
Nothing here writes to ``creator_content_items``: that table belongs to the adapters.

Deterministic first, model second (AGENTS.md rule 14). fastText is optional
(``requirements-ml.txt``); without it the script rules alone run, which is enough for the
Indic scripts and for Hinglish.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

logger = logging.getLogger(__name__)

LANGUAGE_ID_VERSION = "lid-v2"  # v2: spoken languages counted over all posts, not the newest
UNKNOWN = "und"  # ISO 639-2 "undetermined"
NO_LINGUISTIC_CONTENT = "zxx"  # YouTube's tag for music, ambient sound, etc.
HINGLISH = "hi-Latn"

# Unicode blocks -> language. A caption's script is the strongest evidence we have.
_SCRIPTS: list[tuple[str, re.Pattern[str]]] = [
    ("bn", re.compile(r"[ঀ-৿]")),
    ("pa", re.compile(r"[਀-੿]")),
    ("gu", re.compile(r"[઀-૿]")),
    ("ta", re.compile(r"[஀-௿]")),
    ("te", re.compile(r"[ఀ-౿]")),
    ("kn", re.compile(r"[ಀ-೿]")),
    ("ml", re.compile(r"[ഀ-ൿ]")),
    ("hi", re.compile(r"[ऀ-ॿ]")),  # Devanagari: hi, or mr / ne via fastText
    ("ur", re.compile(r"[؀-ۿ]")),  # Arabic script: treated as Urdu for this market
]
_DEVANAGARI_LANGUAGES = {"hi", "mr", "ne"}
_LATIN_WORD = re.compile(r"[A-Za-z']+")

# Romanised Hindi function words that rarely occur in English text. Deliberately leaves out
# words that are also English ("the", "to", "me", "par", "so", "main").
_HINGLISH_WORDS = frozenset(
    """
    hai hain nahi nahin kya kyu kyun kyunki aur bhi yaar yar ke ki ka ko mein se tha thi
    hoga hogi karo kar karna karte karta bhai bahut bohot sab kuch kaise kab kaha kahan abhi
    aaj kal acha accha achha theek thik matlab wala wale wali apna apni apne tum tumhara
    tumhari aap aapka aapki hum humara hamara mera meri mere tera teri tere iska uska jab tab
    phir fir lekin agar toh bas bilkul zaroor jaldi dekho dekhte batao bataye pata chahiye
    pyaar dil dost zindagi shukriya dhanyavad namaste haan mat sabse sirf wahi yahi woh yeh
    kuchh bana banao banaye khana khao piyo kya-kya bhot mast jugaad paisa vasool
    """.split()
)
_HINGLISH_MIN_WORDS = 2
_HINGLISH_MIN_SHARE = 0.12


class LanguageModel(Protocol):
    """What we need from fastText (or a fake): the best language for a Latin / Devanagari text."""

    def predict(self, text: str) -> tuple[str, float]: ...


@dataclass(frozen=True)
class Detection:
    language: str  # 'hi', 'en', 'hi-Latn', 'bn', ... or 'und'
    confidence: float
    method: str  # 'script' | 'hinglish' | 'fasttext' | 'latin-default' | 'none'


def normalise_tag(value: str | None) -> str | None:
    """'en-IN' -> 'en', 'zh-Hans' -> 'zh'; keeps 'hi-Latn'; None / '' / 'zxx' -> None."""
    if not value:
        return None
    tag = value.strip()
    if not tag or tag.lower() == NO_LINGUISTIC_CONTENT:
        return None
    if tag.lower() == HINGLISH.lower():
        return HINGLISH
    return tag.split("-", 1)[0].lower()


def script_language(text: str) -> str | None:
    """The language of the script most used in ``text``, or None for Latin / no letters."""
    counts = {lang: len(pattern.findall(text)) for lang, pattern in _SCRIPTS}
    best = max(counts, key=counts.get)  # type: ignore[arg-type]
    return best if counts[best] >= 2 else None


def hinglish_share(text: str) -> tuple[int, float]:
    """(hindi words, their share of the Latin words): the romanised-Hindi evidence."""
    words = [w.lower() for w in _LATIN_WORD.findall(text)]
    if not words:
        return 0, 0.0
    hits = sum(1 for w in words if w in _HINGLISH_WORDS)
    return hits, hits / len(words)


def detect(text: str | None, model: LanguageModel | None = None) -> Detection:
    """The language of one caption; see the module docstring for the order of evidence."""
    text = (text or "").strip()
    if not text:
        return Detection(UNKNOWN, 0.0, "none")
    by_script = script_language(text)
    if by_script is not None:
        if by_script == "hi" and model is not None:
            language, confidence = model.predict(text)
            if language in _DEVANAGARI_LANGUAGES:
                return Detection(language, confidence, "fasttext")
        return Detection(by_script, 0.95, "script")
    hits, share = hinglish_share(text)
    if hits >= _HINGLISH_MIN_WORDS and share >= _HINGLISH_MIN_SHARE:
        return Detection(HINGLISH, min(0.6 + share, 0.95), "hinglish")
    if not _LATIN_WORD.search(text):
        return Detection(UNKNOWN, 0.0, "none")
    if model is not None:
        language, confidence = model.predict(text)
        if language and confidence >= 0.5:
            return Detection(language, confidence, "fasttext")
    return Detection("en", 0.5, "latin-default")


# ---- the creator-level profile --------------------------------------------------------------


@dataclass(frozen=True)
class PostLanguageFacts:
    """The bits of one post the profile reads (a plain dataclass: no ORM in the maths)."""

    caption: str | None
    audio_language: str | None = None  # provider tag, e.g. YouTube default_audio_language
    caption_language: str | None = None  # provider tag, e.g. seeded metrics_json.caption_language


def post_facts(item: Any) -> PostLanguageFacts:
    """From a creator_content_items row (or anything with .caption and .metrics_json)."""
    metrics = getattr(item, "metrics_json", None) or {}
    return PostLanguageFacts(
        caption=getattr(item, "caption", None),
        audio_language=metrics.get("default_audio_language"),
        caption_language=metrics.get("caption_language"),
    )


def _shares(counter: Counter[str]) -> dict[str, float]:
    total = sum(counter.values())
    if not total:
        return {}
    return {
        lang: round(n / total, 3)
        for lang, n in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    }


def language_profile(
    posts: Iterable[PostLanguageFacts],
    model: LanguageModel | None = None,
    *,
    audio_tag_counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Shares per language for what the creator speaks and what they write, plus one answer.

    ``audio_tag_counts`` (platform tag -> posts, over ALL the creator's posts) is the spoken
    signal when given; otherwise the tags on ``posts`` are counted. The written signal always
    comes from ``posts`` (the newest ones), since detection reads every caption.
    ``dominant_language`` prefers the spoken signal (the platform's tag, consistent per creator)
    and falls back to the written one. Stored as-is in topic_metadata.
    """
    spoken: Counter[str] = Counter()
    written: Counter[str] = Counter()
    if audio_tag_counts is not None:
        for raw, count in audio_tag_counts.items():
            audio = normalise_tag(raw)
            if audio:
                spoken[audio] += int(count)
    posts_seen = 0
    for post in posts:
        posts_seen += 1
        if audio_tag_counts is None:
            audio = normalise_tag(post.audio_language)
            if audio:
                spoken[audio] += 1
        tagged = normalise_tag(post.caption_language)
        if tagged:
            written[tagged] += 1
            continue
        found = detect(post.caption, model)
        if found.language != UNKNOWN:
            written[found.language] += 1
    spoken_shares, written_shares = _shares(spoken), _shares(written)
    dominant = next(iter(spoken_shares), None) or next(iter(written_shares), None)
    return {
        "spoken_languages": spoken_shares,
        "caption_languages": written_shares,
        "dominant_language": dominant,
        "language_posts": posts_seen,
        "language_id_version": LANGUAGE_ID_VERSION,
    }


# ---- optional fastText ----------------------------------------------------------------------

FASTTEXT_MODEL_URL = "https://dl.fbaipublicfiles.com/fasttext/supervised-models/lid.176.ftz"


class FastTextModel:
    """fastText lid.176 (176 languages, ~1 MB compressed). Optional dependency."""

    def __init__(self, path: Path) -> None:
        try:
            import fasttext  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise RuntimeError("fasttext is not installed (requirements-ml.txt)") from exc
        self._model = fasttext.load_model(str(path))

    def predict(self, text: str) -> tuple[str, float]:
        # The underlying predictor, not ``Model.predict``: fastText 0.9.2 wraps the scores in
        # ``np.array(..., copy=False)``, which NumPy 2 rejects. Returns [(score, label), ...].
        line = text.replace("\n", " ").strip() + "\n"
        predictions = self._model.f.predict(line, 1, 0.0, "strict")
        if not predictions:
            return UNKNOWN, 0.0
        score, label = predictions[0]
        return label.replace("__label__", ""), float(score)


def load_fasttext(cache_dir: Path) -> LanguageModel | None:
    """The lid.176 model from ``cache_dir`` (downloaded once), or None when unavailable."""
    path = cache_dir / "fasttext" / "lid.176.ftz"
    try:
        if not path.exists():
            import urllib.request

            path.parent.mkdir(parents=True, exist_ok=True)
            logger.info("Downloading fastText lid.176 to %s", path)
            urllib.request.urlretrieve(FASTTEXT_MODEL_URL, path)  # noqa: S310 - fixed https URL
        return FastTextModel(path)
    except Exception as exc:  # pragma: no cover - network / platform specific
        logger.warning("fastText unavailable (%s); script rules only", exc)
        return None


def detect_many(texts: Sequence[str | None], model: LanguageModel | None = None) -> list[Detection]:
    return [detect(t, model) for t in texts]
