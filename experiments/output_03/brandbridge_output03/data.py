"""Read-only sources; whitelist IDs before resolving workbook labels or DB captions."""

from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path

from experiments.output_01.portable.brandbridge_output01.reader import digest
from tools.commercial_intent_labelling.source import training
from tools.commercial_intent_labelling.workbook import Cells, MetadataWorkbook, parse

from .config import CLASSES, DETAIL, GROUP, ISO, boolean
from .rules import route
from .text import prepare_record


class SelectedCells(Cells):
    """Discard non-allowlisted rows before retaining any cell values."""

    def __init__(self, columns, allowed_rows=None):
        super().__init__(columns)
        self.allowed_rows = allowed_rows
        self.row_number = None
        self.row_numbers = []

    def startElement(self, name, attrs):
        if name.split(":")[-1] == "row":
            self.row_number = int(attrs["r"])
        super().startElement(name, attrs)
        if (
            name.split(":")[-1] == "c"
            and self.allowed_rows is not None
            and self.row_number not in self.allowed_rows
        ):
            self.cell = None

    def endElement(self, name):
        if name.split(":")[-1] == "row" and self.current:
            self.row_numbers.append(self.row_number)
        super().endElement(name)


def frozen_membership(config):
    inputs = config["inputs"]
    with Path(inputs["membership"]).open(newline="") as f:
        rows = list(csv.DictReader(f))
    with Path(inputs["components"]).open(newline="") as f:
        assignments = list(csv.DictReader(f))
    members = {}
    creator_split, component_split = {}, {}
    assignment_map = {}
    for row in assignments:
        creator = row["creator_id"]
        if creator in assignment_map:
            raise ValueError("Duplicate creator assignment")
        assignment_map[creator] = row
    for row in rows:
        identity = row["post_id"]
        if (
            not identity
            or identity in members
            or row["split"] not in ("train", "validation", "test")
        ):
            raise ValueError("Invalid/duplicate frozen membership")
        if not row["creator_id"] or not row["identity_component_id"]:
            raise ValueError("Missing creator/component")
        a = assignment_map.get(row["creator_id"])
        if not a or any(a[k] != row[k] for k in ("split", "identity_component_id")):
            raise ValueError("Assignment/membership conflict")
        for field, seen in [
            ("creator_id", creator_split),
            ("identity_component_id", component_split),
        ]:
            value = row[field]
            if value in seen and seen[value] != row["split"]:
                raise ValueError("Frozen creator/component split leakage")
            seen[value] = row["split"]
        members[identity] = row
    safe, exclusions = {}, Counter()
    for identity, row in members.items():
        if row["split"] == "test":
            exclusions["internal_test_membership_metadata_only"] += 1
        elif row.get("reason"):
            exclusions["source_quarantine:" + row["reason"]] += 1
        else:
            safe[identity] = row
    return safe, dict(exclusions)


def workbook_labels(config, allowed):
    """Two passes: IDs only, then labels ONLY at allowlisted physical row numbers."""
    inp = config["inputs"]
    book = MetadataWorkbook(inp["workbook"])
    header = book.headers(inp["sheet"])
    aliases = inp["columns"]
    if set(aliases.values()) - set(header.values()):
        raise ValueError("Missing explicitly configured workbook column")
    id_column = next(k for k, name in header.items() if name == aliases["post_id"])
    sheet_path = book.sheets()[inp["sheet"]]
    ids = SelectedCells({id_column})
    with book.open(sheet_path) as stream:
        parse(stream, ids)
    values = book.resolve(ids.rows)
    selected_rows = set()
    seen = set()
    for number, row in zip(ids.row_numbers, values, strict=True):
        identity = row.get(id_column)
        if identity == aliases["post_id"]:
            continue
        if not isinstance(identity, str) or not identity or identity in seen:
            raise ValueError("Missing/duplicate workbook post ID")
        seen.add(identity)
        if identity in allowed:
            selected_rows.add(number)
    handler = SelectedCells(
        {k for k, v in header.items() if v in aliases.values()}, selected_rows
    )
    with book.open(sheet_path) as stream:
        parse(stream, handler)
    result = {}
    inverse = {v: k for k, v in aliases.items()}
    for raw in book.resolve(handler.rows):
        row = {inverse[header[k]]: v for k, v in raw.items()}
        identity = row["post_id"]
        if identity not in allowed:
            raise ValueError("Workbook retained a forbidden label row")
        if row.get("creator_id") != allowed[identity]["creator_id"]:
            raise ValueError("Workbook/creator join conflict")
        result[identity] = row
    if set(allowed) - set(result):
        raise ValueError("Unmatched eligible workbook IDs")
    paths = ["xl/workbook.xml", "xl/_rels/workbook.xml.rels", sheet_path]
    hashes = (
        {p: digest(Path(inp["workbook"]) / p) for p in paths}
        if Path(inp["workbook"]).is_dir()
        else {"xlsx": digest(inp["workbook"])}
    )
    return result, hashes


