"""Language-only text and Unicode script evidence; Output01 itself is unchanged."""

from __future__ import annotations

import unicodedata

import regex

from experiments.output_01.portable.brandbridge_output01.preprocessing import (
    HANDLE,
    HASHTAG,
    URL,
    prepare,
    remove_emoji,
)


def lang_text(caption):
    """Remove complete spans before their boundaries are lost; no transliteration."""
    text = unicodedata.normalize("NFC", caption or "")
    # Remove URL first: hashtag fragments/mentions inside a URL are not natural words.
    text = URL.sub(" ", text)
    text = HASHTAG.sub(" ", text)
    text = HANDLE.sub(" ", text)
    text = regex.sub(r"(?i)\[URL\]", " ", text)
    text = remove_emoji(text)
    text = regex.sub(r"\p{N}+", " ", text)
    return " ".join(text.split())


def script_evidence(text, config):
    """Count each base letter and its following marks, until a non-mark interrupts.

    Unsupported bases and their marks remain in the denominator. Ties follow
    lexicographic script name order. Combined other_indic overlaps its components.
    """
    counts = dict.fromkeys(config["script_ranges"], 0)
    counts["unrecognised"] = 0
    base = None
    for char in text:
        category = unicodedata.category(char)
        if category.startswith("L"):
            point = ord(char)
            base = next(
                (
                    k
                    for k, ranges in config["script_ranges"].items()
                    if any(a <= point <= b for a, b in ranges)
                ),
                "unrecognised",
            )
            counts[base] += 1
        elif category.startswith("M") and base is not None:
            counts[base] += 1
        else:
            base = None
    total = sum(counts.values())
    shares = {k: v / total if total else 0.0 for k, v in counts.items()}
    shares["other_indic"] = sum(shares[k] for k in config["other_indic"])
    script = "None"
    if total:
        script = next(
            (
                s
                for s in ["Latin", "Devanagari", "Other Indic"]
                if shares["other_indic" if s == "Other Indic" else s]
                >= config["majority_share"]
            ),
            "Mixed",
        )
    other = {k: counts[k] for k in config["other_indic"] if counts[k]}
    leaders = (
        sorted(k for k, v in other.items() if v == max(other.values())) if other else []
    )
    return {
        "script": script,
        "script_shares": shares,
        "dominant_other_script": leaders[0] if leaders else "",
        "dominant_other_script_tie": len(leaders) > 1,
        "letter_count": total,
        "unrecognised_letter_count": counts["unrecognised"],
        "unrecognised_letter_share": shares["unrecognised"],
    }


def mixing_evidence(text, script, config):
    """Frozen lexicon evidence, not a claim to identify every English token.

    Share denominator is ALL letter-word tokens (both scripts). The >=4-word
    Latin span is a deterministic sentence proxy, not a syntactic detector.
    Both features are zero outside script=Devanagari.
    """
    if script != "Devanagari":
        return {"devanagari_english_token_share": 0.0, "devanagari_latin_sentence": 0.0}
    words = regex.findall(r"\p{L}[\p{L}\p{M}]*", text)
    lexicon = set(config.get("english_word_lexicon", []))
    english = sum(
        bool(regex.fullmatch(r"\p{Script=Latin}[\p{Script=Latin}\p{M}]*", word))
        and word.casefold() in lexicon
        for word in words
    )
    spans = regex.split(r"[^\p{Script=Latin}\p{M} \t,:'’\-]+", text)
    sentence = any(
        len(regex.findall(r"\p{Script=Latin}[\p{Script=Latin}\p{M}]*", span)) >= 4
        for span in spans
    )
    return {
        "devanagari_english_token_share": english / len(words) if words else 0.0,
        "devanagari_latin_sentence": float(sentence),
    }


def prepare_record(record, config, asset):
    """Validate supplied gate against the shared gate, retaining exact raw caption."""
    caption = record.get("caption", record.get("raw_caption"))
    pre = prepare(caption, record.get("hashtags"), asset)
    if "gate_unclear" in record and record["gate_unclear"] != pre["gate_unclear"]:
        raise ValueError("Supplied Output01 gate disagrees with shared preprocessing")
    text = lang_text(caption)
    evidence = script_evidence(text, config)
    tokens = regex.findall(r"\p{Script=Latin}+", text.lower())
    hinglish = set(config["hinglish_words"])
    count = sum(token in hinglish for token in tokens)
    return dict(
        record,
        raw_caption=caption,
        lang_text=text,
        **evidence,
        **mixing_evidence(text, evidence["script"], config),
        routing_version=config.get("routing_version", "legacy_v1"),
        hinglish_word_count=count,
        hinglish_word_rate=count / len(tokens) if tokens else 0.0,
        gate_unclear=pre["gate_unclear"],
    )
