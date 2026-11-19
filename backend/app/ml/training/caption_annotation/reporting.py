"""Private offline reading pages and reproducibility records for completed batches."""

from __future__ import annotations

import html
import importlib.metadata
import os
import platform
import subprocess
import sys
import uuid
from collections import Counter
from pathlib import Path

from . import workspace as store
from .contracts import csv_text, extract_hashtags, file_hash


def _escape(value: object) -> str:
    if isinstance(value, list):
        value = "; ".join(str(item) for item in value)
    return html.escape(str(value), quote=True)


def _page(title: str, body: str) -> str:
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_escape(title)}</title><style>
body{{max-width:1100px;margin:32px auto;padding:0 20px;color:#18252b;background:#f6f8fa;
font:16px/1.6 system-ui,sans-serif}}a{{color:#0758a6}}h1,h2,h3{{line-height:1.25}}
article,section{{background:white;border:1px solid #d5dce1;border-radius:12px;padding:24px;margin:20px 0}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;background:#f1f4f6;padding:16px}}
table{{border-collapse:collapse;width:100%}}td,th{{text-align:left;vertical-align:top;
border-bottom:1px solid #e3e7eb;padding:7px}}td:first-child{{width:210px}}code{{overflow-wrap:anywhere}}
.flag{{border-left:6px solid #ae6200}}.muted{{color:#52636c}}nav a{{margin-right:18px}}
</style><body><h1>{_escape(title)}</h1>{body}</body></html>"""


def _guide_page(root: Path) -> str:
    marker = store._workspace(root)
    taxonomy = store._read_json(
        root / "guides" / "v1" / "taxonomy.json", marker["guide_hashes"]["taxonomy.json"]
    )
    guide = store._read_json(
        root / "guides" / "v1" / "annotation_guide.json",
        marker["guide_hashes"]["annotation_guide.json"],
    )
    body = '<nav><a href="../../START_HERE.html">Workspace home</a><a href="index.html">Batch captions</a></nav><p>Version v1 · provisional discovery guide. These are proposed broad subject parents, not approved database changes.</p>'
    body += "<section><h2>How the fields differ</h2><p><strong>Category:</strong> broad subject. <strong>Subcategory:</strong> narrower subject. <strong>Topic:</strong> specific item or question. <strong>Style:</strong> how it is expressed. <strong>Purpose:</strong> why it is communicated. <strong>Audience:</strong> supported intended interests. <strong>Language:</strong> meaningful caption prose.</p></section>"
    for category in taxonomy["categories"]:
        body += f"<section><h2>{_escape(category['name'])}</h2><code>{_escape(category['id'])}</code><p>{_escape(category['definition'])}</p><p><strong>Starting subcategories:</strong> {_escape(category['subcategories'])}</p><p><strong>Boundary:</strong> {_escape(category['boundary'])}</p></section>"
    body += "<section><h2>Other and Unclear</h2>"
    for key, rule in taxonomy["special_outcomes"].items():
        body += f"<p><strong>{_escape(key.title())}:</strong> {_escape(rule)}</p>"
    body += "<p>Abstract is a style for conceptual expression. It does not replace a missing subject category.</p></section><section><h2>Language rules</h2>"
    for key, rule in guide["language_rules"].items():
        body += f"<p><strong>{_escape(key.title())}:</strong> {_escape(rule)}</p>"
    body += f"</section><section><h2>Audience and confidence</h2><p>{_escape(guide['audience_rule'])}</p><p>{_escape(guide['confidence_rule'])}</p></section>"
    return _page("Category definitions and annotation guide", body)


def _code_record(root: Path) -> dict:
    """Preserve only an explicit code allowlist, never env files or dataset outputs."""
    repo = Path(__file__).resolve().parents[5]
    files = [
        *sorted(Path(__file__).parent.glob("*.py")),
        *sorted((Path(__file__).parent / "assets").glob("*.json")),
        repo / "backend/app/repositories/caption_annotation_repo.py",
        repo / "scripts/annotate_caption_batches.py",
        repo / "backend/tests/unit/test_caption_annotation_workflow.py",
        repo / "backend/tests/unit/test_caption_annotation_reporting.py",
        repo / "backend/tests/unit/test_caption_annotation_checkpoint.py",
        repo / "backend/tests/unit/test_caption_annotation_verified_io_metadata.py",
        repo / "docs/ml/caption_annotation_workflow.md",
    ]
    destination = root / "logs" / store._unique("implementation")
    destination.mkdir()
    hashes = {}
    for source in files:
        if source.is_file():
            relative = source.relative_to(repo)
            store._new_file(destination / "code" / relative, source.read_bytes())
            hashes[str(relative)] = file_hash(source)

    def git(*args: str) -> str:
        result = subprocess.run(
            ["git", *args], cwd=repo, capture_output=True, text=True, check=True, timeout=20
        )
        return result.stdout.strip()

    dependencies = {}
    for name in ("pytest", "ruff", "pydantic", "psycopg"):
        try:
            dependencies[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            dependencies[name] = "not_installed"
    record = {
        "created_at": store._now(),
        "code_revision": git("rev-parse", "HEAD"),
        "git_status": git("status", "--porcelain"),
        "code_sha256": hashes,
        "python": sys.version,
        "executable": sys.executable,
        "system": platform.system(),
        "machine": platform.machine(),
        "dependencies": dependencies,
        "invocation": sys.argv,
        "execution": "direct_codex_no_api",
        "model_training": False,
    }
    store._new_file(destination / "record.json", store._json(record))
    return {"directory": str(destination), "record_sha256": file_hash(destination / "record.json")}


def _quality_review(path: Path, batch: dict) -> dict:
    review = store._read_json(path)
    if not isinstance(review, dict) or set(review) != {"batch_id", "review_type", "rows", "notes"}:
        raise ValueError("AI quality review requires batch_id, review_type, rows and notes")
    if (
        review["batch_id"] != batch["manifest"]["batch_id"]
        or review["review_type"] != "AI_consistency_review"
    ):
        raise ValueError("Quality review must name this batch and remain an AI consistency review")
    if not isinstance(review["notes"], str) or not isinstance(review["rows"], list):
        raise ValueError("Quality review notes and rows have invalid types")
    ids = []
    for row in review["rows"]:
        if not isinstance(row, dict) or set(row) != {"caption_id", "decision", "note"}:
            raise ValueError("Quality review row fields differ")
        if (
            not isinstance(row["caption_id"], str)
            or row["decision"] not in {"retain", "corrected_before_completion"}
            or not isinstance(row["note"], str)
            or not row["note"].strip()
        ):
            raise ValueError("Quality review requires a decision and a substantive note")
        ids.append(row["caption_id"])
    allocated = batch["manifest"]["caption_ids"]
    if len(set(ids)) != len(ids) or not set(ids) <= set(allocated):
        raise ValueError("Quality review IDs are duplicated or outside this batch")
    uncertain = {
        row["caption_id"]
        for row in batch["annotations"]
        if row["category"] in {"other", "unclear"}
        or row["category_confidence"] != "high"
        or row["language_confidence"] != "high"
    }
    clear_sample = [key for key in allocated if key not in uncertain][:5]
    if not (uncertain | set(clear_sample)) <= set(ids):
        raise ValueError("Review every uncertain case and the first five clear cases")
    return review


def publish_review(root: Path, batch_id: str, quality_review_path: Path) -> dict:
    """Publish verified labels, separate human-review template and a local start page."""
    root = store._root(root)
    with store._locked(root):
        records, snapshot = store._snapshot(root)
        batches = store._batches(root, records, snapshot)
        batch = next((item for item in batches if item["manifest"]["batch_id"] == batch_id), None)
        if batch is None or not batch["completion"]:
            raise ValueError("Reading pages require a completed, verified batch")
        quality = _quality_review(quality_review_path, batch)
        lookup = {row["caption_id"]: row for row in records}
        target = root / "reviews" / store._unique("review")
        staging = root / "reviews" / (".pending_" + uuid.uuid4().hex)
        staging.mkdir()
        labels = batch["annotations"]
        fields = [
            "caption_id",
            "caption",
            "category",
            "subcategory",
            "topics",
            "style",
            "purpose",
            "intended_audience",
            "language",
            "language_detail",
            "category_confidence",
            "language_confidence",
            "new_category_candidate",
            "hashtags",
            "review_note",
            "evidence",
            "caption_sha256",
            "guide_version",
        ]
        csv_rows = [
            {
                **row,
                "caption": lookup[row["caption_id"]]["caption"],
                "hashtags": extract_hashtags(lookup[row["caption_id"]]["caption"]),
            }
            for row in labels
        ]
        store._new_file(staging / "batch_annotations.csv", csv_text(csv_rows, fields))
        human_fields = [
            "caption_id",
            "caption_sha256",
            "guide_version",
            "human_review_status",
            "human_category",
            "human_subcategory",
            "human_topics",
            "human_language",
            "human_style",
            "human_purpose",
            "human_intended_audience",
            "human_notes",
        ]
        store._new_file(staging / "human_review_template.csv", csv_text(labels, human_fields))
        store._new_file(staging / "ai_consistency_review.json", store._json(quality))
        store._new_file(staging / "guide.html", _guide_page(root))
        category_counts = dict(Counter(row["category"] for row in labels))
        language_counts = dict(Counter(row["language"] for row in labels))
        cards = []
        for index, row in enumerate(labels, 1):
            source = lookup[row["caption_id"]]
            flagged = row["review_note"] or row["new_category_candidate"]
            details = "".join(
                f"<tr><td>{_escape(key.replace('_', ' ').title())}</td><td>{_escape(row[key])}</td></tr>"
                for key in fields
                if key in row and key not in {"caption_id", "caption_sha256", "guide_version"}
            )
            cards.append(
                f'<article class="{"flag" if flagged else ""}" id="caption-{index}"><h2>{index}. {_escape(row["category"].replace("_", " ").title())}</h2><code>{_escape(row["caption_id"])}</code><p class="muted">{_escape(source["platform"])} · {_escape(source["data_provenance"])}</p><pre>{_escape(source["caption"])}</pre><table>{details}<tr><td>Hashtags</td><td>{_escape(extract_hashtags(source["caption"]))}</td></tr></table></article>'
            )
        body = (
            f'<p>AI-generated exploratory labels · guide v1 · not human-reviewed. Category, topic and audience describe what the caption supports; no unseen media is inferred.</p><nav><a href="../../START_HERE.html">Workspace home</a><a href="batch_annotations.csv">Batch CSV</a><a href="human_review_template.csv">Human correction template</a><a href="ai_consistency_review.json">AI consistency review</a></nav><section><h2>Batch summary</h2><p>{len(labels)} captions. Category counts: {_escape(category_counts)}.</p><p>Language counts: {_escape(language_counts)}.</p><p>Amber cards have uncertainty or review notes. Hashtags retain spelling and repetitions. The guide separates category, topic, style, purpose and language.</p></section>'
            + "".join(cards)
        )
        body = '<p><a href="guide.html">Read category definitions and language rules</a></p>' + body
        store._new_file(staging / "index.html", _page("Caption calibration and batch review", body))
        implementation = _code_record(root)
        report = {
            "batch_id": batch_id,
            "created_at": store._now(),
            "record_count": len(labels),
            "input_sha256": batch["manifest"]["input_sha256"],
            "annotations_sha256": batch["completion"]["annotations_sha256"],
            "human_review_status": "not_reviewed",
            "ai_reviewed_rows": len(quality["rows"]),
            "category_counts": category_counts,
            "language_counts": language_counts,
            "implementation": implementation,
            "output_directory": str(target),
            "files": {
                name: file_hash(staging / name)
                for name in (
                    "batch_annotations.csv",
                    "human_review_template.csv",
                    "ai_consistency_review.json",
                    "index.html",
                    "guide.html",
                )
            },
        }
        store._new_file(staging / "manifest.json", store._json(report))
        os.rename(staging, target)
        progress = store._progress(root, records, batches)
        relative = target.relative_to(root).as_posix()
        combined_link = ""
        exports = sorted(
            path
            for path in (root / "combined").iterdir()
            if path.is_dir() and not path.name.startswith(".")
        )
        if exports:
            combined = exports[-1]
            coverage = store._read_json(combined / "report.json")
            if (
                coverage["current_complete"] == progress["current_complete"]
                and coverage["snapshot_sha256"] == snapshot["records_sha256"]
            ):
                store._file_matches(
                    combined / "annotations.csv", coverage["files"]["annotations.csv"]
                )
                combined_path = combined.relative_to(root).as_posix()
                combined_link = f'<p><a href="{combined_path}/annotations.csv">Cumulative annotations CSV</a> · <a href="{combined_path}/pending.csv">All pending caption IDs</a> · <a href="{combined_path}/report.json">Coverage report</a></p>'
        start_body = f'<p>Private caption study · direct Codex batches · provisional taxonomy v1.</p><section><h2>Current progress</h2><p><strong>{progress["current_complete"]:,}</strong> current-guide AI annotations completed out of <strong>{progress["source_total"]:,}</strong> eligible pool captions. <strong>{progress["remaining"]:,}</strong> remain.</p><p>The earlier {progress["legacy_drafts"]:,} labels are preserved separately and require alignment to this guide. Reserved test captions are excluded. Human review has not been claimed.</p><p><a href="{relative}/index.html">Open the latest reviewed batch</a> · <a href="{relative}/batch_annotations.csv">Download its CSV</a> · <a href="{relative}/human_review_template.csv">Human correction template</a></p></section><section><h2>Your files</h2><ul><li><a href="guides/v1/taxonomy.json">Provisional 18-parent taxonomy and definitions</a></li><li><a href="guides/v1/annotation_guide.json">Annotation guide</a></li><li><a href="legacy/v1_2000/annotated_caption_reading_page.html">Earlier 2,000-caption reading page</a> (legacy guide)</li><li><a href="HOW_TO_CONTINUE_500.txt">How to continue in Codex</a></li></ul><p>Combined exports are saved as dated folders under combined/. Completed inputs, labels and review packages are preserved. This home page is a replaceable navigation snapshot; use the status command for current progress.</p></section>'
        start_body += combined_link
        start_body += f'<section><h2>Understand the labels</h2><p><a href="{relative}/guide.html">Read the category definitions, boundaries and language rules</a></p></section>'
        # Only this derived navigation page is replaceable; committed data stays immutable.
        navigation = root / (".navigation_" + uuid.uuid4().hex)
        store._new_file(navigation, _page("Your caption annotation workspace", start_body))
        os.replace(navigation, root / "START_HERE.html")
        instructions = """Continue in this Codex project with this prompt:
Read docs/ml/caption_annotation_workflow.md and the guides in my annotation folder.
Resume the active batch, or prepare the next 100 public captions if none is active.
Use direct semantic reading and parallel assistants; protect test_only captions.
Complete validation and AI consistency checks, merge exports, publish the reading page.
Do not change the database, frozen models or taxonomy silently.

All paths are rooted at this folder. batches/ contains exact allocated inputs and
completed labels. combined/ contains dated cumulative CSV/JSONL and pending IDs.
reviews/ contains dated reading pages, batch CSVs and separate human correction
templates. guides/v1/ holds the immutable provisional taxonomy and annotation guide.
legacy/v1_2000/ preserves the old draft, which uses an earlier guide.
inputs/pool_v1/ is the read-only exported source snapshot, not the Docker database.
logs/ preserves code, dependencies, revision and invocation for each published review.
progress/ contains dated derived coverage reports. START_HERE.html is navigation.

All AI labels are exploratory drafts. Review templates start blank; edit a copy and
retain caption IDs/hashes. Human corrections are separate and never silently merged.
CSV cells that could execute spreadsheet formulas are prefixed with an apostrophe;
canonical JSONL retains exact caption text. Hashtags preserve Unicode and repetitions.
No LLM API account or API credits are used by this workflow.
"""
        if not (root / "HOW_TO_CONTINUE.txt").exists():
            store._new_file(root / "HOW_TO_CONTINUE.txt", instructions)
        checkpoint_instructions = r"""Continue in this Codex project with this prompt:
Read docs/ml/caption_annotation_workflow.md and both immutable guides in this folder.
Resume the active batch at its allocated size. If none is active, prepare 500 captions
with prepare --size 500. Read every full caption and author semantic labels directly.
Use disjoint parallel AI assistants, protect test_only captions and preserve guide v1.
Review every uncertain case and the first five clear cases before checkpointing.

After saving authored annotations and AI consistency review, run from the repository:
python scripts/annotate_caption_batches.py checkpoint --root '<this folder>' \
  --batch-id '<active batch>' --annotations '<authored.jsonl>' \
  --quality-review '<ai-review.json>' --size 500

Checkpoint validates labels and QC before committing, completes the batch, refreshes
combined/current, publishes the private reading package, prepares the next batch,
and saves timings and I/O statistics under progress/. A failure preserves committed
outputs; retry the same batch/labels/review and inspect its failure record.
The existing prepare command still defaults to 100; pass --size 500 explicitly.
Calibration remains 50. Existing active 100/200 batches keep their original allocation.
Every ID receives independent semantic annotation; no keyword labels or semantic reuse.
All labels remain AI-generated exploratory drafts and human correction fields stay blank.
No database changes, model training/inference, paid API calls or taxonomy adoption.

The earlier HOW_TO_CONTINUE.txt is preserved as historical resumption guidance.
Keep human corrections separately. combined/current is a replaceable verified export;
completed batches, source snapshots, guides and published review packages are immutable.
"""
        store._new_file(root / "HOW_TO_CONTINUE_500.txt", checkpoint_instructions)
        return report
