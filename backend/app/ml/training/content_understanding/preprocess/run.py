"""Build preprocess_v2 features for TRAIN + VALIDATION (test only in the Phase 9 script).

    OUTPUT01_ENCODER_DIR=<pinned encoder folder> python -m \
        app.ml.training.content_understanding.preprocess.run \
        --dataset ../data/content_understanding/dataset_v1 \
        --out ../data/content_understanding/features/preprocess_v2

Learned assets (segmenter counts, generic-tag candidates, domain stats, hashtag prior) come from
train rows only. Writes features_trainval.parquet (no handles, no removed text),
features_private.parquet (raw handles, removed lines), artifacts/ and manifest.json.
"""

import argparse
import gzip
import json
import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import yaml

from app.ml.training.content_understanding.dataset_io import (
    MANIFEST_FILE,
    TRAINVAL_FILE,
    load_dataset,
    read_manifest,
    sha256_file,
)
from app.ml.training.content_understanding.preprocess import (
    STOPLIST_FILE,
    VERSION,
    learn,
    load_assets,
    preprocess_post,
    reviewed_generic_tags,
)
from app.ml.training.content_understanding.preprocess.hashtags import CONTENT, extract
from app.ml.training.content_understanding.preprocess.text import normalise
from app.ml.training.content_understanding.preprocess.tokenizer import PinnedTokenizer
from app.ml.training.content_understanding.taxonomy import trained_category_ids

FEATURES_FILE = "features_trainval.parquet"
PRIVATE_FILE = "features_private.parquet"


