"""preprocess_v2: caption -> cleaned body, typed links, classified hashtags, budgeted model input.

    assets = load_assets(tokenizer=PinnedTokenizer.from_env(), unigram_counts=counts)
    row = preprocess_post({"caption": ..., "stored_hashtags": [...]}, assets)

Pure and deterministic given the assets. Production Output01 preprocessing is not changed; its
regexes, emoji helpers, generic list and disclosure pattern are reused.
"""

import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from app.core.output01_inputs import asset as output01_asset
from app.ml.training.content_understanding import CONFIG_DIR
from app.ml.training.content_understanding.preprocess import build_input
from app.ml.training.content_understanding.preprocess.boilerplate import LineRules
from app.ml.training.content_understanding.preprocess.hashtags import (
    CONTENT,
    DISCLOSURE,
    GENERIC,
    HashtagClassifier,
    extract,
)
from app.ml.training.content_understanding.preprocess.links import LinkTyper
from app.ml.training.content_understanding.preprocess.segmenter import Segmenter
from app.ml.training.content_understanding.preprocess.text import (
    HANDLE,
    HASHTAG,
    URL,
    has_letters,
    normalise,
    replace_spans,
    split_lines,
)
from app.ml.training.content_understanding.preprocess.tokenizer import TextTokenizer

VERSION = "preprocess_v2"
CONFIG_FILE = CONFIG_DIR / "preprocess_v2.json"
DOMAINS_FILE = CONFIG_DIR / "link_domains_v1.yaml"
STOPLIST_FILE = CONFIG_DIR / "hashtag_stoplist_v1.json"
CONFIG_SHA256 = "dc671760e58271bbb8adecc59899ad541c7b34c093ad285fdff501c00691f474"
DOMAINS_SHA256 = "a77d4412e42c6e8c0eaf9bca5da23f1055ae91185389751b5476ef26ea62e274"


class ConfigPinError(ValueError):
    pass


