"""Model input: `query: {body} | Tags: {tags}` within a token budget (pure given a tokenizer).

The Tags section is capped at `tags_token_budget` tokens (tags dropped from the end); the body
gets the rest and is truncated first, keeping its start (head truncation). The template is a
config switch (`tags_section` default; `output01_sep` = Output01's `</s>` form, a Phase 6
ablation). Budgets count the encoder's 2 special tokens.
"""

import hashlib
from typing import Any

from app.ml.training.content_understanding.preprocess.tokenizer import TextTokenizer


def fit_tags(tags: list[str], tok: TextTokenizer, budget: int, joiner: str) -> list[str]:
    kept = list(tags)
    while kept and tok.count(joiner.join(kept)) > budget:
        kept.pop()
    return kept


def render(body: str, tags: list[str], cfg: dict[str, Any], template: str | None = None) -> str:
    if not tags:
        return cfg["template_without_tags"].format(body=body)
    tpl = cfg["templates"][template or cfg["template"]]
    text = tpl.format(body=body, tags=cfg["tags_joiner"].join(tags))
    return text.replace("  ", " ") if not body else text


def build(
    body: str,
    tags: list[str],
    tok: TextTokenizer,
    max_length: int,
    cfg: dict[str, Any],
    template: str | None = None,
) -> dict[str, Any]:
    tags = fit_tags(tags, tok, cfg["tags_token_budget"], cfg["tags_joiner"])
    limit = max_length - cfg["special_tokens"]
    frame = tok.count(render("", tags, cfg, template))
    body_tokens = tok.count(body)
    budget = max(0, limit - frame - 1)
    kept = body if body_tokens <= budget else tok.head(body, budget)
    text = render(kept, tags, cfg, template)
    while tok.count(text) > limit and kept:  # boundary merges can add a token
        budget -= 1
        kept = tok.head(body, budget)
        text = render(kept, tags, cfg, template)
    return {
        "text": text,
        "truncated": kept != body,
        "tags_kept": len(tags),
        "tokens": tok.count(text) + cfg["special_tokens"],
        "input_hash": hashlib.sha256(text.encode()).hexdigest(),
    }
