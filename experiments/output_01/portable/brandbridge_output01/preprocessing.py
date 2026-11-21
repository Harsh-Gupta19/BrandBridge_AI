"""Span-aware Unicode caption preprocessing, independent of model/database code."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any

import regex

HASHTAG = regex.compile(r"#([\p{L}\p{M}\p{N}_]+)")
URL = regex.compile(r'(?i)(?:https?://|www\.)[^\s<>"\']+')
HANDLE = regex.compile(r"(?<![\p{L}\p{M}\p{N}_])@[\p{L}\p{M}\p{N}_.]+")
WORD = regex.compile(r"[\p{L}\p{M}\p{N}_]+")
EMOJI = regex.compile(
    r"\p{Extended_Pictographic}|\p{Regional_Indicator}|\p{Emoji_Presentation}|\u20e3"
)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def collapse_emoji(text: str) -> str:
    clusters = regex.findall(r"\X", text)
    output = []
    for cluster in clusters:
        if output and output[-1] == cluster and EMOJI.search(cluster):
            continue
        output.append(cluster)
    return "".join(output)


def remove_emoji(text: str) -> str:
    return "".join(" " if EMOJI.search(c) else c for c in regex.findall(r"\X", text))


def replace_spans(text: str, replacements: list[tuple[int, int, str]]) -> str:
    # All spans are from the same original NFC string; reverse replacement keeps offsets.
    for start, end, value in sorted(replacements, reverse=True):
        text = text[:start] + value + text[end:]
    return text


def prepare(
    caption: str | None, stored: list[str] | None, asset: dict
) -> dict[str, Any]:
    if caption is not None and not isinstance(caption, str):
        raise ValueError("caption must be a string or null")
    raw = caption or ""
    nfc = unicodedata.normalize("NFC", raw)
    urls = list(URL.finditer(nfc))
    url_spans = [(m.start(), m.end()) for m in urls]
    hashtags = [
        m
        for m in HASHTAG.finditer(nfc)
        if not any(a <= m.start() < b for a, b in url_spans)
    ]
    handles = [
        m
        for m in HANDLE.finditer(nfc)
        if not any(a <= m.start() < b for a, b in url_spans)
    ]
    if stored is not None and not isinstance(stored, list):
        raise ValueError("stored hashtags must be a JSON list or null")
    merged = []
    for tag in [m[1] for m in hashtags] + (stored or []):
        if not isinstance(tag, str):
            raise ValueError("stored hashtags must contain strings")  # noqa: TRY004
        tag = unicodedata.normalize("NFC", tag.lstrip("#")).lower()
        if not regex.fullmatch(r"[\p{L}\p{M}\p{N}_]+", tag):
            raise ValueError("malformed stored hashtag; preserve row for review")
        if tag not in merged:
            merged.append(tag)
    reach = set(asset["reach_list"])
    families = {
        name: [h for h in merged if re.search(pattern, h)]
        for name, pattern in asset["patterns"].items()
    }
    ht_reach = [h for h in merged if h in reach]
    nonreach = [h for h in merged if h not in reach]
    disclosure = set(families["DISCLOSURE"])
    gate_tags = [h for h in nonreach if h not in disclosure]
    spans = [(m.start(), m.end()) for m in hashtags]
    # Find the last word OUTSIDE a hashtag. Trailing emoji never manufactures a word.
    outside = replace_spans(nfc, [(a, b, " " * (b - a)) for a, b in spans])
    words = list(WORD.finditer(outside))
    last_word_end = words[-1].end() if words else 0
    edits = [
        (m.start(), m.end(), "" if m.start() >= last_word_end else m[1])
        for m in hashtags
    ]
    edits += [(m.start(), m.end(), asset["url_placeholder"]) for m in urls]
    edits += [(m.start(), m.end(), asset["handle_placeholder"]) for m in handles]
    body = " ".join(collapse_emoji(replace_spans(nfc, edits)).split())
    # Gate evidence never comes from transformed placeholder or inline hashtag letters.
    gate_edits = [(m.start(), m.end(), " ") for m in hashtags + urls + handles]
    evidence = replace_spans(nfc, gate_edits)
    evidence = regex.sub(r"(?i)\[URL\]|@user", " ", evidence)
    evidence = remove_emoji(evidence)
    evidence = regex.sub(r"[^\p{L}\p{M}\s]", " ", evidence)
    gate_text = " ".join((evidence + " " + " ".join(gate_tags)).split())
    gated = not bool(regex.search(r"\p{L}", gate_text))
    # Conservative content identity retains real URLs/handles and substantive hashtags.
    identity_body = " ".join(
        collapse_emoji(
            replace_spans(nfc, [(m.start(), m.end(), " ") for m in hashtags])
        ).split()
    )
    meaningful = sorted(h for h in merged if h not in reach and h not in disclosure)
    conservative = identity_body + "\n#" + " #".join(meaningful)
    aggressive = " ".join(
        replace_spans(
            nfc, [(m.start(), m.end(), " ") for m in hashtags + urls + handles]
        )
        .lower()
        .split()
    )
    # Historical template_key algorithm, independently namespaced; FLAG only.
    legacy = re.sub(r"#[\w]+", " ", nfc.casefold())
    legacy = " ".join(re.sub(r"\d+", "<number>", legacy).split())
    counts = {
        "ht_total": len(merged),
        "ht_reach": len(ht_reach),
        "ht_disclosure": len(families["DISCLOSURE"]),
        "ht_marketplace": len(families["MARKETPLACE"]),
        "ht_commercial": len(families["COMMERCIAL"]),
    }
    rule = None
    if gated:
        rule = {
            "category": "Unclear",
            "subcategory": None,
            "subject_tags": [],
            "editorial_format": [],
            "intent": None,
            "category_confidence": None,
            "subcategory_confidence": None,
            "intent_confidence": None,
            "subject_tag_probs": {},
            "editorial_format_probs": {},
            "head_status": {
                h: "not_executed"
                for h in [
                    "category",
                    "subcategory",
                    "subject_tags",
                    "editorial_format",
                    "intent",
                ]
            },
            "label_source": "RULE",
            "needs_review": True,
        }
    return {
        "raw_caption": caption,
        "raw_hashtags": stored,
        "nfc_caption": nfc,
        "hashtags": merged,
        "hashtag_spans": [[m.start(), m.end(), m[1]] for m in hashtags],
        "reach_hashtags": ht_reach,
        "disclosure_hashtags": families["DISCLOSURE"],
        "nonreach_hashtags": nonreach,
        "unknown_hashtags": [
            h
            for h in nonreach
            if h not in disclosure
            and h not in families["MARKETPLACE"]
            and h not in families["COMMERCIAL"]
        ],
        "body": body,
        "model_text": asset["input_template"].format(
            body=body, hashtags=" ".join(nonreach)
        ),
        "gate_text": gate_text,
        "gate_unclear": gated,
        "rule_output": rule,
        "raw_hash": sha(raw),
        "nfc_hash": sha(nfc),
        "conservative_text": conservative,
        "conservative_hash": sha(conservative),
        "identity_body": identity_body,
        "aggressive_text": aggressive,
        "aggressive_hash": sha(aggressive),
        "legacy_template_text": legacy,
        "legacy_template_hash": sha(legacy),
        **counts,
    }