def sha256_bytes(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def reviewed_generic_tags(path: Path = STOPLIST_FILE) -> list[str]:
    """Stoplist candidates you marked `reviewed: true` (and `generic: true`)."""
    if not path.exists():
        return []
    data = json.loads(path.read_text())
    return [
        c["tag"] for c in data.get("candidates", []) if c.get("reviewed") and c.get("generic", True)
    ]


@dataclass
class Assets:
    cfg: dict[str, Any]
    typer: LinkTyper
    rules: LineRules
    tags: HashtagClassifier
    segmenter: Segmenter
    tokenizer: TextTokenizer
    config_sha256: str
    domains_sha256: str
    language_tags: frozenset[str] = frozenset()
    ablation: str | None = None


def load_assets(
    tokenizer: TextTokenizer,
    unigram_counts: Mapping[str, int],
    generic_extra: Iterable[str] | None = None,
    *,
    language_tags: Iterable[str] = (),
    ablation: str | None = None,
    extra_ablations: Mapping[str, dict] | None = None,
    check_pins: bool = True,
) -> Assets:
    """`ablation`: a name from the config's `ablations` (Phase 6), or from `extra_ablations`
    (e.g. config/preprocess_v2_phase6_ablations.json, D130); its keys override the config. The
    frozen config file itself is never changed."""
    cfg_sha, dom_sha = sha256_bytes(CONFIG_FILE), sha256_bytes(DOMAINS_FILE)
    if check_pins and (cfg_sha != CONFIG_SHA256 or dom_sha != DOMAINS_SHA256):
        raise ConfigPinError("preprocess_v2 config changed; make a new version instead")
    cfg = json.loads(CONFIG_FILE.read_text())
    if ablation is not None:
        registry = {**cfg["ablations"], **(extra_ablations or {})}
        cfg = {**cfg, **registry[ablation]}
    domains = yaml.safe_load(DOMAINS_FILE.read_text())
    typer = LinkTyper(domains, cfg)
    extra = reviewed_generic_tags() if generic_extra is None else list(generic_extra)
    return Assets(
        cfg=cfg,
        typer=typer,
        rules=LineRules(cfg, typer),
        tags=HashtagClassifier(output01_asset(), cfg, extra),
        segmenter=Segmenter(unigram_counts, cfg["segmenter"]),
        tokenizer=tokenizer,
        config_sha256=cfg_sha,
        domains_sha256=dom_sha,
        language_tags=frozenset(language_tags),
        ablation=ablation,
    )


def link_items(all_links, cfg: dict[str, Any]) -> list[str]:
    """Links section: distinct link types in config order, + "affiliate link" if any is flagged."""
    present = {link.type for _, link in all_links}
    items = [cfg["link_phrases"][t].strip("()") for t in cfg["link_phrases"] if t in present]
    affiliate = cfg["link_phrases"]["affiliate"].strip("()")
    if any(link.affiliate for _, link in all_links) and affiliate not in items:
        items.append(affiliate)
    return items


def _body(text: str, ts, links, assets: Assets, *, keep_inline: bool) -> str:
    """Kept text -> one-line body: links as phrases, @user, inline tags as words, trailing dropped.

    Every inserted value is padded with spaces so it never fuses with a neighbour
    (e.g. "@name#tag" -> "@user tag", not "@usertag"); whitespace is collapsed after.
    """
    edits = []
    inline_starts = {a for a, _, _ in ts.inline_spans}
    link_spans = [(m.start(), m.end()) for m, _ in links]
    for a, b, tag in ts.inline_spans:
        if not keep_inline:
            edits.append((a, b, " "))
        elif ts.classes[tag] == CONTENT:
            edits.append((a, b, " " + assets.segmenter.segment(ts.original[tag]) + " "))
        else:
            edits.append((a, b, " " + ts.original[tag] + " "))
    for m in HASHTAG.finditer(text):  # every hashtag outside a URL that is not inline: trailing
        if m.start() not in inline_starts and not any(a <= m.start() < b for a, b in link_spans):
            edits.append((m.start(), m.end(), " "))
    for m, link in links:
        core = assets.typer.strip_trailing(m[0])
        edits.append((m.start(), m.start() + len(core), " " + assets.typer.phrase(link) + " "))
    for m in HANDLE.finditer(text):
        if not any(a <= m.start() < b for a, b in link_spans):
            edits.append((m.start(), m.end(), " " + assets.cfg["handle_placeholder"] + " "))
    edits = _non_overlapping(edits)
    return " ".join(replace_spans(text, edits).split())


def _non_overlapping(edits):
    out, last_end = [], -1
    for a, b, v in sorted(edits):
        if a >= last_end:
            out.append((a, b, v))
            last_end = b
    return out


TIMESTAMP = re.compile(r"^\W*\d{1,2}:\d{2}(:\d{2})?\W*")


def _kept_lines(decisions, cfg: dict[str, Any]) -> list[str]:
    """Kept lines; with chapter_mode `titles_one_line` the chapter titles (timestamps stripped)
    come back as one line at the first chapter's position."""
    if cfg["chapter_mode"] == "remove":
        return [d.text for d in decisions if d.rule is None]
    if cfg["chapter_mode"] != "titles_one_line":
        raise ValueError("unknown chapter_mode")
    titles = [TIMESTAMP.sub("", d.text).strip() for d in decisions if d.rule == "timestamp_chapter"]
    titles = [t for t in titles if t]
    out, placed = [], False
    for d in decisions:
        if d.rule is None:
            out.append(d.text)
        elif d.rule == "timestamp_chapter" and not placed and titles:
            out.append("Chapters: " + "; ".join(titles))
            placed = True
    return out


def _strip_placeholders(body: str, assets: Assets) -> str:
    for phrase in assets.cfg["link_phrases"].values():
        body = body.replace(phrase, " ")
    body = body.replace(assets.cfg["handle_placeholder"], " ")
    return " ".join(body.split())


def preprocess_post(post: Mapping[str, Any], assets: Assets) -> dict[str, Any]:
    """One post -> features (public) and `private` (raw handles, removed-line text)."""
    cfg = assets.cfg
    text = normalise(post.get("caption"))
    lines = split_lines(text)
    decisions = assets.rules.decide(lines)
    kept_text = "\n".join(_kept_lines(decisions, cfg))
    removed = [d for d in decisions if d.rule is not None]

    all_links = [(m, assets.typer.classify(m[0])) for m in URL.finditer(text)]
    kept_links = [(m, assets.typer.classify(m[0])) for m in URL.finditer(kept_text)]
    url_spans = [(m.start(), m.end()) for m in URL.finditer(text)]
    handles = [
        m[0] for m in HANDLE.finditer(text) if not any(a <= m.start() < b for a, b in url_spans)
    ]

    ts = extract(kept_text, post.get("stored_hashtags"), assets.tags)
    body = _body(kept_text, ts, kept_links, assets, keep_inline=True)
    prose_only = _strip_placeholders(
        _body(kept_text, ts, kept_links, assets, keep_inline=False), assets
    )
    language_input = _strip_placeholders(body, assets)

    seg = {
        t: assets.segmenter.segment(ts.original[t]) for t in ts.ordered if ts.classes[t] == CONTENT
    }
    tags_section: list[str] = []
    for t in ts.trailing:
        if ts.classes[t] == DISCLOSURE:
            tags_section.append(ts.original[t].lower())
    for t in ts.trailing:
        if ts.classes[t] == CONTENT and seg[t] not in tags_section:
            tags_section.append(seg[t])

    content_tags = [t for t in ts.ordered if ts.classes[t] == CONTENT]
    links_section = link_items(all_links, cfg)
    language_tags = [t for t in ts.ordered if t in assets.language_tags]
    body_empty = not has_letters(prose_only)
    gate_unclear = body_empty and not any(has_letters(t) for t in content_tags)
    protected = Counter(d.protected for d in decisions if d.protected)
    link_types = Counter(link.type for _, link in all_links)
    classes = Counter(ts.classes.values())

    row: dict[str, Any] = {
        "preprocess_version": VERSION,
        "body_clean": body,
        "language_input": language_input,
        "tags_section": tags_section,
        "hashtags_disclosure": [t for t in ts.ordered if ts.classes[t] == DISCLOSURE],
        "hashtags_generic": [t for t in ts.ordered if ts.classes[t] == GENERIC],
        "hashtags_content": content_tags,
        "content_tags_segmented": [seg[t] for t in content_tags],
        "inline_tags": [t for _, _, t in ts.inline_spans],
        "trailing_tags": list(ts.trailing),
        "n_hashtags": len(ts.ordered),
        "n_hashtags_disclosure": classes[DISCLOSURE],
        "n_hashtags_generic": classes[GENERIC],
        "n_hashtags_content": classes[CONTENT],
        "n_stored_tags_truncated": ts.stored_truncated,
        "language_hashtags": language_tags,  # language model only
        "has_language_hashtag": bool(language_tags),
        "links_section": links_section,
        "mention_count": len(handles),
        "links": [
            {
                "domain": link.domain,
                "type": link.type,
                "affiliate": link.affiliate,
                "source": link.source,
                "shape": link.shape,
            }
            for _, link in all_links
        ],
        "n_links": len(all_links),
        **{f"n_links_{t}": link_types[t] for t in cfg["link_phrases"]},
        "affiliate_flag": any(link.affiliate for _, link in all_links),
        "disclosure_present": bool(
            classes[DISCLOSURE] or any(map(assets.rules.is_disclosure, lines))
        ),
        "coupon_present": any(map(assets.rules.is_coupon, lines)),
        "n_lines_protected": sum(protected.values()),
        "n_lines": len(lines),
        "n_lines_removed": len(removed),
        "removed_rules": [d.rule for d in removed],
        "body_empty": body_empty,
        "gate_unclear": gate_unclear,
        "chars_raw": len(post.get("caption") or ""),
        "chars_body": len(body),
        "body_tokens": assets.tokenizer.count(body),
        "config_sha256": assets.config_sha256,
        "ablation": assets.ablation,
    }
    for length in cfg["max_lengths"]:
        built = build_input.build(body, tags_section, links_section, assets.tokenizer, length, cfg)
        row[f"model_input_{length}"] = built["text"]
        row[f"truncated_{length}"] = built["truncated"]
        row[f"tokens_{length}"] = built["tokens"]
        row[f"tags_kept_{length}"] = built["tags_kept"]
        row[f"links_kept_{length}"] = built["links_kept"]
        row[f"input_hash_{length}"] = built["input_hash"]
    row["private"] = {
        "raw_handles": handles,
        "removed_lines": [{"index": d.index, "rule": d.rule, "text": d.text} for d in removed],
    }
    return row
