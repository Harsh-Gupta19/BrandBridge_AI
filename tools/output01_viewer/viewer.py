"""In-memory inference and presentation only; no storage or model activation service."""

import html
import subprocess
import threading
import time
from collections import Counter, OrderedDict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from app.ml.inference.output01 import Output01Adapter
from app.ml.inference.output01_ac_assets import selection_lock
from pydantic import BaseModel, ConfigDict, Field

from tools.output01_viewer.commercial import CapturedEncoder, CommercialAdapter
from tools.output01_viewer.language import LanguageAdapter
from tools.output01_viewer.repository import SOURCE_DEFINITION, ReadRepository

ROOT = Path(__file__).resolve().parents[2]
REPORT_ROOT = ROOT / ".local/output_01/viewer_reports"
HEADS = ("category", "subcategory", "subject_tags", "editorial_format", "intent")


class PredictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    captions: list[dict] = Field(min_length=1, max_length=50)


class ExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    view_id: str = Field(pattern="^[0-9a-f]{32}$")


class Catalog:
    def __init__(self, taxonomy):
        self.names = {h: {} for h in HEADS}
        kinds = {
            "category": "category",
            "subcategory": "subcategory",
            "subject_tags": "subject_tag",
            "editorial_format": "editorial_format",
            "intent": "intent",
        }
        for head, kind in kinds.items():
            self.names[head] = {
                r["id"]: r["name"] for r in taxonomy["terms"] if r["kind"] == kind
            }
            self.names[head].update(
                {r["id"]: r["requested"] for r in taxonomy["label_indexes"][kind]}
            )
        self.version = taxonomy["display_version"]

    def name(self, head, identity):
        if identity not in self.names[head]:
            raise ValueError("Unknown taxonomy ID")
        return self.names[head][identity]

    def scored(self, head, identity, score):
        return (
            {"id": identity, "name": self.name(head, identity), "score": score}
            if identity
            else None
        )

    def stored(self, p):
        result = {
            k: p[k]
            for k in (
                "status",
                "error_code",
                "gate_reason",
                "head_execution_status",
                "truncated",
                "original_token_count",
                "review_flags",
                "input_index",
                "model_version",
            )
        }
        result.update(
            content_item_id=str(p["content_item_id"]),
            prediction_id=str(p["id"]),
            input_hash=p["input_hash"],
            taxonomy_version="v1.0",
            timing_ms=None,
            timing_available=False,
            max_length=128,
            score_semantics="uncalibrated_model_score",
        )
        for head in ("category", "subcategory", "intent"):
            result[head] = self.scored(head, p[head + "_id"], p[head + "_score"])
        for head in ("subject_tags", "editorial_format"):
            result[head] = [self.scored(head, r["id"], r["score"]) for r in p[head]]
        result["category_top3"] = [
            self.scored("category", r["id"], r["score"]) for r in p["category_top3"]
        ]
        result["unavailable_tags"] = selection_lock()["suppressed_tags"]
        return result


def category_summary(rows):
    statuses = Counter(
        (r.get("prediction") or {}).get("status", "pending") for r in rows
    )
    completed = statuses["completed"]
    counts = Counter()
    names = {}
    for row in rows:
        p = row.get("prediction") or {}
        if p.get("status") == "completed":
            cat = p["category"]
            counts[cat["id"]] += 1
            names[cat["id"]] = cat["name"]
    return {
        "completed": completed,
        "gated": statuses["gated"],
        "failed": statuses["failed"],
        "pending": statuses["pending"],
        "total": len(rows),
        "denominator": "completed posts only",
        "categories": [
            {"id": k, "name": names[k], "count": v, "percentage": 100 * v / completed}
            for k, v in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
        ],
    }


def component_mix(rows, component, field):
    """Displayed sample only; each component has its own usable-result denominator."""
    statuses = Counter()
    counts = Counter()
    for row in rows:
        result = row.get(component) or {}
        status = result.get("status", "unavailable")
        if status == "completed" and not result.get(field):
            status = "unavailable"
        statuses[status] += 1
        if status == "completed":
            counts[result[field]] += 1
    n = statuses["completed"]
    return {
        "total": len(rows),
        "completed": n,
        "statuses": dict(statuses),
        "distribution": [
            {"name": name, "count": count, "percentage": 100 * count / n}
            for name, count in sorted(counts.items(), key=lambda p: (-p[1], p[0]))
        ],
    }