def train_category(row) -> str | None:
    return row["category"] if row["category_state"] == "labeled" else None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    if (args.out / MANIFEST_FILE).exists():
        raise SystemExit(f"{args.out} already holds features; write a new version instead")
    repo = Path(__file__).resolve().parents[6]

    def git(*a: str) -> str:
        return subprocess.run(["git", *a], cwd=repo, capture_output=True, text=True).stdout.strip()

    git_sha, git_dirty = git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))
    art = args.out / "artifacts"
    art.mkdir(parents=True, exist_ok=True)

    data = load_dataset(args.dataset)  # train + validation only; test stays sealed
    train = data[data["split"] == "train"]
    tok = PinnedTokenizer.from_env()
    cfg_probe = load_assets(tok, {}, generic_extra=[])
    cfg = cfg_probe.cfg
    categories = trained_category_ids()

    counts = learn.unigram_counts(train["caption"], cfg["segmenter"]["min_count"])
    with gzip.open(art / "unigram_counts_v1.json.gz", "wt") as f:
        json.dump(counts, f, sort_keys=True)

    # Generic-tag candidates from train, with the seed list only.
    seed = load_assets(tok, counts, generic_extra=[])
    pre = []
    for r in train.itertuples(index=False):
        ts = extract(normalise(r.caption), list(r.stored_hashtags), seed.tags)
        pre.append(
            {
                "content_tags": [t for t in ts.ordered if ts.classes[t] == CONTENT],
                "tags": list(ts.ordered),
                "creator_pid": r.creator_pid,
                "category": r.category if r.category_state == "labeled" else None,
            }
        )
    candidates = learn.generic_candidates(pre, categories, cfg["generic_learning"])
    stoplist = {
        "version": "hashtag_stoplist_v1",
        "source": "dataset_v1 train split",
        "thresholds": cfg["generic_learning"],
        "note": "Candidates only. Set reviewed=true (and generic=false to reject) after review; "
        "only reviewed generic tags are applied.",
        "candidates": candidates,
    }
    target = (
        STOPLIST_FILE
        if not STOPLIST_FILE.exists()
        else art / "hashtag_stoplist_candidates_rerun.json"
    )
    target.write_text(json.dumps(stoplist, indent=1, ensure_ascii=False) + "\n")

    lang_cfg = cfg["language_hashtags"]
    lang_tags = learn.language_hashtags(
        pre, lang_cfg["names"], lang_cfg["min_posts"], lang_cfg["min_creators"]
    )
    (art / "language_hashtags_v1.json").write_text(
        json.dumps(lang_tags, indent=1, ensure_ascii=False) + "\n"
    )
    # seed + reviewed generic tags; language tags from train (feature for the language model only)
    assets = load_assets(tok, counts, language_tags=[t["tag"] for t in lang_tags])
    rows, private = [], []
    for r in data.itertuples(index=False):
        out = preprocess_post(
            {"caption": r.caption, "stored_hashtags": list(r.stored_hashtags)}, assets
        )
        priv = out.pop("private")
        rows.append(
            {
                "post_id": r.post_id,
                "creator_pid": r.creator_pid,
                "split": r.split,
                "platform": r.platform,
                "data_provenance": r.data_provenance,
                **out,
            }
        )
        private.append({"post_id": r.post_id, "split": r.split, **priv})
    feats = pd.DataFrame(rows)

    labels = data.set_index("post_id")
    prior_rows = [
        {
            "post_id": p,
            "creator_pid": c,
            "content_tags": list(t),
            "category": train_category(labels.loc[p]),
        }
        for p, c, t in zip(feats.post_id, feats.creator_pid, feats.hashtags_content, strict=True)
    ]
    tr = [p for p, s in zip(prior_rows, feats.split, strict=True) if s == "train"]
    va = [p for p, s in zip(prior_rows, feats.split, strict=True) if s != "train"]
    prior, table = learn.hashtag_prior(tr, va, categories, cfg["hashtag_prior"])
    pd.DataFrame(
        [{"post_id": p, "prior": v, "prior_n_tags": n} for p, (v, n) in prior.items()]
    ).to_parquet(art / "hashtag_prior_v1.parquet", index=False)
    (art / "hashtag_prior_table_v1.json").write_text(
        json.dumps({"categories": categories, "tags": table}) + "\n"
    )

    train_links = [
        {"links": lk, "creator_pid": c}
        for lk, c, s in zip(feats.links, feats.creator_pid, feats.split, strict=True)
        if s == "train"
    ]
    (art / "link_domains_top200_local.yaml").write_text(
        "# LOCAL ONLY (git-ignored): train top-200 link domains, incl. creator-owned ones.\n"
        + yaml.safe_dump(learn.domain_stats(train_links), sort_keys=False, allow_unicode=True)
    )

    feats.sort_values("post_id").to_parquet(args.out / FEATURES_FILE, index=False)
    pd.DataFrame(private).sort_values("post_id").to_parquet(args.out / PRIVATE_FILE, index=False)

    ds_manifest = read_manifest(args.dataset)
    manifest = {
        "preprocess_version": VERSION,
        "built_at": datetime.now(UTC).isoformat(),
        "dataset": {
            "version": ds_manifest["dataset_version"],
            "trainval_sha256": ds_manifest["files"][TRAINVAL_FILE]["sha256"],
            "manifest_sha256": sha256_file(args.dataset / MANIFEST_FILE),
        },
        "splits": dict(Counter(feats.split)),
        "config_sha256": assets.config_sha256,
        "link_domains_sha256": assets.domains_sha256,
        "hashtag_stoplist": {
            "file": STOPLIST_FILE.name,
            "sha256": sha256_file(STOPLIST_FILE),
            "candidates": len(candidates),
            "applied_reviewed": len(reviewed_generic_tags()),
        },
        "tokenizer_sha256": tok.sha256,
        "language_hashtags": len(lang_tags),
        "files": {
            p.name: sha256_file(p)
            for p in [args.out / FEATURES_FILE, args.out / PRIVATE_FILE, *sorted(art.iterdir())]
        },
        "learned_from": "train split only",
        "git_sha": git_sha,
        "git_dirty_at_start": git_dirty,
    }
    (args.out / MANIFEST_FILE).write_text(json.dumps(manifest, indent=2) + "\n")
    print(
        json.dumps(
            {
                "rows": len(feats),
                "splits": manifest["splits"],
                "generic_candidates": len(candidates),
                "gate_rate": round(float(feats.gate_unclear.mean()), 4),
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