def eligibility(row, config):
    """Primary word labels require workbook finalized; ISO is optional Train-only."""
    detail = row.get("language_detail") or ""
    group = row.get("language_group") or ""
    finalized = boolean(row.get("finalized"))
    out = {
        "target": None,
        "primary": False,
        "train": False,
        "source_weight": 0.0,
        "reason": "missing_label",
        "label_provenance": {
            "language_detail_raw": detail,
            "language_group_raw": group,
            "workbook_finalized": finalized,
            "independently_reviewed": False,
            "source": "workbook",
        },
    }
    if detail in DETAIL:
        target = DETAIL[detail]
        group_id = GROUP.get(group, CLASSES.index(group) if group in CLASSES else None)
        if group_id != target:
            out["reason"] = "quarantine_language_group_mismatch"
            return out
        out["target"] = target
        if finalized is not True:
            out["reason"] = "primary_not_finalized"
            return out
        out.update(primary=True, reason="primary_finalized")
    elif detail:
        if detail not in ISO:
            out["reason"] = "quarantine_unknown_language_detail"
            return out
        out["reason"] = (
            "iso_disabled"
            if not config["use_iso_labels"]
            else "iso_heldout_agreement_only"
        )
        if config["use_iso_labels"] and row["split"] == "train":
            out.update(
                target=ISO[detail], source_weight=0.3, reason="iso_train", train=True
            )
            out["label_provenance"]["source"] = "iso_weak"
    if out["primary"] and out["target"] != 4 and row["split"] == "train":
        out.update(train=True, source_weight=1.0)
    if out["train"] and route(row)[0] is not None:
        out.update(train=False, source_weight=0.0)
        out["reason"] += ";rule_decided_no_classifier_training"
    return out


def load_dataset(config, asset):
    safe, exclusions = frozen_membership(config)
    with training(Path(config["inputs"]["holder"])) as source:
        identity = source.identity()
        source_metadata = source.metadata()
        metadata = {r["post_id"]: r for r in source_metadata}
        if len(metadata) != len(source_metadata):
            raise ValueError("Duplicate database metadata join")
        allowed = {}
        for post_id, member in safe.items():
            row = metadata.get(post_id)
            if not row or row["creator_id"] != member["creator_id"]:
                raise ValueError("Training DB/frozen membership join mismatch")
            if row["role"] != "pool" or row["record_role"] not in (None, "", "pool"):
                exclusions["protected_source_role"] = (
                    exclusions.get("protected_source_role", 0) + 1
                )
                continue
            allowed[post_id] = member
        labels, workbook_hashes = workbook_labels(config, allowed)
        # SQL ANY contains only allowed Train/Validation IDs; no Test captions or labels fetched.
        records = source.fetch(sorted(allowed), allowed)
    seen = set()
    result, failures = [], []
    audit = Counter()
    for row in records:
        post_id = row["post_id"]
        if post_id in seen or post_id not in allowed:
            raise ValueError("Caption duplicate/unmatched join")
        seen.add(post_id)
        joined = dict(
            row,
            **{
                k: v
                for k, v in labels[post_id].items()
                if k not in ("post_id", "creator_id")
            },
            split=allowed[post_id]["split"],
            identity_component_id=allowed[post_id]["identity_component_id"],
        )
        try:
            prepared = prepare_record(joined, config, asset)
            prepared.update(eligibility(prepared, config))
        except ValueError as exc:
            # Keep aggregate error and ID; never coerce failed rows to Unclear.
            failures.append({"post_id": post_id, "reason": str(exc)})
            continue
        audit[(prepared["split"], prepared["reason"])] += 1
        result.append(prepared)
    if seen != set(allowed):
        raise ValueError("Caption joins incomplete")
    return result, {
        "source_identity": identity,
        "exclusions": exclusions,
        "failures": failures,
        "eligible_source_rows": len(records),
        "processed_rows": len(result),
        "workbook_hashes": workbook_hashes,
        "eligibility": [
            {"split": k[0], "reason": k[1], "rows": v} for k, v in sorted(audit.items())
        ],
        "flag_semantics": "Workbook finalized only: explicit yes=true, blank=unknown. NOT substituted with DB detailed-finalized. No independent human-review evidence inferred.",
        "finalized_counts": {
            s: sum(
                r["split"] == s and r["label_provenance"]["workbook_finalized"] is True
                for r in result
            )
            for s in ("train", "validation")
        },
    }
