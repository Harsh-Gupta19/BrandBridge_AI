"""Hand-check sheet for preprocess_v2: TRAIN posts only, stratified, pseudonymised.

    OUTPUT01_ENCODER_DIR=... python -m app.ml.training.content_understanding.preprocess.handcheck \
        --dataset ../data/content_understanding/dataset_v1 \
        --features ../data/content_understanding/features/preprocess_v2 \
        --out ../data/content_understanding/handcheck

Writes handcheck_v1.html (raw vs cleaned, removed lines with rule names, model input, hashtag
classes), handcheck_v1.csv (post_ref, verdict, note: for you to fill) and handcheck_v1_key.csv
(post_ref -> post_id, local only). @handles show as @user; URLs show as their link type.
"""

import argparse
import hashlib
import html
from collections import defaultdict
from pathlib import Path

import pandas as pd

from app.ml.training.content_understanding.dataset_io import load_dataset
from app.ml.training.content_understanding.preprocess import load_assets
from app.ml.training.content_understanding.preprocess.run import FEATURES_FILE
from app.ml.training.content_understanding.preprocess.text import (
    HANDLE,
    URL,
    normalise,
    split_lines,
)
from app.ml.training.content_understanding.preprocess.tokenizer import PinnedTokenizer

QUOTA = {"YOUTUBE": 100, "INSTAGRAM": 50}
VERDICTS = "OK / over_removed / under_removed"


def stratified(frame: pd.DataFrame, n: int, seed: str) -> pd.DataFrame:
    """Round-robin over (length tertile, language, category) strata, deterministic order."""
    frame = frame.assign(
        len_bucket=pd.qcut(
            frame.chars_raw.rank(method="first"), 3, labels=["short", "medium", "long"]
        )
    )
    strata = defaultdict(list)
    for row in frame.itertuples(index=False):
        key = (row.len_bucket, row.language, row.category)
        strata[key].append(row)
    for key in strata:
        strata[key].sort(key=lambda r: hashlib.sha256((seed + r.post_id).encode()).hexdigest())
    keys = sorted(strata, key=lambda k: hashlib.sha256((seed + repr(k)).encode()).hexdigest())
    picked, depth = [], 0
    while len(picked) < n and any(len(strata[k]) > depth for k in keys):
        for k in keys:
            if len(strata[k]) > depth and len(picked) < n:
                picked.append(strata[k][depth])
        depth += 1
    return pd.DataFrame(picked)


def masked(line: str, assets) -> str:
    out = URL.sub(lambda m: f"⟨{assets.typer.classify(m[0]).type} link⟩", line)
    return HANDLE.sub("@user", out)


def card(ref: str, row, assets) -> str:
    lines = split_lines(normalise(row.caption))
    decisions = assets.rules.decide(lines)
    raw_html = []
    for d in decisions:
        text = html.escape(masked(d.text, assets))
        if d.rule:
            raw_html.append(f'<div class="rm"><span class="rule">{d.rule}</span>{text}</div>')
        elif d.protected:
            raw_html.append(
                f'<div class="pr"><span class="rule">protected: {d.protected}</span>{text}</div>'
            )
        else:
            raw_html.append(f"<div>{text}</div>")
    tags = (
        f"<b>disclosure</b> {html.escape(', '.join(row.hashtags_disclosure))}<br>"
        f"<b>generic</b> {html.escape(', '.join(row.hashtags_generic))}<br>"
        f"<b>content</b> {html.escape(', '.join(f'{t} → {s}' for t, s in zip(row.hashtags_content, row.content_tags_segmented, strict=True)))}"
    )
    meta = (
        f"{row.platform} · {row.split} · category <code>{row.category}</code> · language <code>{row.language}</code> · "
        f"gate {row.gate_unclear} · body_empty {row.body_empty} · truncated@256 {row.truncated_256}"
    )
    return f"""<section id="{ref}"><h2>{ref}</h2><p class="meta">{meta}</p>
<div class="cols"><div><h3>Raw (normalised; removed lines marked)</h3>{"".join(raw_html)}</div>
<div><h3>Cleaned body</h3><p>{html.escape(row.body_clean)}</p><h3>Model input (256)</h3><pre>{html.escape(row.model_input_256)}</pre>
<h3>Hashtags</h3><p>{tags}</p></div></div></section>"""


STYLE = """body{font:14px/1.45 system-ui,sans-serif;margin:16px;max-width:1300px}
section{border-top:2px solid #888;padding:8px 0 16px}.cols{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.rm{background:#fde2e2;text-decoration:line-through}.pr{background:#e2f5e2}.rule{font:11px monospace;background:#333;color:#fff;
padding:0 4px;margin-right:6px;text-decoration:none;display:inline-block}pre{white-space:pre-wrap;background:#f4f4f4;padding:6px}
.meta{color:#555}@media (prefers-color-scheme:dark){body{background:#151515;color:#ddd}.rm{background:#5a2626}.pr{background:#24452a}pre{background:#222}}
@media (max-width:800px){.cols{grid-template-columns:1fr}}"""


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--features", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    data = load_dataset(args.dataset, ("train",))[["post_id", "caption", "category", "language"]]
    feats = pd.read_parquet(args.features / FEATURES_FILE)
    train = feats[feats.split == "train"].merge(data, on="post_id")
    assets = load_assets(PinnedTokenizer.from_env(), {})
    sample = pd.concat(
        [stratified(train[train.platform == p], n, "handcheck_v1") for p, n in QUOTA.items()]
    )
    refs = [f"h{i:03d}" for i in range(1, len(sample) + 1)]
    args.out.mkdir(parents=True, exist_ok=True)
    body = "".join(
        card(ref, row, assets)
        for ref, row in zip(refs, sample.itertuples(index=False), strict=True)
    )
    (args.out / "handcheck_v1.html").write_text(
        f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>preprocess_v2 hand-check</title>"
        f"<style>{STYLE}</style><h1>preprocess_v2 hand-check ({len(sample)} train posts)</h1>"
        f"<p>Verdicts go in handcheck_v1.csv: {VERDICTS}. Handles show as @user, URLs as their link type.</p>{body}"
    )
    pd.DataFrame(
        {"post_ref": refs, "platform": sample.platform.values, "verdict": "", "note": ""}
    ).to_csv(args.out / "handcheck_v1.csv", index=False)
    pd.DataFrame({"post_ref": refs, "post_id": sample.post_id.values}).to_csv(
        args.out / "handcheck_v1_key.csv", index=False
    )
    print(
        {
            "posts": len(sample),
            "by_platform": sample.platform.value_counts().to_dict(),
            "out": str(args.out),
        }
    )


if __name__ == "__main__":
    main()