class Viewer:
    def __init__(
        self, adapter, repository, catalog, version, language=None, commercial=None
    ):
        self.commercial = commercial
        self.encoder_capture = None
        self.language = language
        self.adapter = adapter
        self.repository = repository
        self.catalog = catalog
        self.version = version
        self.lock = threading.Lock()
        self.views = OrderedDict()
        self.views_lock = threading.Lock()

    @classmethod
    def from_env(cls):
        import os

        url = os.environ.get("OUTPUT01_DEV_DATABASE_URL")
        if not url:
            raise ValueError(
                "Set OUTPUT01_DEV_DATABASE_URL explicitly; DATABASE_URL is never used"
            )
        if (
            os.environ.get("HF_HUB_OFFLINE") != "1"
            or os.environ.get("TRANSFORMERS_OFFLINE") != "1"
        ):
            raise ValueError("Set HF_HUB_OFFLINE=1 and TRANSFORMERS_OFFLINE=1")
        repository = ReadRepository(url)
        # Existing Phase1 loader verifies all assets and loads the unchanged runtime once.
        try:
            adapter = Output01Adapter.load_ac_from_env()
            runtime = adapter._runtime
            version = runtime.metadata["model_version"]
            repository.validate(version)
            catalog = Catalog(runtime.metadata["taxonomy"])
            commercial = CommercialAdapter.from_env()
            app = cls(
                adapter,
                repository,
                catalog,
                version,
                LanguageAdapter.from_env(),
                commercial,
            )
            if commercial is not None:
                if (
                    commercial.preprocessing != runtime.metadata["preprocessing"]
                    or commercial.embedding_revision
                    != selection_lock()["encoder_revision"]
                ):
                    raise ValueError(
                        "Output01/02 preprocessing or encoder contract mismatch"
                    )
                app.encoder_capture = CapturedEncoder(runtime.encoder)
                runtime.encoder = app.encoder_capture
            return app
        except BaseException:
            repository.close()
            raise

    def remember(self, data):
        token = uuid4().hex
        with self.views_lock:
            self.views[token] = data
            while len(self.views) > 10:
                self.views.popitem(last=False)
        return dict(data, view_id=token)

    def metadata(self):
        return {
            "title": "BrandBridge · Content Model Review",
            "output02_enabled": self.commercial is not None,
            "output02_model_version": self.commercial.version
            if self.commercial
            else None,
            "output03_model_version": getattr(self.language, "version", "Output03")
            if self.language
            else None,
            "output03_enabled": self.language is not None,
            "model_version": self.version,
            "taxonomy_version": self.catalog.version,
            "read_only": True,
            "source_category_definition": SOURCE_DEFINITION,
            "unavailable_tags": [
                {"id": i, "name": self.catalog.name("subject_tags", i)}
                for i in selection_lock()["suppressed_tags"]
            ],
        }

    def add_language(self, rows, records, creator_id="viewer-input"):
        if self.language is None:
            for row in rows:
                row["language"] = {
                    "status": "unavailable",
                    "reason": "Output03 is not configured",
                }
            return
        inputs = [
            {
                "post_id": str(row.get("post_id") or i),
                "creator_id": creator_id,
                "caption": record.get("caption"),
                "hashtags": record.get("stored_hashtags", record.get("hashtags")),
            }
            for i, (row, record) in enumerate(zip(rows, records, strict=True))
        ]
        try:
            predictions = self.language.predict_batch(inputs)
        except (
            RuntimeError,
            ValueError,
            OSError,
            TimeoutError,
            subprocess.TimeoutExpired,
        ):
            predictions = [
                {"status": "unavailable", "reason": "Output03 inference unavailable"}
                for _ in inputs
            ]
        for row, prediction in zip(rows, predictions, strict=True):
            row["language"] = prediction

    def add_commercial(self, rows, records, creator_id="viewer-input"):
        inputs = []
        for i, (row, record) in enumerate(zip(rows, records, strict=True)):
            vector = row.pop("_embedding", None)
            item = {
                "post_id": str(row.get("post_id") or i),
                "creator_id": creator_id,
                "caption": record.get("caption"),
                "hashtags": record.get("stored_hashtags", record.get("hashtags")),
            }
            if self.commercial is not None:
                try:
                    from experiments.output_01.portable.brandbridge_output01.preprocessing import (
                        prepare,
                        sha,
                    )

                    pre = prepare(
                        item["caption"], item["hashtags"], self.commercial.preprocessing
                    )
                    item["model_text_hash"] = sha(pre["model_text"])
                    if vector is not None:
                        item.update(
                            embedding=vector, embedding_origin="stored_current_revision"
                        )
                    elif (
                        self.encoder_capture is not None
                        and item["model_text_hash"] in self.encoder_capture.vectors
                    ):
                        item.update(
                            embedding=self.encoder_capture.vectors[
                                item["model_text_hash"]
                            ],
                            embedding_origin="shared_live_output01",
                        )
                except (ValueError, TypeError):
                    pass  # The worker returns a failed status for invalid inputs.
            inputs.append(item)
        try:
            predictions = (
                self.commercial.predict_batch(inputs)
                if self.commercial
                else [
                    {"status": "unavailable", "reason": "Output02 is not configured"}
                    for _ in inputs
                ]
            )
            if len(predictions) != len(rows):
                raise ValueError("Output02 alignment mismatch")
        except (
            RuntimeError,
            ValueError,
            OSError,
            TimeoutError,
            subprocess.TimeoutExpired,
        ):
            predictions = [
                {"status": "unavailable", "reason": "Output02 inference unavailable"}
                for _ in inputs
            ]
        for row, prediction in zip(rows, predictions, strict=True):
            row["commercial"] = prediction

    def predict(self, payload):
        request = PredictRequest.model_validate(payload)
        records = [dict(item) for item in request.captions]
        for record in records:
            record.setdefault("platform", "instagram")
        started = time.perf_counter()
        with self.lock:
            predictions = self.adapter.predict_batch(records)
        rows = [
            {
                "caption": r.get("caption"),
                "platform": r.get("platform"),
                "prediction": p.model_dump(mode="json"),
            }
            for r, p in zip(records, predictions, strict=True)
        ]
        self.add_commercial(rows, records)
        self.add_language(rows, records)
        return self.remember(
            {
                "title": "Typed caption" if len(rows) == 1 else "Pasted caption batch",
                "origin": "live_in_memory",
                "rows": rows,
                "summary": category_summary(rows),
                "model_version": self.version,
                "taxonomy_version": self.catalog.version,
                "batch_wall_ms": (time.perf_counter() - started) * 1000,
            }
        )

    def creator(self, identity, uncategorised=False):
        data = self.repository.creator(
            identity, self.version, uncategorised=uncategorised
        )
        for row in data["rows"]:
            record = row.pop("prediction_record")
            row["prediction"] = self.catalog.stored(record) if record else None
        self.add_commercial(data["rows"], data["rows"], identity)
        self.add_language(data["rows"], data["rows"], identity)
        data.update(
            title=data["creator"]["name"],
            origin="stored_current_revision",
            model_version=self.version,
            taxonomy_version=self.catalog.version,
            summary=category_summary(data["rows"]),
        )
        return self.remember(data)

    def export(self, payload):
        request = ExportRequest.model_validate(payload)
        with self.views_lock:
            data = self.views.get(request.view_id)
        if data is None:
            raise ValueError("This view expired; load or predict it again")
        if REPORT_ROOT.is_symlink():
            raise ValueError("Report folder cannot be a symlink")
        REPORT_ROOT.mkdir(parents=True, exist_ok=True)
        prefix = "creator-" + data["creator"]["id"] if data.get("creator") else "batch"
        name = prefix + "_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + ".html"
        path = REPORT_ROOT / name
        if path.resolve().parent != REPORT_ROOT.resolve():
            raise ValueError("Unsafe report destination")
        path.write_text(render_report(data), encoding="utf-8")
        return {
            "path": str(path.resolve()),
            "filename": name,
            "url": "/reports/" + name,
        }


