"""Sheet specs, the built sheet, its hash and mark validation. Pure.

Field kinds:
- `rating`: an integer from `options` (default 0-3); keys 0-3 on the page.
- `single`: one option value; `multi`: one or more option values; `ranked`: like multi, in the order chosen (first =
  most important). Options are {value, label[, group][, hint]}; `hint` is shown on hover. `max` caps multi / ranked.
- `text`: free text up to `max_len` characters.
`allow_not_stated` adds a "not stated" choice (the mark is then the string "not_stated"); `required` fields must be
marked for an item to count as done.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

KINDS = ("rating", "single", "multi", "ranked", "text")
NOT_STATED = "not_stated"
DEFAULT_RATING = (0, 1, 2, 3)


class SheetError(ValueError):
    """A sheet spec, a sheet or an export that cannot be used."""


def canonical(doc: Any) -> str:
    """Canonical JSON (sorted keys, no whitespace, UTF-8 kept)."""
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sheet_hash(sheet: Mapping[str, Any]) -> str:
    """SHA-256 of the sheet's canonical JSON."""
    return hashlib.sha256(canonical(sheet).encode("utf-8")).hexdigest()


def order_key(seed: str, ref: str) -> str:
    """A seeded, deterministic position for an item."""
    return hashlib.sha256(f"{seed}|{ref}".encode()).hexdigest()


def normalised_field(field: Mapping[str, Any]) -> dict[str, Any]:
    """A field with its defaults filled in; refuses unknown kinds and fields without options where they need them."""
    kind = field.get("kind")
    if kind not in KINDS:
        raise SheetError(f"field {field.get('name')!r}: unknown kind {kind!r}")
    if not isinstance(field.get("name"), str) or not field["name"]:
        raise SheetError("every field needs a name")
    out = {"name": field["name"], "label": field.get("label", field["name"]), "kind": kind,
           "help": field.get("help", ""), "required": bool(field.get("required", True)),
           "allow_not_stated": bool(field.get("allow_not_stated", False))}
    if kind == "rating":
        out["options"] = [int(o) for o in field.get("options", DEFAULT_RATING)]
        out["option_labels"] = dict(field.get("option_labels", {}))
    elif kind in ("single", "multi", "ranked"):
        options = [{"value": str(o["value"]), "label": str(o.get("label", o["value"])), "group": str(o.get("group", "")),
                    "hint": str(o.get("hint", ""))} for o in field.get("options", [])]
        if not options:
            raise SheetError(f"field {field['name']!r} needs options")
        if len({o["value"] for o in options}) != len(options):
            raise SheetError(f"field {field['name']!r} has repeated option values")
        out["options"] = options
        if kind != "single":
            out["max"] = int(field.get("max", len(options)))
    else:
        out["max_len"] = int(field.get("max_len", 500))
    return out


def _block(block: Mapping[str, Any], field_names: set[str]) -> dict[str, str]:
    """A text block; `after` (rule-h-4) hides it until that field is marked. Absent in older sheets, so their hash is
    unchanged."""
    out = {"label": str(block.get("label", "")), "text": str(block.get("text", ""))}
    if block.get("after"):
        if block["after"] not in field_names:
            raise SheetError(f"block 'after' names an unknown field {block['after']!r}")
        out["after"] = str(block["after"])
    return out


