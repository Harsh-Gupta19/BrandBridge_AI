"""Line rules: remove boilerplate lines, never disclosure or coupon lines (pure).

Each line is checked in order: protected (disclosure / coupon) -> kept; then the named rules
from preprocess_v2.json (per-rule word caps; hashtag blocks skip them); then link_only (a line that is only non-commercial links);
then repeated_line. Every removed line is recorded with its rule name.
"""

from dataclasses import dataclass
from typing import Any

import regex

from app.ml.training.content_understanding.preprocess.links import LinkTyper
from app.ml.training.content_understanding.preprocess.text import EMOJI, HANDLE, HASHTAG, URL


@dataclass(frozen=True)
class LineDecision:
    index: int
    text: str
    rule: str | None  # None = kept
    protected: str | None  # "disclosure" | "coupon" | None


class LineRules:
    def __init__(self, cfg: dict[str, Any], typer: LinkTyper) -> None:
        self.disclosure = [regex.compile(p) for p in cfg["disclosure_line_patterns"]]
        self.coupon = [regex.compile(p) for p in cfg["coupon_line_patterns"]]
        disabled = set(cfg.get("disabled_rules", []))
        self.rules = [
            (r["name"], [regex.compile(p) for p in r["patterns"]], r.get("max_words"))
            for r in cfg["boilerplate_rules"]
            if r["name"] not in disabled
        ]
        self.tag_line_cfg = cfg["tag_line"]
        self.commercial = set(cfg["commercial_link_types"])
        self.repeat_min = cfg["repeated_line_min_chars"]
        self.typer = typer
        # Phase 6 ablation "boilerplate_off" (D130): no line is removed at all. Absent from the
        # frozen preprocess_v2 config, so the default output is unchanged.
        self.off = bool(cfg.get("line_rules_off", False))

    @staticmethod
    def without_urls(line: str) -> str:
        """Rules read the words of a line, never the text inside its URLs."""
        return URL.sub(" ", line)

    def is_disclosure(self, line: str) -> bool:
        text = self.without_urls(line)
        return any(p.search(text) for p in self.disclosure)

    def is_coupon(self, line: str) -> bool:
        text = self.without_urls(line)
        return any(p.search(text) for p in self.coupon)

    def protected(self, line: str) -> str | None:
        if self.is_disclosure(line):
            return "disclosure"
        if self.is_coupon(line):
            return "coupon"
        return None

    def is_tag_line(self, line: str) -> bool:
        """A hashtag block: handled by the hashtag logic, not by line rules."""
        tags = len(HASHTAG.findall(line))
        words = len(line.split()) or 1
        return (
            tags >= self.tag_line_cfg["min_hashtags"]
            and tags / words >= self.tag_line_cfg["min_share_of_words"]
        )

    def _link_only(self, line: str) -> bool:
        urls = list(URL.finditer(line))
        if not urls:
            return False
        if any(self.typer.classify(m[0]).type in self.commercial for m in urls):
            return False  # commercial links carry signal; kept and typed
        rest = line
        for pattern in (URL, HANDLE, HASHTAG):
            rest = pattern.sub(" ", rest)
        rest = EMOJI.sub(" ", rest)
        return not regex.search(r"\p{L}", rest)

    def decide(self, lines: list[str]) -> list[LineDecision]:
        out, seen = [], set()
        for i, line in enumerate(lines):
            guard = self.protected(line)
            rule = None
            if guard is None and not self.off and not self.is_tag_line(line):
                n_words = len(line.split())
                words = self.without_urls(line)
                rule = next(
                    (
                        name
                        for name, pats, cap in self.rules
                        if (cap is None or n_words <= cap) and any(p.search(words) for p in pats)
                    ),
                    None,
                )
                if rule is None and self._link_only(line):
                    rule = "link_only"
                key = " ".join(line.casefold().split())
                if rule is None and len(key) >= self.repeat_min and key in seen:
                    rule = "repeated_line"
                if rule is None:
                    seen.add(key)
            out.append(LineDecision(i, line, rule, guard))
        return out
