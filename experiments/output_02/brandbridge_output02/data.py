"""Explicit frozen partition adapters, unique joins, provenance and eligibility."""

from __future__ import annotations

import csv
import json
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

from experiments.output_01.portable.brandbridge_output01.reader import (
    digest,
    verify_package,
)

from .config import CLASSES
from .features import prepare_record, scalar_features
from .rules import boolean, evaluate


def membership(path: str | Path) -> dict:
    result = {}
    groups = {}
    creators = {}
    with Path(path).open(newline="") as f:
        for row in csv.DictReader(f):
            identity = row["post_id"]
            if not identity or identity in result:
                raise ValueError("Missing/duplicate membership post ID")
            if row["split"] not in ("train", "validation", "test"):
                raise ValueError("Invalid frozen split")
            for field, seen in [
                ("creator_id", creators),
                ("identity_component_id", groups),
            ]:
                value = row.get(field)
                if not value:
                    raise ValueError("Missing independent creator/component identity")
                if value in seen and seen[value] != row["split"]:
                    raise ValueError("Creator/component split leakage")
                seen[value] = row["split"]
            result[identity] = row
    return result


def read_rows(
    package: str | Path,
    splits: Iterable[str] = ("train", "validation"),
    *,
    allow_test: bool = False,
) -> list[dict]:
    root = Path(package)
    verify_package(root)
    rows = []
    seen = set()
    for split in splits:
        if split == "test" and not allow_test:
            raise ValueError("Test is forbidden in normal input reader")
        if split not in ("train", "validation", "test"):
            raise ValueError("Unknown partition")
        name = "internal_test.parquet" if split == "test" else split + ".parquet"
        table = pq.ParquetFile(root / name)
        for batch in table.iter_batches(batch_size=1024):
            for row in batch.to_pylist():
                if (
                    not isinstance(row.get("post_id"), str)
                    or not row["post_id"]
                    or row["post_id"] in seen
                ):
                    raise ValueError("Duplicate/non-string post ID")
                if row.get("split") != split:
                    raise ValueError("Partition mismatch")
                seen.add(row["post_id"])
                rows.append(row)
    return rows


def hand_labels(
    path: str | Path, member: dict, allowed_splits: set[str]
) -> tuple[dict, set, dict]:
    labels = {}
    quarantine = set()
    stats = Counter()
    with Path(path).open(newline="") as f:
        reader = csv.DictReader(f)
        if not {"post_id", "commercial_intent", "unsure", "labeller"} <= set(
            reader.fieldnames or []
        ):
            raise ValueError(
                "Main labels require post_id/commercial_intent/unsure/labeller"
            )
        for source in reader:
            identity = source["post_id"]
            if identity not in member:
                raise ValueError("Hand-label join has unmatched post ID")
            if member[identity]["split"] not in allowed_splits:
                stats["heldout_rows_skipped_before_label_validation"] += 1
                continue
            if (
                source["commercial_intent"] not in CLASSES
                or not source["labeller"].strip()
            ):
                raise ValueError("Invalid class or missing labeller")
            row = dict(source, unsure=boolean(source["unsure"], nullable=False))
            if identity in labels:
                if row == labels[identity]:
                    stats["identical_duplicates_resolved"] += 1
                else:
                    quarantine.add(identity)
                    stats["conflicting_annotations"] += 1
            else:
                labels[identity] = row
    return labels, quarantine, dict(stats)


def auxiliary(path: str | Path | None, sheet: str | None = None) -> dict:
    if not path:
        return {}
    path = Path(path)
    if path.suffix == ".csv":
        with path.open(newline="") as f:
            rows = list(csv.DictReader(f))
    elif path.suffix == ".parquet":
        rows = pq.read_table(path).to_pylist()
    elif path.suffix == ".xlsx":
        if not sheet:
            raise ValueError("Explicit workbook sheet required")
        import openpyxl

        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            values = book[sheet].values
            keys = next(values)
            rows = [dict(zip(keys, row, strict=True)) for row in values]
        finally:
            book.close()
    else:
        raise ValueError("Auxiliary adapter must be explicit CSV/Parquet/XLSX")
    result = {}
    for row in rows:
        identity = str(row["post_id"])
        if identity in result:
            raise ValueError("Duplicate auxiliary post ID")
        result[identity] = row
    return result


