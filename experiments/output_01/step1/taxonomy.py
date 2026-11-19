"""Exact taxonomy, parent and ownership validation against the supplied appendix."""

from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from experiments.output_01.audit import NS, appendices_map, canonical, digest
from experiments.output_01.step1.sources import Workbook


def validate(terms: list[dict], appendix: str) -> dict:
    indexes, conflicts = appendices_map(terms, appendix)
    counts = Counter(t["kind"] for t in terms)
    expected = {
        "category": 15,
        "subcategory": 74,
        "subject_tag": 90,
        "editorial_format": 16,
        "intent": 7,
    }
    for kind, count in expected.items():
        if counts[kind] != count:
            conflicts.append(f"{kind}: expected {count}, found {counts[kind]}")
    by_key = {(t["kind"], t["id"]): t for t in terms}
    if len(by_key) != len(terms):
        conflicts.append("duplicate taxonomy kind/id")
    category_names = {t["id"]: t["name"] for t in terms if t["kind"] == "category"}
    for kind in [
        "category",
        "subcategory",
        "subject_tag",
        "editorial_format",
        "intent",
    ]:
        rows = indexes[kind]
        if [r["index"] for r in rows] != list(range(len(rows))):
            conflicts.append(f"{kind}: noncontiguous appendix indexes")
    for term in terms:
        if term["kind"] == "subcategory" and term["parent_id"] not in category_names:
            conflicts.append(
                f"subcategory {term['id']}: unknown parent {term['parent_id']}"
            )
    # Unlike Prompt 0's candidate binding, verify every tag display name AND home.
    block = re.search(r"### 3\.3.*?```\n(.*?)```", appendix, re.DOTALL)
    for line in block[1].strip().splitlines():
        match = re.fullmatch(r"\s*(\d+)\s+(\S+)\s{2,}(.+?)\s{2,}(.+?)\s*", line)
        if not match:
            conflicts.append(f"cannot parse appendix tag ownership: {line}")
            continue
        _, ident, name, home = match.groups()
        actual = by_key.get(("subject_tag", ident))
        if actual:
            actual_home = actual.get("rules", {}).get("home_category")
            if actual["name"] != name or actual_home != home:
                conflicts.append(
                    f"tag {ident}: appendix name/home={name!r}/{home!r}; source={actual['name']!r}/{actual_home!r}"
                )
            expected_parent = (
                None
                if home == "Cross-cutting"
                else next(
                    (i for i, n in category_names.items() if n == home), "MISSING"
                )
            )
            if actual["parent_id"] != expected_parent:
                conflicts.append(
                    f"tag {ident}: parent_id {actual['parent_id']!r} != home binding {expected_parent!r}"
                )
    semantics = {
        "terms": sorted(terms, key=lambda t: (t["kind"], t["id"])),
        "ordered_indexes": indexes,
    }
    return {
        "passed": not conflicts,
        "counts": dict(counts),
        "trainable_category_count": len(indexes["category"]),
        "conflicts": conflicts,
        "semantic_sha256": hashlib.sha256(canonical(semantics).encode()).hexdigest(),
        "indexes": indexes,
    }


def local(
    config: dict, holder: Path, workbook: Workbook, root: Path
) -> tuple[dict, dict]:
    tax_path = holder / config["source"]["taxonomy_file"]
    tax = json.loads(tax_path.read_text())
    appendix = (root / config["reference_appendix"]).read_text()
    report = validate(tax["terms"], appendix)
    report.update(
        {
            "release_id": tax["id"],
            "display_version": tax["display_version"],
            "import_source_filename": tax["source_filename"],
            "import_archive_sha256": tax["source_sha256"],
            "taxonomy_json_file_sha256": digest(tax_path),
            "definition_sheets": [],
        }
    )
    for number, expected in tax["sheets"].items():
        rel = f"xl/worksheets/sheet{number}.xml"
        name = next((n for n, p in workbook.sheet_paths.items() if p == rel), None)
        rows = []
        data = workbook.bytes(rel)
        for row in ET.fromstring(data).iter(NS + "row"):
            values = {}
            for cell in row:
                col = 0
                for ch in cell.attrib["r"]:
                    if ch.isalpha():
                        col = col * 26 + ord(ch.upper()) - 64
                value = "".join(
                    x.text or "" for x in cell.iter() if x.tag in {NS + "t", NS + "v"}
                )
                if cell.attrib.get("t") == "s":
                    value = workbook.shared[int(value)]
                values[col - 1] = value
            if values:
                rows.append([values.get(i, "") for i in range(max(values) + 1)])
        equal = rows == expected
        report["definition_sheets"].append(
            {
                "sheet": name,
                "file": rel,
                "sha256": hashlib.sha256(data).hexdigest(),
                "matches_import": equal,
            }
        )
        if not equal:
            report["conflicts"].append(
                f"workbook {name} ({rel}) differs from imported definitions"
            )
    report["passed"] = not report["conflicts"]
    return tax, report


def label_conflicts(row: dict, lookup: dict) -> list[dict]:
    problems = []
    cat = row.get("category_id")
    sub = row.get("subcategory_id")
    if sub:
        term = lookup.get(("subcategory", sub))
        if not term or term["parent_id"] != cat:
            problems.append(
                {
                    "head": "subcategory",
                    "label": sub,
                    "reason": "parent_conflict",
                    "parent": cat,
                    "expected_parent": term["parent_id"] if term else None,
                }
            )
    for tag in row.get("subject_tag_ids") or []:
        term = lookup.get(("subject_tag", tag))
        if not term or (term["parent_id"] is not None and term["parent_id"] != cat):
            problems.append(
                {
                    "head": "subject_tags",
                    "label": tag,
                    "reason": "ownership_conflict",
                    "parent": cat,
                    "expected_parent": term["parent_id"] if term else None,
                }
            )
    return problems
