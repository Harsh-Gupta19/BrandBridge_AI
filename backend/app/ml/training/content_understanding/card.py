"""Dataset card for dataset_v1: aggregated counts only (never captions; test as counts only).

    python -m app.ml.training.content_understanding.card \
        --data ../data/content_understanding/dataset_v1 \
        --out ../docs/ml/content-understanding/dataset_v1_card.md

The sealed test file is never opened: test rows are rebuilt in memory from the frozen local
database with the same code as the export, and checked against the manifest (row count and
post-id digest) before any count is used.
"""

import argparse
import hashlib
from collections import Counter
from datetime import UTC
from pathlib import Path
from typing import Any

import pandas as pd

from app.ml.training.content_understanding.dataset_io import (
    frame_sha256,
    load_dataset,
    read_manifest,
    split_parts,
)
from app.ml.training.content_understanding.dataset_rows import LABEL_COLUMNS, SPLITS
from app.ml.training.content_understanding.taxonomy import GATE_CATEGORY, load_taxonomy

MULTI = {"subject_tags", "editorial_format"}
TAXONOMY_KIND = {
    "category": "category",
    "subcategory": "subcategory",
    "subject_tags": "subject_tag",
    "editorial_format": "editorial_format",
    "intent": "intent",
    "commercial_intent": "commercial_intent",
    "language": "language",
}
SUPPORT = {"train_posts": 50, "train_creators": 10, "eval_posts": 20, "eval_creators": 5}
HELD_OUT = {
    "subcategory": "food_and_cooking__restaurants_and_eating_out",
    "subject_tags": "street_food",
    "editorial_format": "comparison",
}
HELD_OUT_MIN = {"train": 200, "validation": 50, "creators": 10}
GROUPS = [
    ("YOUTUBE", "PUBLIC_OBSERVABLE", "YT"),
    ("INSTAGRAM", "PUBLIC_OBSERVABLE", "IG pub"),
    ("INSTAGRAM", "SYNTHETIC", "IG syn"),
]


def post_id_digest(post_ids) -> str:
    return hashlib.sha256("\n".join(sorted(post_ids)).encode()).hexdigest()


def labeled_long(frame: pd.DataFrame, dim: str) -> pd.DataFrame:
    """One row per (post, label) for posts whose state for `dim` is labeled."""
    part = frame[frame[f"{dim}_state"] == "labeled"][
        ["post_id", "creator_pid", "split", "platform", "data_provenance", dim]
    ]
    if dim in MULTI:
        part = part.explode(dim)
    return part.rename(columns={dim: "label"}).dropna(subset=["label"])


def label_counts(frame: pd.DataFrame, dim: str) -> pd.DataFrame:
    """Long table: label × split × platform × provenance → posts, creators."""
    long = labeled_long(frame, dim)
    return (
        long.groupby(["label", "split", "platform", "data_provenance"])
        .agg(posts=("post_id", "nunique"), creators=("creator_pid", "nunique"))
        .reset_index()
        .assign(dimension=dim)
    )


def per_label_split(frame: pd.DataFrame, dim: str) -> dict[str, dict[str, dict[str, int]]]:
    long = labeled_long(frame, dim)
    out: dict[str, dict[str, dict[str, int]]] = {}
    for (label, split), g in long.groupby(["label", "split"]):
        out.setdefault(label, {})[split] = {
            "posts": g["post_id"].nunique(),
            "creators": g["creator_pid"].nunique(),
        }
    return out


def support_status(stats: dict[str, dict[str, int]]) -> dict[str, Any]:
    def get(split, key):
        return stats.get(split, {}).get(key, 0)

    trainable = (
        get("train", "posts") >= SUPPORT["train_posts"]
        and get("train", "creators") >= SUPPORT["train_creators"]
    )
    measurable = all(
        get(s, "posts") >= SUPPORT["eval_posts"] and get(s, "creators") >= SUPPORT["eval_creators"]
        for s in ("validation", "test")
    )
    return {"trainable": trainable, "measurable": measurable}