def assemble(
    rows: list[dict],
    member: dict,
    labels: dict,
    quarantine: set,
    aux: dict,
    asset: dict,
    config: dict,
) -> tuple[list[dict], dict]:
    result = []
    audit = Counter()
    weak_organic = []
    if set(aux) - set(member):
        raise ValueError("Unmatched auxiliary label/flag rows")
    for original in rows:
        row = dict(original)
        identity = row["post_id"]
        m = member.get(identity)
        if not m or (row["creator_id"], row["split"]) != (m["creator_id"], m["split"]):
            raise ValueError("Caption/membership join conflict")
        if row.get("identity_component_id") != m["identity_component_id"]:
            raise ValueError("Component join conflict")
        row.update(
            {
                k: v
                for k, v in aux.get(identity, {}).items()
                if k
                in (
                    "commercial_intent_status",
                    "commercial_intent_weak",
                    "platform_paid_partnership",
                    "weak_label_provenance",
                )
            }
        )
        if row["post_id"] != identity or (row["creator_id"], row["split"]) != (
            m["creator_id"],
            m["split"],
        ):
            raise ValueError("Auxiliary input may not change identity/split")
        pre = prepare_record(row, asset)
        tab, flags = scalar_features(pre, config)
        rule = evaluate(pre, row.get("platform_paid_partnership"), config)
        rule.evidence["flags"] = {k: v for k, v in flags.items() if v}
        row.update(
            _pre=pre,
            _tabular=tab,
            _rule=rule,
            _target=None,
            _train=False,
            _eval=False,
            _weight=0.0,
            _source="unknown",
            _reason="unlabelled",
            _provenance={},
        )
        hand = labels.get(identity)
        if identity in quarantine:
            row["_reason"] = "conflicting_hand_annotations"
        elif any(
            part
            for part in row.get("reason", "").split(";")
            if part and part != "gate_unclear"
        ):
            row["_reason"] = "source_quarantine:" + row["reason"]
        elif hand:
            unsure = hand["unsure"]
            row["_target"] = CLASSES.index(hand["commercial_intent"])
            row["_source"] = "hand"
            row["_provenance"] = {
                "source": "hand_label_file",
                "labeller": hand["labeller"],
                "unsure": unsure,
                "independently_reviewed": boolean(hand.get("independently_reviewed"))
                is True,
                "reviewed_by": hand.get("reviewed_by"),
                "original_record": hand,
            }
            row["_train"] = row["split"] == "train"
            row["_eval"] = row["split"] != "train" and not unsure
            row["_weight"] = (
                config["weights"]["hand_unsure" if unsure else "hand_confident"]
                if row["_train"]
                else 0.0
            )
            row["_reason"] = (
                "hand_unsure_eval_excluded"
                if unsure and row["split"] != "train"
                else "eligible_hand"
            )
        elif row.get("commercial_intent_status") == "weak_label":
            label = row.get("commercial_intent_weak")
            if label not in CLASSES:
                raise ValueError("Invalid explicitly weak commercial label")
            row["_source"] = "weak"
            row["_target"] = CLASSES.index(label)
            row["_provenance"] = {
                "source": "explicit_weak_label",
                "status": "weak_label",
                "value": label,
            }
            row["_train"] = row["split"] == "train"
            row["_weight"] = config["weights"]["weak"] if row["_train"] else 0.0
            row["_reason"] = (
                "eligible_weak_train" if row["_train"] else "weak_heldout_excluded"
            )
            if row["_train"] and row["_target"] == 3:
                weak_organic.append(row)
        if row["_train"] and (rule.class_id is not None or pre["gate_unclear"]):
            row["_train"] = False
            row["_weight"] = 0.0
            row["_reason"] = "rule_or_gate_excluded_from_classifier"
        result.append(row)
    eligible_weak = [r for r in weak_organic if r["_train"]]
    cap = config["weights"]["maximum_weak_organic"]
    if len(eligible_weak) > cap:
        rng = np.random.default_rng(config["seed"])
        keep = set(rng.choice(len(eligible_weak), cap, replace=False).tolist())
        for i, row in enumerate(eligible_weak):
            if i not in keep:
                row.update(_train=False, _weight=0.0, _reason="weak_organic_cap")
    for row in result:
        audit[(row["split"], row["_source"], str(row["_target"]), row["_reason"])] += 1
    return result, {
        "eligibility": [
            dict(
                zip(("split", "source", "class_id", "reason"), key, strict=True),
                count=n,
            )
            for key, n in sorted(audit.items())
        ],
        "classifier_train_rows": sum(r["_train"] for r in result),
        "combined_eval_rows": sum(r["_eval"] for r in result),
    }


def load_dataset(config: dict, *, test: bool = False, test_package=None):
    inp = config["inputs"]
    member = membership(inp["membership_csv"])
    allowed = {"test"} if test else {"train", "validation"}
    labels, quarantine, label_audit = hand_labels(
        inp["hand_labels_csv"], member, allowed
    )
    rows = read_rows(
        test_package if test else inp["training_package"],
        ("test",) if test else ("train", "validation"),
        allow_test=test,
    )
    aux = auxiliary(inp.get("weak_labels_file"), inp.get("weak_labels_sheet"))
    asset = json.loads(Path(inp["preprocessing_asset"]).read_text())
    result, audit = assemble(rows, member, labels, quarantine, aux, asset, config)
    audit["label_join"] = label_audit
    audit["conflicted_posts"] = len(quarantine)
    audit["fingerprints"] = {
        k: digest(inp[k])
        for k in ("membership_csv", "hand_labels_csv", "preprocessing_asset")
    }
    audit["fingerprints"]["frozen_membership"] = (
        inp.get("frozen_membership_sha256") or audit["fingerprints"]["membership_csv"]
    )
    audit["fingerprints"]["package_manifest"] = digest(
        Path(test_package if test else inp["training_package"]) / "manifest.json"
    )
    if inp.get("weak_labels_file"):
        audit["fingerprints"]["weak_labels"] = digest(inp["weak_labels_file"])
    return result, asset, audit
