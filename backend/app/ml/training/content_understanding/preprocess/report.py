"""preprocess_v2 stats report: aggregates only (no captions), train + validation.

    python -m app.ml.training.content_understanding.preprocess.report \
        --features ../data/content_understanding/features/preprocess_v2 \
        --dataset ../data/content_understanding/dataset_v1 \
        --out ../docs/ml/content-understanding/preprocess_v2_report.md
"""

import argparse
import json
from collections import Counter
from pathlib import Path

import pandas as pd
import regex

from app.ml.training.content_understanding.card import md_table
from app.ml.training.content_understanding.dataset_io import load_dataset
from app.ml.training.content_understanding.preprocess import CONFIG_FILE
from app.ml.training.content_understanding.preprocess.run import FEATURES_FILE, PRIVATE_FILE
from app.ml.training.content_understanding.taxonomy import load_taxonomy

RULES = [
    "timestamp_chapter",
    "social_contact",
    "subscribe_ask",
    "gear_music_credits",
    "legal_disclaimer",
    "link_only",
    "repeated_line",
]
COMMERCIAL_LABELS = ("brand_sponsored", "affiliate_marketplace")
TARGET_LINK_COVERAGE = 0.90


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def q(series: pd.Series, p: float) -> int:
    return int(series.quantile(p)) if len(series) else 0


def category_keywords() -> dict[str, list[regex.Pattern]]:
    """Category id -> keyword regexes: the d1 subject-tag `regex` rules grouped by home category.

    `home_category` holds the category NAME; it is mapped to the id. Cross-cutting tags are skipped.
    """
    terms = load_taxonomy()["terms"]
    name_to_id = {t["name"]: t["id"] for t in terms if t["kind"] == "category"}
    out: dict[str, list] = {}
    for t in terms:
        rules = t.get("rules") or {}
        home = name_to_id.get(rules.get("home_category"))
        if t["kind"] == "subject_tag" and rules.get("regex") and home:
            out.setdefault(home, []).append(regex.compile(rules["regex"], regex.I))
    return out


def signal_in_text(row, text: str, disclosure_res, coupon_res, cfg) -> bool:
    """Does any signal THIS post has in its features survive in the model text?"""
    words = set(regex.findall(r"[\p{L}\p{N}_]+", text.lower()))
    if set(row.hashtags_disclosure) & words:
        return True
    if any(r.search(text) for r in disclosure_res) or (
        row.coupon_present and any(r.search(text) for r in coupon_res)
    ):
        return True
    return any(cfg["link_phrases"][t].strip("()") in text for t in ("affiliate", "marketplace"))


