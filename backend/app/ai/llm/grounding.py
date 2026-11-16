"""Grounded explanations (Build Manual F9): the prompt, the number check, and the fallback.

An explanation may only state numbers that exist in the evidence packet. The packet is the
single source of truth: it is rendered into the prompt, and every number in the model's
answer is checked against it. A number that is not in the packet (allowing rounding) fails
the check, and the caller stores the deterministic FALLBACK text instead. The same packet
renders the fallback, so the two never disagree.

Pure functions: no provider, no database.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

PROMPT_VERSION = "explain-v1"
NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(\s*%|\s*k\b|\s*lakh\b)?", re.I)


@dataclass(frozen=True)
class Fact:
    label: str  # "engagement rate"
    value: float | int | str  # the number (or short text) exactly as stored
    unit: str = ""  # "%", "followers", "₹" ...
    note: str = ""  # where it came from, for the prompt


@dataclass
class EvidencePacket:
    """What the explanation may talk about. Facts carry the only allowed numbers."""

    audience: str  # BRAND or CREATOR
    campaign_title: str
    creator_name: str
    facts: list[Fact] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)  # REVIEW flags, as stored
    reasons: list[str] = field(default_factory=list)  # plain reasons already derived

    def allowed_numbers(self) -> set[float]:
        """Every numeric value in the packet, plus its percentage and rounded forms."""
        out: set[float] = set()
        for f in self.facts:
            if isinstance(f.value, (int, float)):
                v = float(f.value)
                out.update({v, round(v, 2), round(v, 1), round(v)})
                if 0 <= v <= 1:
                    pct = v * 100
                    out.update({round(pct, 1), round(pct)})
                if v >= 1000:
                    out.update({round(v / 1000, 1), round(v / 1000), round(v / 100000, 1)})
            else:
                for m in NUMBER.finditer(str(f.value)):
                    out.add(_to_float(m.group(1)))
        for text in self.warnings:
            for m in NUMBER.finditer(text):
                out.add(_to_float(m.group(1)))
        return out


def _to_float(token: str) -> float:
    return float(token.replace(",", ""))


def numbers_in(text: str) -> list[float]:
    return [_to_float(m.group(1)) for m in NUMBER.finditer(text)]


def unsupported_numbers(text: str, packet: EvidencePacket) -> list[float]:
    """Numbers in ``text`` that the packet does not back (ordinals like '1' and small counts
    up to 10 are allowed: 'two reasons', 'top 5')."""
    allowed = packet.allowed_numbers()
    bad = []
    for n in numbers_in(text):
        if n <= 10 and float(n).is_integer():
            continue
        if any(abs(n - a) <= max(0.051, abs(a) * 0.015) for a in allowed):
            continue
        bad.append(n)
    return bad


SYSTEM_BRAND = (
    "You write two short sentences for a brand manager explaining why a creator was matched "
    "to their campaign. Use only the facts given. Never invent a number, a name or a metric. "
    "If a fact is missing, do not mention it. Plain English, no bullet points, no headings."
)
SYSTEM_CREATOR = (
    "You write two short sentences for a creator explaining why a campaign appears in their "
    "feed and what to weigh before applying. Use only the facts given. Never invent a number. "
    "Plain, friendly English, no bullet points."
)


def render_prompt(packet: EvidencePacket) -> tuple[str, str]:
    """(system, user) for the provider. The facts block is delimited and marked as data."""
    lines = [
        f"Campaign: {packet.campaign_title}",
        f"Creator: {packet.creator_name}",
        "",
        "FACTS (the only numbers you may use):",
    ]
    for f in packet.facts:
        value = f"{f.value:.2f}" if isinstance(f.value, float) else str(f.value)
        unit = f" {f.unit}" if f.unit else ""
        note = f" ({f.note})" if f.note else ""
        lines.append(f"- {f.label}: {value}{unit}{note}")
    if packet.warnings:
        lines.append("")
        lines.append("TO CHECK (rules that flagged this pair):")
        lines.extend(f"- {w}" for w in packet.warnings)
    if packet.reasons:
        lines.append("")
        lines.append("REASONS ALREADY ESTABLISHED:")
        lines.extend(f"- {r}" for r in packet.reasons)
    lines.append("")
    lines.append("Write the explanation now.")
    system = SYSTEM_BRAND if packet.audience == "BRAND" else SYSTEM_CREATOR
    return system, "\n".join(lines)


def fallback_text(packet: EvidencePacket) -> str:
    """The deterministic explanation from the same packet: correct by construction."""
    by_label = {f.label: f for f in packet.facts}
    parts: list[str] = []
    sem = by_label.get("content similarity")
    cat = by_label.get("category overlap")
    if packet.audience == "BRAND":
        lead = f"{packet.creator_name} is a fit for {packet.campaign_title}"
        if cat is not None and float(cat.value) > 0:
            lead += " on category"
        if sem is not None:
            lead += f", with content similarity {float(sem.value):.2f}"
        parts.append(lead + ".")
        eng = by_label.get("engagement rate")
        fol = by_label.get("followers")
        if fol is not None or eng is not None:
            bits = []
            if fol is not None:
                bits.append(f"{int(float(fol.value)):,} followers")
            if eng is not None:
                bits.append(f"{float(eng.value) * 100:.1f}% engagement")
            parts.append("Reach: " + ", ".join(bits) + ".")
        rec = by_label.get("reciprocal score")
        if rec is not None:
            parts.append(f"Reciprocal score {float(rec.value):.2f}.")
    else:
        parts.append(
            f"{packet.campaign_title} appears in your feed because "
            + (
                packet.reasons[0][0].lower() + packet.reasons[0][1:]
                if packet.reasons
                else "it passes your rules and fits your content"
            )
        )
        if sem is not None:
            parts[-1] = parts[-1].rstrip(".") + f" (content similarity {float(sem.value):.2f})."
        else:
            parts[-1] = parts[-1].rstrip(".") + "."
        pay = by_label.get("campaign cap")
        if pay is not None:
            parts.append(f"The campaign pays up to ₹{int(float(pay.value)):,} per creator.")
    if packet.warnings:
        parts.append("To check: " + "; ".join(packet.warnings[:2]) + ".")
    return " ".join(parts)


def packet_summary(packet: EvidencePacket) -> dict[str, Any]:
    """What gets stored next to the text so a reader can re-check it."""
    return {
        "facts": [{"label": f.label, "value": f.value, "unit": f.unit} for f in packet.facts],
        "warnings": list(packet.warnings),
        "reasons": list(packet.reasons),
    }
