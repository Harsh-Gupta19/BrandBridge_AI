"""Caption-free workbook parsing, controlled vocabulary validation and split rules."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
TAXONOMY = "user_taxonomy_zip_v1_0_20261118"
SPLIT = "explored_pool_identity_sha256_v1"


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def slug(value: str) -> str:
    value = (
        unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    )
    return re.sub("[^a-z0-9]+", "_", value.replace("&", " and ")).strip("_")


def sheet_rows(archive: ZipFile, number: int):
    """Read literal/cached cell values without executing formulas or embedded content."""
    prefix = next(
        n[: -len("xl/workbook.xml")]
        for n in archive.namelist()
        if n.endswith("/xl/workbook.xml") and not n.startswith("__MACOSX/")
    )
    with archive.open(f"{prefix}xl/worksheets/sheet{number}.xml") as stream:
        parser = ET.iterparse(stream, events=("start", "end"))
        _, root = next(parser)
        for event, row in parser:
            if event != "end" or row.tag != NS + "row":
                continue
            values = {}
            for cell in row:
                ref = cell.attrib.get("r", "")
                col = 0
                for letter in re.sub("[0-9]", "", ref):
                    col = col * 26 + ord(letter) - 64
                value = "".join(
                    x.text or "" for x in cell.iter() if x.tag in (NS + "t", NS + "v")
                )
                # This workbook uses inline strings. Refuse unsupported shared-string indexes.
                if cell.attrib.get("t") == "s":
                    raise ValueError(
                        "Shared-string workbook requires explicit decoding"
                    )
                values[col - 1] = value
            if values:
                yield [values.get(i, "") for i in range(max(values) + 1)]
            row.clear()
            root.clear()


def mapped_rows(archive: ZipFile):
    iterator = iter(sheet_rows(archive, 4))
    header = next(iterator)
    if header[:2] != ["post_id", "creator_id"]:
        raise ValueError("Mapped sheet header differs")
    for values in iterator:
        values += [""] * (len(header) - len(values))
        yield dict(zip(header, values))


def definitions(archive: ZipFile):
    """Preserve all small taxonomy/rule sheets; compile stable controlled term IDs."""
    sheets = {
        str(n): list(sheet_rows(archive, n))
        for n in [1, 5, 6, 7, 9, 10, 11, 12, 13, 14, 15, 16]
    }
    result = []

    def add(kind, name, definition="", parent=None, rules=None, ident=None):
        ident = ident or (
            slug(parent) + "__" + slug(name) if kind == "subcategory" else slug(name)
        )
        item = {
            "taxonomy_id": TAXONOMY,
            "kind": kind,
            "id": ident,
            "name": name,
            "parent_id": slug(parent) if parent and parent != "Cross-cutting" else None,
            "definition": definition,
            "rules": rules or {},
        }
        assert len(ident) <= 160
        result.append(item)

    for row in sheets["5"]:
        if row[0].isdigit() and len(row) >= 8:
            add(
                "category",
                row[1],
                row[2],
                rules={"source_categories": row[3], "decision": row[7]},
            )
    for row in sheets["7"]:
        if len(row) >= 5 and row[0] in {
            x["name"] for x in result if x["kind"] == "category"
        }:
            add("subcategory", row[1], parent=row[0], rules={"training_status": row[4]})
    for row in sheets["11"]:
        if row[0].isdigit() and len(row) >= 7:
            add(
                "subject_tag",
                row[2],
                parent=row[3],
                ident=row[1],
                rules={"regex": row[6], "home_category": row[3]},
            )
    for row in sheets["12"]:
        if row[0].isdigit() and len(row) >= 6:
            add(
                "editorial_format",
                row[1],
                rules={"from_style": row[2], "topic_regex": row[3], "weak_label": True},
            )
    for number, kind in [
        ("13", "intent"),
        ("14", "commercial_intent"),
        ("15", "language"),
    ]:
        for row in sheets[number]:
            if row[0].isdigit() and len(row) >= 6:
                add(
                    kind,
                    row[1],
                    row[2],
                    rules={
                        "mapping": row[3],
                        "weak_label": kind == "commercial_intent",
                    },
                )
    counts = Counter(t["kind"] for t in result)
    assert (
        counts["category"] == 15
        and counts["subject_tag"] == 90
        and counts["editorial_format"] == 16
    )
    assert (
        counts["intent"] == 7
        and counts["commercial_intent"] == 4
        and counts["language"] == 5
    ), counts
    assert len({(t["kind"], t["id"]) for t in result}) == len(result)
    return sheets, result


def list_value(value: str):
    if not value:
        return []
    if value.startswith("["):
        data = json.loads(value)
        if not isinstance(data, list):
            raise ValueError("Expected list")
        return data
    return [x.strip() for x in re.split(r";\s*|\s*\|\s*", value) if x.strip()]


def group_partition(identity: str, caption_hashes: list[str] | None = None) -> str:
    """Exploratory validation only; final protected test is never included."""
    key = identity if not caption_hashes else min([identity, *caption_hashes])
    return (
        "validation"
        if int(hashlib.sha256((SPLIT + ":" + key).encode()).hexdigest()[:8], 16) % 5
        == 0
        else "train"
    )


def script_of(text: str) -> str | None:
    """Writing system only, not a language or Hinglish decision."""
    counts = Counter()
    for c in text:
        if not c.isalpha():
            continue
        name = unicodedata.name(c, "")
        if "LATIN" in name:
            counts["Latin"] += 1
        elif "DEVANAGARI" in name:
            counts["Devanagari"] += 1
        elif any(
            x in name
            for x in (
                "BENGALI",
                "GURMUKHI",
                "GUJARATI",
                "ORIYA",
                "TAMIL",
                "TELUGU",
                "KANNADA",
                "MALAYALAM",
            )
        ):
            counts["Other_Indic"] += 1
        else:
            counts["Other"] += 1
    if not counts:
        return None
    significant = [k for k, v in counts.items() if v / sum(counts.values()) >= 0.1]
    return significant[0] if len(significant) == 1 else "Mixed"


def term_lookup(terms):
    return {(t["kind"], t["name"]): t["id"] for t in terms}


def map_labels(row, terms):
    lookup = term_lookup(terms)

    def one(kind, name, parent=None):
        if not name:
            return None
        key = (kind, name)
        if kind == "subcategory":
            ident = slug(parent) + "__" + slug(name)
            if not any(t["kind"] == kind and t["id"] == ident for t in terms):
                raise ValueError(f"Unknown controlled subcategory: {parent}/{name}")
            return ident
        if key not in lookup:
            raise ValueError(f"Unknown controlled {kind}: {name}")
        return lookup[key]

    tags = list_value(row["subject_tag_ids"])
    known = {t["id"]: t for t in terms if t["kind"] == "subject_tag"}
    assert len(tags) == len(set(tags))
    for tag in tags:
        if tag not in known:
            raise ValueError(f"Unknown subject tag {tag}")
        home = known[tag]["rules"]["home_category"]
        if home not in ["Cross-cutting", row["category_v1"]]:
            raise ValueError("Subject tag violates category scope")
    formats = list_value(row["content_formats"])
    if len(formats) > 2:
        raise ValueError("More than two editorial formats")
    return {
        "category_id": one("category", row["category_v1"]),
        "subcategory_id": one("subcategory", row["subcategory_v1"], row["category_v1"]),
        "secondary_category_id": one("category", row["secondary_category"]),
        "secondary_subcategory_id": one(
            "subcategory", row["secondary_subcategory"], row["secondary_category"]
        ),
        "subject_tag_ids": tags,
        "editorial_format_ids": [one("editorial_format", v) for v in formats],
        "intent_id": one("intent", row["intent"]),
        "commercial_intent_id": one("commercial_intent", row["commercial_intent_weak"]),
        "language_id": one("language", row["language_group"]),
    }