def build(spec: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """(sheet, key -> ref) from a spec {sheet_id, title, how_to, seed, fields, items: [{ref, blocks}]}.
    Items are put in a seeded order and given opaque keys; refs never enter the sheet."""
    for key in ("sheet_id", "title", "seed", "fields", "items"):
        if key not in spec:
            raise SheetError(f"spec needs {key}")
    fields = [normalised_field(f) for f in spec["fields"]]
    if len({f["name"] for f in fields}) != len(fields):
        raise SheetError("field names repeat")
    refs = [str(i["ref"]) for i in spec["items"]]
    if len(set(refs)) != len(refs):
        raise SheetError("item refs repeat")
    names = {f["name"] for f in fields}
    ordered = sorted(spec["items"], key=lambda i: order_key(str(spec["seed"]), str(i["ref"])))
    width = len(str(len(ordered)))
    items, key_map = [], {}
    for n, item in enumerate(ordered, 1):
        key = f"i{n:0{width}d}"
        key_map[key] = str(item["ref"])
        entry = {"key": key, "blocks": [_block(b, names) for b in item.get("blocks", [])]}
        if item.get("group_first"):  # per field: option groups shown first for this item
            entry["group_first"] = {str(f): [str(g) for g in gs] for f, gs in item["group_first"].items()}
        items.append(entry)
    sheet = {"sheet_id": str(spec["sheet_id"]), "title": str(spec["title"]), "how_to": list(spec.get("how_to", [])),
             "panels": [{"title": str(p["title"]), "lines": [str(x) for x in p["lines"]]} for p in spec.get("panels", [])],
             "fields": fields, "items": items}
    if spec.get("block_columns"):  # blocks side by side (rule-h-3); absent in older sheets, so their hash is unchanged
        sheet["block_columns"] = int(spec["block_columns"])
    return sheet, key_map


def mark_problem(field: Mapping[str, Any], value: Any) -> str | None:
    """Why a mark is not valid for its field (None when it is)."""
    if value == NOT_STATED:
        return None if field["allow_not_stated"] else "not_stated is not allowed here"
    kind = field["kind"]
    if kind == "rating":
        ok = isinstance(value, int) and not isinstance(value, bool) and value in field["options"]
        return None if ok else "rating not in the scale"
    if kind == "single":
        return None if value in {o["value"] for o in field["options"]} else "unknown option"
    if kind in ("multi", "ranked"):
        allowed = {o["value"] for o in field["options"]}
        if not isinstance(value, list) or not value:
            return "needs one or more options"
        if len(set(value)) != len(value):
            return "repeated option"
        if len(value) > field["max"]:
            return f"more than {field['max']} options"
        return None if set(value) <= allowed else "unknown option"
    if not isinstance(value, str):
        return "text expected"
    return None if len(value) <= field["max_len"] else "text too long"


def is_marked(value: Any) -> bool:
    """Whether a mark counts as given (an empty text or empty list does not)."""
    return value is not None and value != "" and value != []


def export_problems(export: Mapping[str, Any], sheet: Mapping[str, Any], expected_hash: str) -> list[str]:
    """Every problem of an export against its sheet: identity, unknown items and fields, invalid marks."""
    if export.get("sheet_id") != sheet["sheet_id"]:
        return ["the export belongs to another sheet"]
    if export.get("sheet_hash") != expected_hash:
        return ["the export's sheet hash differs from this sheet"]
    fields = {f["name"]: f for f in sheet["fields"]}
    keys = {i["key"] for i in sheet["items"]}
    out = []
    items = export.get("items")
    if not isinstance(items, Mapping):
        return ["the export has no items"]
    for key, entry in items.items():
        if key not in keys:
            out.append(f"{key}: not an item of this sheet")
            continue
        marks = entry.get("marks", {}) if isinstance(entry, Mapping) else None
        if not isinstance(marks, Mapping):
            out.append(f"{key}: marks missing")
            continue
        for name, value in marks.items():
            if name not in fields:
                out.append(f"{key}.{name}: unknown field")
            elif is_marked(value):
                problem = mark_problem(fields[name], value)
                if problem:
                    out.append(f"{key}.{name}: {problem}")
    return out


def counts(export: Mapping[str, Any], sheet: Mapping[str, Any]) -> dict[str, int]:
    """Items done (every required field marked), partly done and untouched."""
    required = [f["name"] for f in sheet["fields"] if f["required"]]
    out = {"items": len(sheet["items"]), "done": 0, "partial": 0, "untouched": 0, "marks": 0}
    for item in sheet["items"]:
        marks = (export.get("items", {}).get(item["key"]) or {}).get("marks", {})
        given = [n for n, v in marks.items() if is_marked(v)]
        out["marks"] += len(given)
        if all(n in given for n in required):
            out["done"] += 1
        elif given:
            out["partial"] += 1
        else:
            out["untouched"] += 1
    return out


def sequence_check(items: Sequence[Mapping[str, Any]]) -> None:
    """Refuse a sheet whose items are not keyed i1..iN in order (a sign of hand editing)."""
    width = len(str(len(items)))
    for n, item in enumerate(items, 1):
        if item["key"] != f"i{n:0{width}d}":
            raise SheetError("item keys are out of sequence")
