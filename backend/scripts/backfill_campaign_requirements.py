"""Import the existing campaigns' content requirements (guide-v2.1 annotations) for HY matching.

    cd backend
    python -m scripts.backfill_campaign_requirements --annotations <run folder>            # dry run
    python -m scripts.backfill_campaign_requirements --annotations <run folder> --apply    # writes

``<run folder>`` holds the annotation run's ``batch_*_annotations.jsonl`` and
``batch_*_input.jsonl`` (the private run Matching v3 used). For each annotated campaign that exists
in DATABASE_URL, the seven content fields are checked (app/services/campaign_content_requirements.py
``check_values``) and stored with provenance ``annotation_v2_1``, and the requirement text and vector
are refreshed (the pinned e5 search model must be available). Campaigns whose content requirements
came from campaign_parser_v2 are left alone. Other campaigns are never touched.

The dry run reads only and prints counts (no ids, no brief text): campaigns matched, missing,
values dropped by the checks, briefs that changed since they were annotated, declared categories
that differ from the annotation's. --apply needs an interactive terminal and the typed phrase.
"""

from __future__ import annotations

import argparse
import glob
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any
from uuid import UUID

from scripts._matching_eval import Deps

PHRASE = "import campaign content requirements"


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--annotations", type=Path, required=True)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--no-vectors", action="store_true",
                   help="store the fields only; vectors later (rerun without it)")
    return p


def read_annotations(folder: Path) -> dict[str, dict[str, Any]]:
    """campaign id -> {"record", "inputs"} from the run's batch files."""
    def rows(pattern: str):
        for f in sorted(glob.glob(str(folder / pattern))):
            for line in Path(f).read_text(encoding="utf-8").splitlines():
                if line.strip():
                    yield json.loads(line)

    inputs = {r["campaign_id"]: r for r in rows("batch_*_input.jsonl")}
    return {r["campaign_id"]: {"record": r, "inputs": inputs.get(r["campaign_id"], {})}
            for r in rows("batch_*_annotations.jsonl")}


def run(args: argparse.Namespace, deps: Deps, encoder: Any = None) -> dict[str, Any]:
    import app.models  # noqa: F401  (registers every mapper)
    from app.models.campaign import Campaign
    from app.models.campaign_requirement import CampaignRequirement
    from app.services import campaign_content_requirements as ccr

    annotations = read_annotations(args.annotations)
    host, port, path = deps.target()
    report: dict[str, Any] = {"target": f"{host}:{port}{path}", "annotated": len(annotations)}
    if not annotations:
        return {**report, "refused": "no batch_*_annotations.jsonl in the folder"}
    counts: Counter = Counter()
    dropped: Counter = Counter()
    planned: list[tuple[Any, dict, dict, str]] = []
    with deps.session() as session:
        for cid, entry in annotations.items():
            try:
                key = UUID(cid)
            except ValueError:
                counts["bad id"] += 1
                continue
            row = session.get(CampaignRequirement, key)
            campaign = session.get(Campaign, key)
            if row is None or campaign is None:
                counts["not in this database"] += 1
                continue
            source = ((row.extraction_confidence or {}).get("content") or {}).get("source")
            if source == ccr.SOURCE_PARSER:
                counts["kept: derived by campaign_parser_v2"] += 1
                continue
            inputs = entry["inputs"]
            fields, confidence, why = ccr.check_values(ccr.from_annotation(entry["record"]),
                                                       inputs.get("languages") or [])
            dropped.update(why)
            brief = (campaign.raw_brief or campaign.brief or "").strip()
            annotated_brief = (inputs.get("brief") or "").strip()
            if annotated_brief and ccr.text_hash(annotated_brief) != ccr.text_hash(brief):
                counts["brief changed since annotation"] += 1
            if inputs.get("declared_category_ids") is not None and \
                    ccr.declared_categories(row) != list(inputs["declared_category_ids"]):
                counts["declared categories differ from the annotation's"] += 1
            if all(list(getattr(row, f) or []) == fields[f] for f in ccr.FIELDS):
                counts["fields already as annotated"] += 1
            counts["to import"] += 1
            planned.append((row, fields, confidence, ccr.text_hash(annotated_brief or brief)))
        report["counts"] = dict(sorted(counts.items()))
        report["values_dropped_by_checks"] = dict(sorted(dropped.items()))
        if not args.apply:
            return {**report, "dry_run": True}
        if not planned:
            return {**report, "refused": "nothing to import; nothing written"}
        if not deps.isatty():
            return {**report, "refused": "--apply needs an interactive terminal"}
        if deps.input(f"Type '{PHRASE}' to continue: ").strip() != PHRASE:
            return {**report, "refused": "confirmation did not match; nothing written"}
        vectors = 0
        for row, fields, confidence, brief_sha in planned:
            ccr.store(row, fields, confidence, source=ccr.SOURCE_ANNOTATION, brief_sha256=brief_sha,
                      annotation_run=args.annotations.name)
            if not args.no_vectors and ccr.refresh_vector(row, encoder):
                vectors += 1
        session.commit()
        return {**report, "applied": True, "imported": len(planned), "vectors_written": vectors}


def main(argv: list[str] | None = None, deps: Deps | None = None,
         encoder: Any = None) -> dict[str, Any]:
    deps = deps or Deps()
    result = run(parser().parse_args(argv), deps, encoder)
    deps.out(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    sys.exit(1 if main().get("refused") else 0)