def support_policy(frame: pd.DataFrame) -> dict[str, Any]:
    """Per dimension: labels with their trainable / measurable status and posts / creators per split.

    Category `unclear` (the gate label) and intent `unclear` are not head classes and are left out.
    """
    out: dict[str, Any] = {"policy": SUPPORT, "dimensions": {}}
    for dim in LABEL_COLUMNS:
        stats = per_label_split(frame, dim)
        labels = [
            x
            for x in taxonomy_order(dim)
            if not (dim in ("category", "intent") and x == GATE_CATEGORY)
        ]
        out["dimensions"][dim] = {
            x: {
                **support_status(stats.get(x, {})),
                **{s: stats.get(x, {}).get(s, {"posts": 0, "creators": 0}) for s in SPLITS},
            }
            for x in labels
        }
    return out


def md_table(header: list[str], rows: list[list[Any]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join(["---"] * len(header)) + "|"]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return lines


def taxonomy_order(dim: str) -> list[str]:
    kind = TAXONOMY_KIND[dim]
    return [t["id"] for t in load_taxonomy()["terms"] if t["kind"] == kind]


def build_card(frame: pd.DataFrame, manifest: dict[str, Any], extras: dict[str, Any]) -> str:
    """Render the card from all rows (train, validation and test) as aggregates only."""
    L: list[str] = []
    files = manifest["files"]
    L += [
        "# dataset_v1 — dataset card",
        "",
        "Research only (see [PLAN.md](PLAN.md)). Aggregated counts; no captions. Test is shown "
        "as counts only and the test file stays sealed until the Phase 9 one-time test run.",
        "",
        "## Identity",
        "",
    ]
    L += md_table(
        ["Item", "Value"],
        [
            ["Exported at (UTC)", manifest["exported_at"]],
            ["Git commit", f"`{manifest['git_sha']}` (dirty: {manifest['git_dirty']})"],
            ["Source", manifest["source"]],
            ["Split", manifest["split_source"]],
            [
                "Field states",
                f"{manifest['field_state_version']} (run `{manifest['field_state_run_id']}`)",
            ],
            ["Taxonomy", f"`{manifest['taxonomy_file']}` sha256 `{manifest['taxonomy_sha256']}`"],
            ["Encoder (for later phases)", f"`{manifest['encoder']}`"],
            ["Creator ids", manifest["creator_ids"]],
        ]
        + [
            [
                f"`{n}`",
                f"{f['rows']:,} rows, sha256 `{f['sha256']}`"
                + (" (sealed)" if f["sealed"] else ""),
            ]
            for n, f in files.items()
        ],
    )

    # Overview
    L += ["", "## Posts and creators", ""]
    rows = []
    for s in SPLITS:
        part = frame[frame["split"] == s]
        cells = [s, f"{part['creator_pid'].nunique():,}"]
        for plat, prov, _ in GROUPS:
            cells.append(
                f"{((part['platform'] == plat) & (part['data_provenance'] == prov)).sum():,}"
            )
        cells.append(f"{len(part):,}")
        rows.append(cells)
    L += md_table(
        ["Split", "Creators with annotated posts", *[g[2] for g in GROUPS], "Posts"], rows
    )
    L += [
        "",
        "YT = YouTube (all public), IG pub = public Instagram, IG syn = synthetic Instagram. "
        "Platform and provenance are confounded: Instagram is mostly synthetic, so every "
        "Instagram result must say so.",
        "",
        "**Profile-split creators (all):** "
        + ", ".join(f"{k} {v:,}" for k, v in extras.get("profile_creators", {}).items())
        + ".",
        "",
        f"**Test-creator coverage:** {frame[frame['split'] == 'test']['creator_pid'].nunique():,} of "
        f"{extras['test_creators_total']:,} profile-test creators have at least one annotated test post "
        f"({extras['test_creators_with_posts']:,} test creators have any post).",
    ]

    # Label source
    L += ["", "## Label source", ""]
    src = frame.groupby(["split", "label_source"]).size().unstack(fill_value=0)
    pre = frame.groupby(["split", "label_source_pre_freeze"]).size().unstack(fill_value=0)
    L += md_table(
        [
            "Split",
            "imported (`label_source`)",
            "AI-finalised (`label_source`)",
            "imported (`label_source_pre_freeze`)",
            "AI-finalised (`label_source_pre_freeze`)",
        ],
        [
            [
                s,
                f"{src.loc[s].get('imported', 0):,}",
                f"{src.loc[s].get('ai', 0):,}",
                f"{pre.loc[s].get('imported', 0):,}",
                f"{pre.loc[s].get('ai', 0):,}",
            ]
            for s in SPLITS
        ],
    )
    L += [
        "",
        "AI-finalised and imported labels count equally (weight 1.0). AI-finalised is not human "
        f"verification. The C041 step re-labelled {extras['c041_status_changed']} imported rows as "
        "AI-finalised (the second-pass writer's rule); `label_source_pre_freeze` keeps each post's "
        "source before the freeze prep, and the earlier versions are kept in history.",
    ]

    # Field states
    L += ["", "## Field states and masks", ""]
    srows = []
    for dim in LABEL_COLUMNS:
        g = frame.groupby([f"{dim}_state", f"{dim}_mask_reason"], dropna=False)["split"]
        for (state, reason), splits in g:
            c = Counter(splits)
            srows.append(
                [
                    dim,
                    state,
                    reason if isinstance(reason, str) else "—",
                    *[f"{c.get(s, 0):,}" for s in SPLITS],
                ]
            )
    L += md_table(["Dimension", "State", "Mask reason", *SPLITS], srows)
    L += [
        "",
        "`labeled` is used for training and scoring; `not_annotated` is masked for that dimension; "
        "`reviewed_empty` (tags, formats) is kept but never used as a negative: tags and formats "
        "are positives-only. Category `unclear` is labeled as the gate label: excluded from "
        "14-class training and scoring, used only to evaluate the gate.",
        "",
        "**Gate label `unclear` (category):** "
        + ", ".join(
            f"{sp} {int(((frame['split'] == sp) & (frame['category'] == GATE_CATEGORY)).sum()):,}"
            for sp in SPLITS
        )
        + ".",
    ]

    # Support policy
    L += [
        "",
        "## Support policy",
        "",
        f"Trainable: ≥{SUPPORT['train_posts']} train posts from ≥{SUPPORT['train_creators']} creators. "
        f"Measurable: ≥{SUPPORT['eval_posts']} posts from ≥{SUPPORT['eval_creators']} creators in "
        "validation **and** in test. Trainable but not measurable: trained, reported as low "
        "support, left out of headline macro-F1.",
        "",
    ]
    summary_rows, low = [], []
    for dim in LABEL_COLUMNS:
        stats = per_label_split(frame, dim)
        labels = [x for x in taxonomy_order(dim) if not (dim == "category" and x == GATE_CATEGORY)]
        status = {x: support_status(stats.get(x, {})) for x in labels}
        tr = sum(v["trainable"] for v in status.values())
        ms = sum(v["trainable"] and v["measurable"] for v in status.values())
        summary_rows.append([dim, len(labels), tr, len(labels) - tr, ms, tr - ms])
        for x, v in status.items():
            if not (v["trainable"] and v["measurable"]):
                st = stats.get(x, {})
                low.append(
                    [
                        dim,
                        f"`{x}`",
                        "trainable" if v["trainable"] else "evaluated-only",
                        *[
                            f"{st.get(s, {}).get('posts', 0)} / {st.get(s, {}).get('creators', 0)}"
                            for s in SPLITS
                        ],
                    ]
                )
    L += md_table(
        [
            "Dimension",
            "Labels",
            "Trainable",
            "Evaluated-only",
            "Trainable + measurable",
            "Trainable, low support",
        ],
        summary_rows,
    )
    L += ["", "### Labels below the policy (posts / creators per split)", ""]
    L += md_table(["Dimension", "Label", "Status", *SPLITS], low)

    # Held-out labels
    L += ["", "## Extensibility held-out labels", ""]
    hrows = []
    for dim, label in HELD_OUT.items():
        st = per_label_split(frame, dim).get(label, {})
        tr, va, te = (st.get(s, {"posts": 0, "creators": 0}) for s in SPLITS)
        ok = (
            tr["posts"] >= HELD_OUT_MIN["train"]
            and va["posts"] >= HELD_OUT_MIN["validation"]
            and min(tr["creators"], va["creators"]) >= HELD_OUT_MIN["creators"]
        )
        hrows.append(
            [
                dim,
                f"`{label}`",
                f"{tr['posts']} / {tr['creators']}",
                f"{va['posts']} / {va['creators']}",
                f"{te['posts']} / {te['creators']}",
                "yes" if ok else "**no**",
            ]
        )
    L += md_table(
        [
            "Dimension",
            "Label",
            "Train posts / creators",
            "Validation posts / creators",
            "Test posts / creators",
            f"≥{HELD_OUT_MIN['train']} train, ≥{HELD_OUT_MIN['validation']} val, ≥{HELD_OUT_MIN['creators']} creators",
        ],
        hrows,
    )

    # Prose groups
    L += ["", "## Prose groups (exact prose after hashtag removal)", ""]
    g = frame[frame["prose_group_id"].notna()]
    sizes = g.groupby("prose_group_id").size()
    rep = sizes[sizes > 1]
    prows = [
        [
            "Posts with prose / without (hashtag-only or empty)",
            f"{len(g):,} / {len(frame) - len(g):,}",
        ],
        ["Prose groups / repeated groups", f"{sizes.size:,} / {rep.size:,}"],
        ["Posts in repeated groups", f"{int(rep.sum()):,}"],
        [
            "Groups annotated in more than one split (posts)",
            f"{g[g['prose_crosses_splits_dataset']]['prose_group_id'].nunique():,} ({int(g['prose_crosses_splits_dataset'].sum()):,})",
        ],
        [
            "Posts whose prose crosses splits among ALL posts (annotated or not)",
            f"{int(frame['prose_crosses_splits_all_posts'].sum()):,}",
        ],
    ]
    for s in ("validation", "test"):
        part = frame[frame["split"] == s]
        prows.append(
            [
                f"{s} posts whose prose is also annotated in train",
                f"{int(part['prose_seen_in_train'].sum()):,} of {len(part):,}",
            ]
        )
    L += md_table(["Item", "Count"], prows)
    L += [
        "",
        "Training uses `sample_weight` = 1/n within (prose group, split). Cross-split groups are flagged, not moved; they are excluded from the prose-unseen slice.",
    ]

    # published_at / has_title
    L += ["", "## published_at and has_title", ""]
    pub = (
        frame.groupby(["platform", "data_provenance", "split", "published_at_status"])
        .size()
        .unstack(fill_value=0)
    )
    prow = []
    for idx, r in pub.iterrows():
        prow.append([*idx, *[f"{int(r.get(k, 0)):,}" for k in ("valid", "missing", "invalid")]])
    L += md_table(["Platform", "Provenance", "Split", "valid", "missing", "invalid"], prow)
    yt = frame[frame["platform"] == "YOUTUBE"]
    L += [
        "",
        "Invalid = before the platform's launch or after the export time.",
        "",
        f"**has_title (YouTube):** {int(yt['has_title'].sum()):,} of {len(yt):,}. No annotated post stores "
        "a title (`metrics_json.title` is absent), so the caption is the description only; "
        "posts the app syncs later put the title first.",
    ]

    # Label-noise notes and other notes
    L += ["", "## Label-noise notes (not fixed: annotation is closed)", ""]
    L += md_table(["Note", "Count"], extras["noise_rows"])
    L += ["", "## Other notes", ""]
    L += [f"- {n}" for n in extras["notes"]]
    return "\n".join(L) + "\n"


def noise_rows(frame: pd.DataFrame, pairs: list[tuple[str, str]]) -> list[list[Any]]:
    rows = []
    dup = 0
    for tag, sub in pairs:
        dup += int(
            frame.apply(
                lambda r, t=tag, s=sub: (
                    r["subcategory"] == s
                    and t in (r["subject_tags"] if r["subject_tags"] is not None else [])
                ),
                axis=1,
            ).sum()
        )
    rows.append(
        [
            f"Posts whose subject tag repeats their subcategory ({len(pairs)} pairs: "
            + ", ".join(f"`{t}`~`{s}`" for t, s in pairs)
            + ")",
            f"{dup:,}",
        ]
    )
    g = frame[frame["prose_group_id"].notna()]
    rep_ids = g.groupby("prose_group_id").size()
    rep = g[g["prose_group_id"].isin(rep_ids[rep_ids > 1].index)]
    for dim in (
        "category",
        "subcategory",
        "subject_tags",
        "editorial_format",
        "intent",
        "language",
        "commercial_intent",
    ):
        lab = rep[rep[f"{dim}_state"] == "labeled"]
        key = lab[dim].map(
            lambda v: (
                ",".join(sorted(v)) if isinstance(v, (list, tuple)) or hasattr(v, "tolist") else v
            )
        )
        n = lab.assign(k=key).groupby("prose_group_id")["k"].nunique()
        note = " (hashtags can change it; for information)" if dim == "commercial_intent" else ""
        rows.append(
            [
                f"Repeated prose groups with conflicting {dim} labels{note}",
                f"{int((n > 1).sum()):,}",
            ]
        )
    return rows


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--counts-csv", type=Path)
    parser.add_argument(
        "--support-json", type=Path, help="write the support-policy result (labels + counts)"
    )
    parser.add_argument(
        "--notes", type=Path, help="JSON with extra notes and tag/subcategory pairs"
    )
    args = parser.parse_args(argv)

    import json
    from datetime import datetime

    from sqlalchemy import create_engine, text

    from app.core.config import settings
    from app.ml.training.content_understanding.dataset_rows import build_rows
    from app.ml.training.content_understanding.export import read_records
    from app.ml.training.content_understanding.pseudonym import load_or_create_salt

    manifest = read_manifest(args.data)
    load_dataset(args.data)  # checks the train/validation file against the manifest
    engine = create_engine(settings.database_url)
    with engine.connect() as conn:
        records = read_records(conn)
        totals = conn.execute(
            text(
                "SELECT count(*) FILTER (WHERE ml_split='test'), count(*) FILTER (WHERE "
                "ml_split='train'), count(*) FILTER (WHERE ml_split='validation'), count(*) FILTER (WHERE "
                "ml_split='test' AND EXISTS (SELECT 1 FROM creator_content_items p "
                "WHERE p.creator_id=cp.id)) FROM creator_profiles cp"
            )
        ).one()
    exported_at = datetime.fromisoformat(manifest["exported_at"]).astimezone(UTC)
    frame = pd.DataFrame(build_rows(records, load_or_create_salt(), exported_at))
    # The sealed test file is never opened: the rebuilt rows must serialise to the exact
    # bytes recorded in the manifest, for both files.
    for name, part in split_parts(frame).items():
        if frame_sha256(part) != manifest["files"][name]["sha256"]:
            raise SystemExit(f"Rebuilt rows differ from {name}; the database changed after export")
    extra = json.loads(args.notes.read_text()) if args.notes else {}
    pairs = [tuple(p) for p in extra.get("tag_subcategory_pairs", [])]
    extras = {
        "test_creators_total": totals[0],
        "test_creators_with_posts": totals[3],
        "profile_creators": {"train": totals[1], "validation": totals[2], "test": totals[0]},
        "c041_status_changed": extra.get("c041_status_changed", "n/a"),
        "noise_rows": noise_rows(frame, pairs),
        "notes": extra.get("notes", []),
    }
    args.out.write_text(build_card(frame, manifest, extras))
    if args.support_json:
        args.support_json.write_text(json.dumps(support_policy(frame), indent=1) + "\n")
    if args.counts_csv:
        counts = pd.concat([label_counts(frame, d) for d in LABEL_COLUMNS])
        counts.to_csv(args.counts_csv, index=False)
    print(json.dumps({"card": str(args.out), "rows": len(frame), "files_match_manifest": True}))


if __name__ == "__main__":
    main()
