"""Model input: `query: {body} | Tags: {tags} | Links: {link types}` within a token budget.

Sections are omitted when empty. The Tags section is capped at `tags_token_budget` tokens and the
Links section at `links_token_budget` (items dropped from the end); both are budgeted before the
body, which gets the rest and is truncated first, keeping its start (head truncation). The
template is a config switch: `tags_section` (default) or `output01_sep` (Output01's `</s>`
separator without labels, a Phase 6 ablation). Budgets count the encoder's 2 special tokens.
"""

import hashlib
from typing import Any

from app.ml.training.content_understanding.preprocess.tokenizer import TextTokenizer


def fit_items(items: list[str], tok: TextTokenizer, budget: int, joiner: str) -> list[str]:
    kept = list(items)
    while kept and tok.count(joiner.join(kept)) > budget:
        kept.pop()
    return kept


def render(
    body: str,
    sections: dict[str, list[str]],
    cfg: dict[str, Any],
    template: str | None = None,
) -> str:
    tpl = cfg["templates"][template or cfg["template"]]
    parts = [tpl["prefix"] + body]
    for name in cfg["section_order"]:
        items = sections.get(name) or []
        if items:
            parts.append(tpl["labels"][name] + cfg["tags_joiner"].join(items))
    text = tpl["separator"].join(parts)
    return " ".join(text.split()) if not body else text


def build(
    body: str,
    tags: list[str],
    links: list[str],
    tok: TextTokenizer,
    max_length: int,
    cfg: dict[str, Any],
    template: str | None = None,
) -> dict[str, Any]:
    joiner = cfg["tags_joiner"]
    sections = {
        "tags": fit_items(tags, tok, cfg["tags_token_budget"], joiner),
        "links": fit_items(links, tok, cfg["links_token_budget"], joiner),
    }
    limit = max_length - cfg["special_tokens"]
    frame = tok.count(render("", sections, cfg, template))
    budget = max(0, limit - frame - 1)
    kept = body if tok.count(body) <= budget else tok.head(body, budget)
    text = render(kept, sections, cfg, template)
    while tok.count(text) > limit and kept:  # boundary merges can add a token
        budget -= 1
        kept = tok.head(body, budget)
        text = render(kept, sections, cfg, template)
    return {
        "text": text,
        "truncated": kept != body,
        "tags_kept": len(sections["tags"]),
        "links_kept": len(sections["links"]),
        "tokens": tok.count(text) + cfg["special_tokens"],
        "input_hash": hashlib.sha256(text.encode()).hexdigest(),
    }
