"""Building a sheet folder and importing an export (Rule H). Writes only inside the given private folder.

Sheet folder `<root>/sheet_<sheet_id>/`:
- `<sheet_id>.html`  the page (opened from disk; carries brief text or captions, so never committed)
- `sheet.json`       the sheet exactly as hashed (opaque item keys only)
- `key_map.json`     item key -> private ref (never shown to the rater)
- `manifest.json`    sheet id, sheet hash, page SHA-256, counts, page version, build time
- `imports/`         every imported export, its report and the marks joined to refs
A sheet folder is never rebuilt or edited: building refuses an existing sheet id.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.ml.training.human_sheets import page as pg
from app.ml.training.human_sheets import sheet as sh


def file_sha(path: Path) -> str:
    """SHA-256 of a file's bytes."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path: Path, doc: Any) -> None:
    Path(path).write_text(json.dumps(doc, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


def build_folder(root: Path, spec: Mapping[str, Any]) -> Path:
    """Build a sheet's folder from a spec; refuses a sheet id that already has a folder."""
    sheet, key_map = sh.build(spec)
    folder = Path(root) / f"sheet_{sheet['sheet_id']}"
    if folder.exists():
        raise sh.SheetError(f"sheet {sheet['sheet_id']} already exists; a new version needs a new sheet id")
    folder.mkdir(parents=True)
    digest = sh.sheet_hash(sheet)
    write_json(folder / "sheet.json", sheet)
    write_json(folder / "key_map.json", key_map)
    html = folder / f"{sheet['sheet_id']}.html"
    html.write_text(pg.render(sheet, digest), encoding="utf-8")
    write_json(folder / "manifest.json", {
        "sheet_id": sheet["sheet_id"], "sheet_hash": digest, "page_file": html.name, "page_sha256": file_sha(html),
        "page_version": pg.PAGE_VERSION, "items": len(sheet["items"]), "fields": [f["name"] for f in sheet["fields"]],
        "built_at": datetime.now(UTC).replace(microsecond=0).isoformat()})
    return folder


def load_sheet(folder: Path) -> tuple[dict[str, Any], str]:
    """(sheet, hash) of a sheet folder, refused if the sheet or its page changed since they were built."""
    manifest = json.loads((Path(folder) / "manifest.json").read_text(encoding="utf-8"))
    sheet = json.loads((Path(folder) / "sheet.json").read_text(encoding="utf-8"))
    digest = sh.sheet_hash(sheet)
    if digest != manifest["sheet_hash"]:
        raise sh.SheetError("sheet.json differs from the one that was built")
    if file_sha(Path(folder) / manifest["page_file"]) != manifest["page_sha256"]:
        raise sh.SheetError("the page was edited after it was built")
    sh.sequence_check(sheet["items"])
    return sheet, digest


def import_export(folder: Path, export_path: Path) -> dict[str, Any]:
    """Verify an export against its sheet, validate every mark, and store it with its SHA-256 and the marks joined
    to private refs. Refuses (writes nothing) when anything is wrong. Returns the report."""
    sheet, digest = load_sheet(folder)
    raw = Path(export_path).read_bytes()
    try:
        export = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise sh.SheetError("the export is not valid JSON") from exc
    problems = sh.export_problems(export, sheet, digest)
    if problems:
        raise sh.SheetError("export refused: " + "; ".join(problems[:20]))
    export_sha = hashlib.sha256(raw).hexdigest()
    key_map = json.loads((Path(folder) / "key_map.json").read_text(encoding="utf-8"))
    imports = Path(folder) / "imports"
    imports.mkdir(exist_ok=True)
    name = f"{export_sha[:12]}_{Path(export_path).name}"
    (imports / name).write_bytes(raw)
    joined = {key_map[k]: {"key": k, **v} for k, v in export["items"].items()}
    write_json(imports / f"{export_sha[:12]}_marks_by_ref.json", joined)
    report = {"sheet_id": sheet["sheet_id"], "sheet_hash": digest, "export_file": name, "export_sha256": export_sha,
              "rater": export.get("rater", ""), "exported_at": export.get("exported_at"),
              "page_version": export.get("page_version"), "imported_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
              **sh.counts(export, sheet)}
    write_json(imports / f"{export_sha[:12]}_report.json", report)
    return report