def build_report(
    f: pd.DataFrame,
    labels: pd.DataFrame,
    private: pd.DataFrame,
    manifest: dict,
    handcheck: pd.DataFrame | None = None,
) -> str:
    cfg = json.loads(CONFIG_FILE.read_text())
    disclosure_res = [regex.compile(p) for p in cfg["disclosure_line_patterns"]]
    coupon_res = [regex.compile(p) for p in cfg["coupon_line_patterns"]]
    f = f.merge(labels, on="post_id", how="left")
    L = [
        "# preprocess_v2 — stats report",
        "",
        "Aggregates only (no captions), train and validation of dataset_v1. Test is processed only "
        "by the Phase 9 script. Everything learned (segmenter counts, generic-tag candidates, "
        "domain list, hashtag prior) comes from train only.",
        "",
    ]
    L += md_table(
        ["Item", "Value"],
        [
            ["Built at", manifest["built_at"]],
            ["Git commit", f"`{manifest['git_sha']}`"],
            ["Config sha256", f"`{manifest['config_sha256']}`"],
            ["Link domains sha256", f"`{manifest['link_domains_sha256']}`"],
            ["Tokenizer sha256 (pinned e5)", f"`{manifest['tokenizer_sha256']}`"],
            [
                "Dataset",
                f"{manifest['dataset']['version']} trainval `{manifest['dataset']['trainval_sha256'][:16]}…`",
            ],
            [
                "Generic-tag candidates (for review)",
                f"{manifest['hashtag_stoplist']['candidates']} (applied: {manifest['hashtag_stoplist']['applied_reviewed']} reviewed)",
            ],
        ],
    )
    groups = list(f.groupby(["platform", "split"]))

    leak = regex.compile(r"@(?!user\b)[\p{L}\p{N}_]|[\p{L}\p{N}._%+-]+@(?!user\b)[\p{L}\p{N}-]+\.")
    cols = ["body_clean", "language_input", *[c for c in f.columns if c.startswith("model_input_")]]
    leaks = int(f[cols].apply(lambda r: any(leak.search(str(v)) for v in r), axis=1).sum())
    L += [
        "",
        "## Privacy check",
        "",
        f"Posts whose body, language input or any model input still holds an @handle or an email "
        f"(anything other than `@user`): **{leaks:,}** of {len(f):,}. Raw handles and removed-line text "
        "live only in features_private.parquet.",
        "",
    ]
    if handcheck is not None:
        v = Counter(handcheck.verdict.fillna("").str.strip())
        L += [
            "## Hand-check",
            "",
            f"{len(handcheck)} stratified train posts (100 YouTube, 50 Instagram) checked by the project owner "
            f"on the build of commit `b930243`: "
            + ", ".join(f"{k or 'blank'} {n}" for k, n in v.most_common())
            + f" ({pct(v.get('over_removed', 0) / len(handcheck))} over-removed, "
            f"{pct(v.get('under_removed', 0) / len(handcheck))} under-removed). Changes made after the "
            "check (Devanagari / keycap hashtags, truncated stored tags, the Links section, reviewed "
            "generic tags) are covered by golden tests.",
            "",
        ]
    st = f[["n_stored_tags_truncated", "has_language_hashtag"]].assign(
        links=f.links_section.map(len) > 0
    )
    L += [
        "## Hashtag and Links-section notes",
        "",
        f"- Platform-stored tags dropped as cut-off prefixes of a caption tag (mostly Devanagari cut at the "
        f"first vowel sign): **{int(st.n_stored_tags_truncated.sum()):,}** tags in "
        f"{int((st.n_stored_tags_truncated > 0).sum()):,} posts. The stored lists come from the platform "
        "adapters (production, unchanged); Output01 merges these fragments today.",
        f"- Posts with a language hashtag (feature for the language model only): "
        f"{pct(st.has_language_hashtag.mean())}; language hashtags learned from train: "
        f"{manifest.get('language_hashtags', 'n/a')}.",
        f"- Posts with a Links section: {pct(st.links.mean())}.",
        "",
    ]
    L += ["", "## Lengths and truncation", ""]
    rows = []
    for (plat, split), g in groups:
        rows.append(
            [
                plat,
                split,
                f"{len(g):,}",
                f"{q(g.chars_raw, 0.5)} / {q(g.chars_raw, 0.9)}",
                f"{q(g.chars_body, 0.5)} / {q(g.chars_body, 0.9)}",
                f"{q(g.body_tokens, 0.5)} / {q(g.body_tokens, 0.9)}",
                pct(g.truncated_128.mean()),
                pct(g.truncated_256.mean()),
                pct(g.truncated_512.mean()),
            ]
        )
    L += md_table(
        [
            "Platform",
            "Split",
            "Posts",
            "Chars raw (median / p90)",
            "Chars body",
            "Body tokens",
            "Truncated 128",
            "256",
            "512",
        ],
        rows,
    )

    L += [
        "",
        "## Lines removed per rule",
        "",
        "Share of posts with at least one removal by the rule, and removed lines per post.",
        "",
    ]
    rows = []
    for (plat, split), g in groups:
        per = [Counter(rs) for rs in g.removed_rules]
        cells = [
            f"{pct(sum(1 for c in per if c[r]) / len(g))} ({sum(c[r] for c in per) / len(g):.2f})"
            for r in RULES
        ]
        rows.append([plat, split, pct((g.n_lines_removed > 0).mean()), *cells])
    L += md_table(["Platform", "Split", "Any removal", *RULES], rows)
    L += [
        "",
        "Disclosure and coupon lines are never removed (property-tested). Lines that carry "
        "commercial links (marketplace, affiliate, payment, shop) are kept and typed.",
    ]

    L += ["", "## Hashtags (mean per post)", ""]
    rows = [
        [
            plat,
            split,
            f"{g.n_hashtags.mean():.2f}",
            f"{g.n_hashtags_disclosure.mean():.2f}",
            f"{g.n_hashtags_generic.mean():.2f}",
            f"{g.n_hashtags_content.mean():.2f}",
            f"{g.tags_kept_256.mean():.2f}",
        ]
        for (plat, split), g in groups
    ]
    L += md_table(
        ["Platform", "Split", "All", "Disclosure", "Generic", "Content", "In Tags section (256)"],
        rows,
    )

    L += ["", "## Links", ""]
    rows, all_links = [], []
    for (plat, split), g in groups:
        links = [lk for ls in g.links for lk in ls]
        all_links += links
        n = len(links) or 1
        src = Counter(lk["source"] for lk in links)
        types = Counter(lk["type"] for lk in links)
        rows.append(
            [
                plat,
                split,
                f"{len(links):,}",
                pct(1 - src["fallback"] / n),
                pct(types["shortener"] / n),
                pct(1 - types["other"] / n),
                pct(sum(lk["affiliate"] for lk in links) / n),
            ]
        )
    L += md_table(
        [
            "Platform",
            "Split",
            "Links",
            "Typed (list or pattern)",
            "Shortened",
            "Not `other`",
            "Affiliate-flagged",
        ],
        rows,
    )
    typed = 1 - Counter(lk["source"] for lk in all_links)["fallback"] / max(1, len(all_links))
    L += [
        "",
        f"**Typed-link coverage, all posts: {pct(typed)}** (target ≥ {pct(TARGET_LINK_COVERAGE)}: "
        f"{'met' if typed >= TARGET_LINK_COVERAGE else '**not met**'}). The committed list holds only domains "
        "used by ≥ 5 train creators plus public platforms; the rest are creator-owned or rare domains "
        "typed by path patterns or left `other`. Shortener services are typed `shortener` "
        "(never expanded).",
    ]
    shapes = Counter(lk.get("shape", "") for lk in all_links if lk["source"] == "fallback")
    L += [
        "",
        "Untyped remainder by URL shape (TLD class | path depth | query); no domain names:",
        "",
    ]
    L += md_table(
        ["URL shape", "Links"], [[k or "unknown", f"{v:,}"] for k, v in shapes.most_common()]
    )

    L += ["", "## Gate and empty bodies", ""]
    rows = [
        [
            plat,
            split,
            pct(g.gate_unclear.mean()),
            pct(g.body_empty.mean()),
            f"{int((g.body_empty & ~g.gate_unclear).sum()):,}",
        ]
        for (plat, split), g in groups
    ]
    L += md_table(
        [
            "Platform",
            "Split",
            "gate_unclear",
            "body_empty",
            "body_empty with content tags (not gated)",
        ],
        rows,
    )
    be = f[f.body_empty & ~f.gate_unclear]
    cats = (
        be[be.category_state == "labeled"]
        .groupby(["split", "category"])
        .size()
        .reset_index(name="n")
    )
    L += [
        "",
        "How body-empty posts with content tags are labelled (category, top 5 per split):",
        "",
    ]
    rows = []
    for split, g in cats.groupby("split"):
        top = g.sort_values("n", ascending=False).head(5)
        rows.append(
            [
                split,
                f"{int(g.n.sum()):,}",
                ", ".join(f"`{c}` {n}" for c, n in zip(top.category, top.n, strict=True)),
            ]
        )
    L += md_table(["Split", "Posts", "Top categories"], rows)

    L += ["", "## Signal checks", ""]
    com = f[f.commercial_intent.isin(COMMERCIAL_LABELS)]
    rows = []
    for (plat, label), g in com.groupby(["platform", "commercial_intent"]):
        feat = (
            g.disclosure_present
            | g.affiliate_flag
            | g.coupon_present
            | (g.n_links_affiliate + g.n_links_marketplace > 0)
        )
        rows.append(
            [plat, label, f"{len(g):,}", pct(feat.mean())]
            + [
                pct(
                    sum(
                        signal_in_text(
                            r, getattr(r, f"model_input_{n}"), disclosure_res, coupon_res, cfg
                        )
                        for r in g[feat].itertuples(index=False)
                    )
                    / max(1, feat.sum())
                )
                for n in (128, 256, 512)
            ]
        )
    L += md_table(
        [
            "Platform",
            "Label",
            "Posts",
            "Signal in features (disclosure / affiliate / coupon / shop link)",
            "…of those, also in model input 128",
            "256",
            "512",
        ],
        rows,
    )
    L += [
        "",
        "A commercial post without any signal is a labelling or caption limit, not a preprocessing loss: "
        "disclosure and coupon lines and commercial links are never removed. A signal missing from the "
        "model input is lost to head truncation (it sits late in a long caption); the features keep it.",
    ]

    kw = category_keywords()
    priv = private.set_index("post_id")
    rows, chapter, by_rule = [], {}, Counter()
    for (plat, split), g in groups:
        g = g[g.category_state == "labeled"]
        only_removed = any_match = only_chapter = 0
        for pid, cat, body, tags in zip(
            g.post_id, g.category, g.body_clean, g.tags_section, strict=True
        ):
            pats = kw.get(cat)
            if not pats:
                continue
            kept = body + " " + " ".join(tags)
            lines = priv.at[pid, "removed_lines"]
            in_kept = any(p.search(kept) for p in pats)
            hit_rules = {d["rule"] for d in lines if any(p.search(d["text"]) for p in pats)}
            any_match += in_kept or bool(hit_rules)
            if hit_rules and not in_kept:
                only_removed += 1
                by_rule.update(hit_rules)
                only_chapter += "timestamp_chapter" in hit_rules
        rows.append(
            [
                plat,
                split,
                f"{any_match:,}",
                f"{only_removed:,}",
                pct(only_removed / max(1, any_match)),
            ]
        )
        if plat == "YOUTUBE":
            chapter[split] = (only_chapter, len(g))
    L += [
        "",
        "Category keywords (the d1 subject-tag regexes of the labelled category) found **only** in removed lines "
        "(not in the kept body nor in the Tags section):",
        "",
    ]
    L += md_table(
        ["Platform", "Split", "Posts with a keyword", "Only in removed lines", "Rate"], rows
    )
    L += ["", "By removing rule (a post can count under more than one):", ""]
    L += md_table(["Rule", "Posts"], [[r, f"{n:,}"] for r, n in by_rule.most_common()])
    n_only = sum(v[0] for v in chapter.values())
    n_yt = sum(v[1] for v in chapter.values()) or 1
    rate = n_only / n_yt
    L += [
        "",
        "### Chapter-title decision",
        "",
        "Rule: if a category keyword appears **only** in removed chapter lines for more than 2% of "
        "YouTube train/validation posts, the default becomes `titles_one_line` (strip timestamps, keep "
        "chapter titles as one line) and `remove` becomes the Phase 6 ablation.",
        "",
    ]
    L += md_table(
        ["Split", "YouTube posts (labelled category)", "Keyword only in chapter lines", "Rate"],
        [[s_, f"{n:,}", f"{o:,}", pct(o / max(1, n))] for s_, (o, n) in sorted(chapter.items())]
        + [["train + validation", f"{n_yt:,}", f"{n_only:,}", pct(rate)]],
    )
    L += [
        "",
        f"**Decision: `{cfg['chapter_mode']}`** ({pct(rate)} {'>' if rate > 0.02 else '≤'} 2%). "
        f"The other mode stays available as the config switch `chapter_mode` for Phase 6.",
    ]
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--features", required=True, type=Path)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--handcheck-csv", type=Path, help="filled handcheck_v1.csv")
    args = parser.parse_args(argv)
    f = pd.read_parquet(args.features / FEATURES_FILE)
    private = pd.read_parquet(args.features / PRIVATE_FILE)
    labels = load_dataset(args.dataset)[
        ["post_id", "category", "category_state", "commercial_intent"]
    ]
    manifest = json.loads((args.features / "manifest.json").read_text())
    hc = pd.read_csv(args.handcheck_csv) if args.handcheck_csv else None
    args.out.write_text(build_report(f, labels, private, manifest, hc))
    print(json.dumps({"report": str(args.out), "rows": len(f)}))


if __name__ == "__main__":
    main()
