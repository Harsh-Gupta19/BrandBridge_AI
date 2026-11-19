"""Align completed frozen vectors to explicit Train/validation targets, read only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import regex

from .annotation_policy import POLICY
from .embedding_cache import canonical, verify_completion
from .reader import digest, verify_package
from .schema import HEADS, LABEL_FIELDS

KINDS = {h: ("subject_tag" if h == "subject_tags" else h) for h in HEADS}
MULTI = ("subject_tags", "editorial_format")


def taxonomy_info(taxonomy):
    labels = {h: [t["id"] for t in taxonomy["label_indexes"][KINDS[h]]] for h in HEADS}
    if [len(labels[h]) for h in HEADS] != [14, 74, 90, 16, 7]:
        raise ValueError("fixed taxonomy widths must be 14/74/90/16/7")
    terms = {(t["kind"], t["id"]): t for t in taxonomy["terms"]}
    parents = {
        h: np.array(
            [
                labels["category"].index(terms[(KINDS[h], label)]["parent_id"])
                if terms[(KINDS[h], label)]["parent_id"] is not None
                else -1
                for label in labels[h]
            ],
            dtype=np.int64,
        )
        for h in ("subcategory", "subject_tags")
    }
    return labels, parents


def prepare_targets(rows, taxonomy, split):
    if split not in ("train", "validation"):
        raise ValueError("head data permits Train/validation only")
    labels, parents = taxonomy_info(taxonomy)
    n = len(rows)
    data = {
        "rows": rows,
        "split": split,
        "labels": labels,
        "parents": parents,
        "y": {},
        "mask": {},
        "eligible": {},
        "human": {},
        "cleaner": {},
        "weak": {},
    }
    for h in HEADS:
        k = len(labels[h])
        multi = h in MULTI
        y = (
            np.zeros((n, k), dtype=np.float32)
            if multi
            else np.full(n, -1, dtype=np.int64)
        )
        mask = np.array([r[h + "_element_mask"] for r in rows], dtype=bool).reshape(
            n, k
        )
        eligible = np.array(
            [
                r[h + ("_train_eligible" if split == "train" else "_eval_eligible")]
                for r in rows
            ],
            dtype=bool,
        )
        for i, r in enumerate(rows):
            if r["split"] != split or r["gate_unclear"] or r["reason"]:
                raise ValueError("gated/excluded/mismatched row in model population")
            value = r[LABEL_FIELDS[h]]
            if value is None and multi and r[h + "_known"]:
                value = []  # v1.1 completed empty multi-label is negative supervision
            if value is None:
                if eligible[i]:
                    raise ValueError("unknown/empty target has supervision")
                continue
            values = value if multi else [value]
            if any(v not in labels[h] for v in values):
                raise ValueError("unknown taxonomy label")
            if multi:
                if len(values) != len(set(values)):
                    raise ValueError("duplicate multilabel target")
                for v in values:
                    y[i, labels[h].index(v)] = 1
            else:
                y[i] = labels[h].index(value)
            parent = r["category_v1"]
            parent_idx = (
                labels["category"].index(parent) if parent in labels["category"] else -1
            )
            if h in parents:
                for v in values:
                    home = parents[h][labels[h].index(v)]
                    if home >= 0 and parent_idx >= 0 and home != parent_idx:
                        raise ValueError(
                            "tag-parent or subcategory-parent conflict; cannot silently drop label"
                        )
                if h == "subcategory" and parent_idx < 0 and eligible[i]:
                    raise ValueError("missing true parent for supervised subcategory")
                expected = (parents[h] < 0) | (parents[h] == parent_idx)
                if np.any(mask[i] & ~expected):
                    raise ValueError("observation mask violates true-parent ownership")
            if eligible[i] and (not r[h + "_known"] or not mask[i].any()):
                raise ValueError("unknown head given eligible training/evaluation mask")
            if not multi and eligible[i] and not mask[i, int(y[i])]:
                raise ValueError("single-label target lacks observation mask")
            if multi and eligible[i] and np.any((y[i] > 0) & ~mask[i]):
                raise ValueError(
                    "positive label conflicts with observation/parent mask"
                )
        data["y"][h] = y
        data["mask"][h] = mask
        data["eligible"][h] = eligible
        data["human"][h] = np.array([r[h + "_human_eval_eligible"] for r in rows], bool)
        data["cleaner"][h] = np.array(
            [r[h + "_cleaner_proxy_eligible"] for r in rows], bool
        )
        data["weak"][h] = np.array(
            [
                "weak"
                in json.loads(r["label_provenance"])
                .get(h, {})
                .get("reference_status", "")
                .lower()
                for r in rows
            ],
            bool,
        )
    data["cell_weights"] = {}
    for h in HEADS:
        weights = np.asarray(
            [r[h + "_training_cell_weights"] for r in rows], dtype=np.float32
        ).reshape(n, len(labels[h]))
        if (
            not np.isfinite(weights).all()
            or (weights < 0).any()
            or (weights[~data["mask"][h]] != 0).any()
        ):
            raise ValueError("invalid v1.1 cell weights")
        data["cell_weights"][h] = weights
        # Explicit persisted targets and observation arrays must match decoded labels.
        persisted = np.asarray(
            [r[h + "_target"] for r in rows],
            dtype=np.float32 if h in MULTI else np.int64,
        )
        if not np.array_equal(persisted, data["y"][h]):
            raise ValueError("persisted v1.1 target mismatch")
    return data


def load_split(package, cache, split, taxonomy):
    if split not in ("train", "validation"):
        raise ValueError("Test access is not a head-training operation")
    root = Path(cache)
    identity = json.loads((root / "job.json").read_text())
    cache_id = hashlib.sha256(canonical(identity).encode()).hexdigest()
    if root.name != split or root.parent.name != cache_id or identity["split"] != split:
        raise ValueError("cache directory/identity does not match requested split")
    settings = identity["settings"]
    if settings["max_length"] != 128:
        raise ValueError("v1.1 policy-only comparison requires frozen 128-token caches")
    encoder = identity["encoder"]
    if (
        settings["dimension"] != 384
        or settings["dtype"] != "float32"
        or settings["pooling"] != "attention_mask_mean"
        or settings["normalization"] != "l2"
    ):
        raise ValueError("incompatible embedding contract")
    if (
        encoder.get("model_id") != "intfloat/multilingual-e5-small"
        or encoder.get("encoder_revision") != "fd1525a9fd15316a2d503bf26ab031a61d056e98"
        or encoder.get("tokenizer_revision") != encoder.get("encoder_revision")
    ):
        raise ValueError("wrong frozen encoder/tokenizer revision")
    complete = verify_completion(root, identity)
    if complete is None:
        raise ValueError("incomplete cache cannot train heads")
    columns = list(
        dict.fromkeys(
            [
                "post_id",
                "creator_id",
                "identity_component_id",
                "split",
                "input_hash",
                "gate_unclear",
                "reason",
                "category_v1",
                "label_provenance",
                "annotation_policy",
                "detailed_finalized",
                "platform",
                "language_group",
                "hashtags",
                "raw_caption",
            ]
            + list(LABEL_FIELDS.values())
            + [
                h + suffix
                for h in HEADS
                for suffix in (
                    "_element_mask",
                    "_train_eligible",
                    "_eval_eligible",
                    "_human_eval_eligible",
                    "_cleaner_proxy_eligible",
                    "_known",
                    "_target",
                    "_training_cell_weights",
                )
            ]
        )
    )
    rows = pq.read_table(
        Path(package) / (split + ".parquet"), columns=columns
    ).to_pylist()
    if any(r["annotation_policy"] != POLICY for r in rows):
        raise ValueError("wrong annotation policy; no fallback")
    for row in rows:
        words = len(
            regex.findall(
                r"[\p{L}\p{N}][\p{L}\p{M}\p{N}_]*", row.pop("raw_caption") or ""
            )
        )
        row["language"] = row["language_group"] or "unknown"
        row["word_bucket"] = "<=5" if words <= 5 else "6-20" if words <= 20 else ">20"
        row["original_hashtags_present"] = bool(row.pop("hashtags"))
        row["record_provenance"] = json.loads(row["label_provenance"]).get(
            "record_provenance", "unknown"
        )
    allids = [r["post_id"] for r in rows]
    if len(set(allids)) != len(rows):
        raise ValueError("duplicate Parquet post IDs")
    expected = [
        r
        for r in rows
        if not r["gate_unclear"]
        and not r["reason"]
        and any(
            r[h + ("_train_eligible" if split == "train" else "_eval_eligible")]
            for h in HEADS
        )
    ]
    index = [
        json.loads(line) for line in (root / "index.jsonl").read_text().splitlines()
    ]
    if [(r["post_id"], r["input_hash"]) for r in index] != [
        (r["post_id"], r["input_hash"]) for r in rows
    ]:
        raise ValueError("Parquet/cache index membership/order/hash mismatch")
    encoded = [r for r in index if r["embedding_index"] is not None]
    if [(r["post_id"], r["input_hash"]) for r in encoded] != [
        (r["post_id"], r["input_hash"]) for r in expected
    ] or [r["embedding_index"] for r in encoded] != list(range(len(expected))):
        raise ValueError(
            "embedding order/eligibility changed; make a compatible cache, not a silent join"
        )
    ordered = hashlib.sha256(
        canonical([(r["post_id"], r["input_hash"]) for r in expected]).encode()
    ).hexdigest()
    if ordered != identity["ordered_input_hash"]:
        raise ValueError("ordered cache input fingerprint mismatch")
    data = prepare_targets(expected, taxonomy, split)
    data["x"] = np.load(root / "embeddings.npy", mmap_mode="r", allow_pickle=False)
    if data["x"].shape != (len(expected), 384):
        raise ValueError("cache shape mismatch")
    data["reference"] = {
        "cache_id": cache_id,
        "completion_sha256": digest(root / "complete.json"),
        "input_order_sha256": ordered,
        "label_parquet_sha256": digest(Path(package) / (split + ".parquet")),
        "rows": len(expected),
        "max_length": settings["max_length"],
    }
    return data


def load_training_data(package, train_cache, validation_cache):
    manifest = verify_package(package)
    if manifest["metadata"].get("annotation_policy") != POLICY:
        raise ValueError("v1.1 package required")
    contract = json.loads((Path(package) / "annotation_contract.json").read_text())
    if (
        contract["annotation_policy"] != POLICY
        or contract["evaluation_weights"] is not False
    ):
        raise ValueError("policy/evaluation contract mismatch")
    taxonomy = json.loads((Path(package) / "taxonomy.json").read_text())
    train = load_split(package, train_cache, "train", taxonomy)
    validation = load_split(package, validation_cache, "validation", taxonomy)
    for dataset in (train, validation):
        dataset["taxonomy_sha256"] = manifest["files"]["taxonomy.json"]["sha256"]
    for field in ("post_id", "creator_id", "identity_component_id"):
        if {r[field] for r in train["rows"]} & {r[field] for r in validation["rows"]}:
            raise ValueError("Train/validation identity overlap")
    if train["reference"]["max_length"] != validation["reference"]["max_length"]:
        raise ValueError("Train/validation preprocessing length differs")
    references = {
        "annotation_policy": POLICY,
        "annotation_contract_sha256": digest(
            Path(package) / "annotation_contract.json"
        ),
        "package_manifest_sha256": digest(Path(package) / "manifest.json"),
        "membership_sha256": manifest["files"]["membership.csv"]["sha256"],
        "taxonomy_sha256": manifest["files"]["taxonomy.json"]["sha256"],
        "train": train["reference"],
        "validation": validation["reference"],
    }
    return train, validation, taxonomy, references