def render_report(data):
    esc = lambda value: html.escape("" if value is None else str(value))
    s = data["summary"]
    mixes = "<h2>Language mix and commercial mix</h2><p>Displayed posts only; viewer summary, not a stored creator aggregate.</p>"
    for title, component, field in (
        ("Language mix", "language", "language_group"),
        ("Commercial mix", "commercial", "commercial_intent"),
    ):
        mix = component_mix(data["rows"], component, field)
        mixes += "<h3>" + title + "</h3>"
        mixes += f"<p>{mix['completed']} completed of {mix['total']} posts. Percentages use this component's completed results only.</p>"
        mixes += (
            "<p>"
            + esc(
                ", ".join(
                    f"{k}: {v}" for k, v in mix["statuses"].items() if k != "completed"
                )
            )
            + "</p>"
        )
        mixes += "<table><tr><th>Label</th><th>Posts</th><th>Percentage</th></tr>"
        mixes += "".join(
            f"<tr><td>{esc(v['name'])}</td><td>{v['count']}</td><td>{v['percentage']:.2f}%</td></tr>"
            for v in mix["distribution"]
        )
        mixes += (
            "</table>"
            if mix["distribution"]
            else "</table><p>No completed results.</p>"
        )
    bars = "".join(
        "<tr><td>"
        + esc(c["name"])
        + "</td><td>"
        + str(c["count"])
        + "</td><td>"
        + f"{c['percentage']:.2f}%"
        + "</td></tr>"
        for c in s["categories"]
    )
    chart = "".join(
        '<div class="bar"><span>'
        + esc(c["name"])
        + '</span><div class="track"><div class="fill" style="width:'
        + str(c["percentage"])
        + '%"></div></div><span>'
        + f"{c['percentage']:.1f}%"
        + "</span></div>"
        for c in s["categories"]
    )
    records = []
    for i, row in enumerate(data["rows"], 1):
        p = row["prediction"] or {}
        cells = [i, row.get("caption")]
        for head in HEADS:
            value = p.get(head)
            if isinstance(value, list):
                value = ", ".join(v["name"] + f" ({v['score']:.3f})" for v in value)
            elif value:
                value = value["name"] + (
                    f" ({value['score']:.3f})" if value.get("score") is not None else ""
                )
            cells.append(value or "—")
        commercial = row.get("commercial") or {}
        cells.extend(
            [
                commercial.get("commercial_intent")
                or commercial.get("status", "unavailable"),
                commercial.get("confidence_band"),
                commercial.get("label_source"),
                commercial.get("decision_reason")
                or commercial.get("reason")
                or commercial.get("error_code"),
                commercial.get("needs_review"),
                commercial.get("raw_top_class"),
                commercial.get("raw_top_probability"),
            ]
        )
        language = row.get("language") or {}
        cells.extend(
            [
                language.get("language_group") or language.get("status", "unavailable"),
                language.get("script"),
                language.get("language_confidence"),
                ", ".join(language.get("iso_languages", [])),
                language.get("rule_name") or language.get("label_source"),
                language.get("review_reason") or language.get("reason"),
                language.get("iso_mapping_warning"),
            ]
        )
        cells.extend(
            [
                p.get("status", "pending"),
                p.get("gate_reason") or p.get("error_code") or "",
                "truncated" if p.get("truncated") else "",
                ", ".join(p.get("review_flags", [])),
            ]
        )
        records.append(
            "<tr>" + "".join("<td>" + esc(v) + "</td>" for v in cells) + "</tr>"
        )
    banner = (
        '<p class="notice">No source category labels exist for this creator in the allowed local copy — model predictions only, not an accuracy check.</p>'
        if data.get("unlabelled_creator")
        else ""
    )
    return (
        """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Private BrandBridge Content Model Review</title><style>
body{font:15px system-ui;margin:32px;color:#183047;background:#f7fafb}h1{font-size:26px}table{border-collapse:collapse;background:white;width:100%;margin:18px 0}td,th{border:1px solid #d9e3e8;padding:10px;text-align:left;vertical-align:top}td{white-space:pre-wrap;overflow-wrap:anywhere}.notice{padding:16px;background:#fff4d9}.meta{overflow-wrap:anywhere;color:#526575}small{color:#526575}.bar{display:grid;grid-template-columns:240px 1fr 70px;gap:14px;align-items:center;margin:12px 0}.track{height:12px;background:#dfe9ec}.fill{height:100%;background:#3c8b91}</style>"""
        + "<h1>"
        + esc(data["title"])
        + '</h1><p class="meta">'
        + esc(data["model_version"])
        + " · Taxonomy "
        + esc(data["taxonomy_version"])
        + "</p>"
        + chart
        + banner
        + f"<p>Completed: {s['completed']} · Gated: {s['gated']} · Failed: {s['failed']} · Pending: {s['pending']}</p><small>Scores are uncalibrated model scores, not accuracy. Category percentages use completed posts only.</small><table><tr><th>Category</th><th>Count</th><th>Percentage</th></tr>"
        + bars
        + "</table>"
        + mixes
        + "<table><tr>"
        + "".join(
            "<th>" + t + "</th>"
            for t in [
                "#",
                "Caption",
                "Category",
                "Subcategory",
                "Subject tags",
                "Editorial format",
                "Intent",
                "Output 02 · Commercial intent",
                "Commercial band",
                "Commercial source",
                "Commercial reason",
                "Commercial review",
                "Raw classifier choice",
                "Raw classifier score",
                "Language",
                "Script",
                "Language score",
                "ISO compatibility",
                "Language source",
                "Language review",
                "ISO warning",
                "Status",
                "Reason",
                "Truncation",
                "Review flags",
            ]
        )
        + "</tr>"
        + "".join(records)
        + "</table><footer>Output 01: selected A+C content model. Output 02: selected rules + LR. Output 03: language and script. Commercial bands are not calibrated probabilities or proof of payment. All results are read only.<br>"
        + esc(SOURCE_DEFINITION)
        + "</footer></html>"
    )
