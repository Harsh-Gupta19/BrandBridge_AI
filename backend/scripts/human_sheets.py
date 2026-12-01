"""Human annotation sheets CLI (Rule H; thin, the logic is in app.ml.training.human_sheets).

    cd backend
    python -m scripts.human_sheets build --spec <private spec.json> --root <private folder>
    python -m scripts.human_sheets import --sheet-dir <private sheet folder> --export <exported .json>

`build` writes `<root>/sheet_<sheet_id>/` (the page, sheet.json, key_map.json, manifest.json) and refuses an existing
sheet id. `import` verifies the export's sheet id and hash against the built sheet (and that neither the sheet nor its
page was edited), validates every mark, stores the export with its SHA-256 and reports counts. Files only; no
database. Specs, pages and exports hold brief text or captions: keep them in private folders, never in git.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def build(args) -> dict:
    from app.ml.training.human_sheets.files import build_folder

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    folder = build_folder(Path(args.root), spec)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    return {"folder": folder.name, **manifest}


def import_(args) -> dict:
    from app.ml.training.human_sheets.files import import_export
    from app.ml.training.human_sheets.sheet import SheetError

    try:
        return import_export(Path(args.sheet_dir), Path(args.export))
    except SheetError as exc:
        raise SystemExit(f"refused: {exc}") from exc


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build")
    b.add_argument("--spec", type=Path, required=True)
    b.add_argument("--root", type=Path, required=True)
    i = sub.add_parser("import")
    i.add_argument("--sheet-dir", type=Path, required=True)
    i.add_argument("--export", type=Path, required=True)
    a = p.parse_args(argv)
    print(json.dumps({"build": build, "import": import_}[a.command](a), indent=1))


if __name__ == "__main__":
    sys.exit(main())
