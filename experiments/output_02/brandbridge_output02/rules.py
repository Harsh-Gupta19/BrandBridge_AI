"""Literal rules with complete evidence; warnings never silently change class routing."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


def boolean(value: Any, *, nullable: bool = True) -> bool | None:
    if value is None or value == "":
        if nullable:
            return None
        raise ValueError("Boolean value is required")
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        if value.strip().lower() in ("true", "1"):
            return True
        if value.strip().lower() in ("false", "0"):
            return False
    raise ValueError("Expected explicit true/false boolean")


@dataclass
class RuleDecision:
    class_id: int | None
    rule_name: str | None
    matches: list[dict]
    evidence: dict
    needs_review: bool = False


def evaluate(pre: dict, platform_flag: Any, config: dict) -> RuleDecision:
    """Offsets refer to NFC evidence caption, before Output01 replaces handles."""
    flag = boolean(platform_flag)
    caption = pre["nfc_caption"]
    matches = []
    warnings = []
    if flag is True:
        matches.append(
            {
                "name": "platform_flag",
                "class_id": 0,
                "kind": "platform",
                "value": "true",
                "start": None,
                "end": None,
            }
        )
    for hashtag in pre["hashtags"]:
        if re.search(config["patterns"]["DISCLOSURE"], hashtag, re.IGNORECASE):
            affiliate = hashtag in config["affiliate_hashtags"]
            spans = [(s, e) for s, e, t in pre["hashtag_spans"] if t.lower() == hashtag]
            start, end = spans[0] if spans else (None, None)
            matches.append(
                {
                    "name": "affiliate_tag" if affiliate else "hashtag_disclosure",
                    "class_id": 1 if affiliate else 0,
                    "kind": "hashtag",
                    "value": hashtag,
                    "start": start,
                    "end": end,
                }
            )
    phrases = [
        ("phrase_disclosure", 0, config["patterns"]["DISCLOSURE_PHRASES"]),
        ("affiliate_phrase", 1, r"\b" + re.escape(config["affiliate_phrase"]) + r"\b"),
    ]
    for name, label, pattern in phrases:
        for match in re.finditer(pattern, caption, re.IGNORECASE):
            matches.append(
                {
                    "name": name,
                    "class_id": label,
                    "kind": "phrase",
                    "value": match.group(),
                    "start": match.start(),
                    "end": match.end(),
                }
            )
            context = caption[
                max(0, match.start() - 60) : min(len(caption), match.end() + 60)
            ]
            if re.search(r"\b(not|never|no|without)\b", context, re.IGNORECASE):
                warnings.append("possible_negated_mention")
            if any(c in context for c in ('"', "“", "”")):
                warnings.append("possible_quoted_mention")
            if re.search(
                r"\b(example|tutorial|disclosure|means)\b|what is|how to",
                context,
                re.IGNORECASE,
            ):
                warnings.append("possible_educational_mention")
    evidence = {
        "hashtags": [m["value"] for m in matches if m["kind"] == "hashtag"],
        "phrases": [m["value"] for m in matches if m["kind"] == "phrase"],
        "platform_paid_partnership": flag,
        "flags": {},
        "ambiguity_warnings": sorted(set(warnings)),
        "span_reference": "NFC caption character offsets; stored-only hashtags have null offsets",
    }
    if matches:
        winner = min(enumerate(matches), key=lambda p: (p[1]["class_id"], p[0]))[1]
        return RuleDecision(
            winner["class_id"], winner["name"], matches, evidence, bool(warnings)
        )
    if pre["gate_unclear"]:
        matches.append(
            {
                "name": "gate_unclear_default",
                "class_id": 3,
                "kind": "gate",
                "value": "no_rule_and_gate_unclear",
                "start": None,
                "end": None,
            }
        )
        return RuleDecision(3, "gate_unclear_default", matches, evidence, True)
    return RuleDecision(None, None, [], evidence)
