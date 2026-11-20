"""Local viewer fixtures only; no protected data, real model, hosted DB or DB writes."""

import copy
import json
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

import pytest
from pydantic import ValidationError
from tools.output01_viewer import viewer as module
from tools.output01_viewer.repository import NotAllowed, ReadRepository
from tools.output01_viewer.server import LocalServer

from app.core.output01_shadow_config import guard_database
from app.ml.inference.output01_ac_assets import selection_lock
from app.schemas.output01_ac import CaptionInput, CaptionPrediction

ROOT = Path(__file__).resolve().parents[3]
LOCK = selection_lock()
VERSION = (
    LOCK["release"]
    + "/"
    + LOCK["workflow"]
    + "/"
    + LOCK["bundle_id"]
    + "@sha256:"
    + LOCK["bundle_manifest_sha256"]
)


class Adapter:
    calls = 0

    def predict_batch(self, records):
        self.calls += 1
        rows = []
        for i, r in enumerate(records):
            values = dict(
                input_index=i,
                status="failed",
                error_code="invalid_input",
                model_version=VERSION,
                preprocessing_version=LOCK["preprocessing_version"],
                unavailable_tags=LOCK["suppressed_tags"],
                head_execution_status=dict.fromkeys(module.HEADS, "not_executed"),
                timing_ms=1.0,
            )
            try:
                p = CaptionInput.model_validate(r)
                text = p.caption or ""
                values["error_code"] = None
                if not any(c.isalpha() for c in text):
                    values.update(
                        status="gated",
                        category={"id": "unclear", "name": "Unclear", "score": None},
                        gate_reason="no_unicode_letter_after_gate_cleanup",
                    )
                else:

                    def lab(identity):
                        return {"id": identity, "name": identity, "score": 0.8}

                    values.update(
                        status="completed",
                        category=lab("food_and_cooking"),
                        category_top3=[lab(v) for v in ["food_and_cooking", "fashion", "other"]],
                        subcategory=lab("food_and_cooking__recipes"),
                        intent=lab("teach"),
                        head_execution_status=dict.fromkeys(module.HEADS, "executed"),
                        original_token_count=len(text.split()) + 2,
                        truncated=len(text.split()) + 2 > 128,
                    )
            except ValidationError:
                pass
            rows.append(CaptionPrediction.model_validate(values))
        return rows


class Repository:
    calls = 0

    def list_creators(self, mode, q, limit):
        self.calls += 1
        return {"creators": [], "total_available": 0, "match_count": 0}

    def close(self):
        pass


@pytest.fixture
def app():
    taxonomy = json.loads(
        (ROOT / "experiments/output_01/taxonomies/user_taxonomy_v1_0.json").read_text()
    )
    return module.Viewer(Adapter(), Repository(), module.Catalog(taxonomy), VERSION)


def test_predict_typed_states_and_limits(app):
    data = app.predict(
        {
            "captions": [
                {"caption": "A cooking tutorial"},
                {"caption": "🥰🥰"},
                {"caption": 123},
                {"caption": "word " * 150},
            ]
        }
    )
    assert [r["prediction"]["status"] for r in data["rows"]] == [
        "completed",
        "gated",
        "failed",
        "completed",
    ]
    for row in data["rows"]:
        CaptionPrediction.model_validate(row["prediction"])
    assert data["rows"][-1]["prediction"]["truncated"] is True
    assert app.repository.calls == 0
    assert (
        data["summary"]["completed"] == 2
        and data["summary"]["gated"] == 1
        and data["summary"]["failed"] == 1
    )
    assert sum(r["percentage"] for r in data["summary"]["categories"]) == 100
    with pytest.raises(ValidationError):
        app.predict({"captions": [{"caption": "x"}] * 51})
    assert module.category_summary([])["categories"] == []


def test_export_escaped_offline_and_path_confined(app, tmp_path, monkeypatch):
    monkeypatch.setattr(module, "REPORT_ROOT", tmp_path)
    view = app.predict({"captions": [{"caption": "<script>alert(1)</script> cooking"}]})
    result = app.export({"view_id": view["view_id"]})
    path = Path(result["path"])
    assert path.parent == tmp_path
    text = path.read_text()
    assert "<script>alert" not in text and "&lt;script&gt;" in text
    assert "uncalibrated" in text and "<script src=" not in text
    with pytest.raises(ValidationError):
        app.export({"view_id": view["view_id"], "path": "../bad.html"})
    with pytest.raises(ValueError):
        app.export({"view_id": "0" * 32})


def test_excluded_creator_denied_before_any_query(tmp_path):
    allowed, excluded = str(uuid4()), str(uuid4())
    p = tmp_path / "policy.json"
    p.write_text(
        json.dumps(
            {
                "allowed_creator_ids": [allowed, excluded],
                "excluded_creator_ids": [excluded],
                "excluded_post_ids": [],
            }
        )
    )
    repo = ReadRepository.__new__(ReadRepository)
    repo.policy_path = p
    repo.engine = object()  # Any SQL attempt would fail this test.
    with pytest.raises(NotAllowed):
        repo.creator(excluded, VERSION)
    with pytest.raises(NotAllowed):
        repo.creator(str(uuid4()), VERSION)


def test_uncategorised_mode_and_denied_role_refuse_before_text_query(tmp_path, monkeypatch):
    creator = str(uuid4())
    p = tmp_path / "policy.json"
    p.write_text(json.dumps({"allowed_creator_ids": [creator], "excluded_post_ids": []}))
    repo = ReadRepository.__new__(ReadRepository)
    repo.policy_path = p

    @contextmanager
    def read():
        yield object()

    monkeypatch.setattr(repo, "read", read)
    monkeypatch.setattr(repo, "_metadata", lambda *a: [{"source_categorised_posts": 1}])
    with pytest.raises(NotAllowed, match="source categories"):
        repo.creator(creator, VERSION, uncategorised=True)
    monkeypatch.setattr(repo, "_metadata", lambda *a: [])
    with pytest.raises(NotAllowed, match="excluded"):
        repo.creator(creator, VERSION)


def test_uncategorised_listing_and_search(app, tmp_path, monkeypatch):
    creator = str(uuid4())
    p = tmp_path / "policy.json"
    p.write_text(json.dumps({"allowed_creator_ids": [creator], "excluded_post_ids": []}))
    repo = ReadRepository.__new__(ReadRepository)
    repo.policy_path = p

    @contextmanager
    def read():
        yield object()

    monkeypatch.setattr(repo, "read", read)
    rows = [
        {
            "id": creator,
            "display_name": "Fixture creator",
            "post_count": 3,
            "source_categorised_posts": 0,
            "handles": ["fixture"],
            "platforms": ["INSTAGRAM"],
        },
        {
            "id": uuid4(),
            "display_name": "Categorised creator",
            "post_count": 5,
            "source_categorised_posts": 1,
            "handles": [],
            "platforms": ["YOUTUBE"],
        },
    ]
    monkeypatch.setattr(repo, "_metadata", lambda *a: copy.deepcopy(rows))
    result = repo.list_creators("uncategorised", "fixture", 50)
    assert result["total_available"] == 1 and result["creators"][0]["id"] == creator
    rows.extend([dict(rows[1], id=uuid4()) for _ in range(75)])
    full = repo.list_creators("all", "", 5000)
    assert len(full["creators"]) == full["total_available"] == 77
    with pytest.raises(ValueError):
        repo.list_creators("all", "", 5001)


def test_read_transaction_always_readonly_and_rolled_back():
    class Connection:
        statements = []
        rolled = False

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def exec_driver_sql(self, sql):
            self.statements.append(sql)

        def scalar(self, sql):
            self.statements.append(str(sql))
            return "on"

        def rollback(self):
            self.rolled = True

    c = Connection()
    repo = ReadRepository.__new__(ReadRepository)

    class Engine:
        def connect(self):
            return c

    repo.engine = Engine()
    with repo.read() as read:
        assert read is c
    assert c.statements == [
        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY",
        "SHOW transaction_read_only",
    ]
    assert c.rolled


def test_no_db_fallback_or_wrong_port(monkeypatch):
    monkeypatch.delenv("OUTPUT01_DEV_DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://secret@hosted.example/prod")
    with pytest.raises(ValueError, match="explicitly"):
        module.Viewer.from_env()
    for port in (5435, 5436, 5432):
        with pytest.raises(ValueError):
            guard_database(
                f"postgresql+psycopg://user:pass@127.0.0.1:{port}/bb_output01_phase3_dev"
            )


def test_missing_assets_fatal(monkeypatch):
    monkeypatch.setenv(
        "OUTPUT01_DEV_DATABASE_URL",
        "postgresql+psycopg://bb_output01_dev:fixture@127.0.0.1:55440/bb_output01_phase3_dev",
    )
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    monkeypatch.delenv("OUTPUT01_BUNDLE_DIR", raising=False)
    monkeypatch.delenv("OUTPUT01_ENCODER_DIR", raising=False)
    with pytest.raises(Exception, match="OUTPUT01_BUNDLE_DIR"):
        module.Viewer.from_env()


def test_http_endpoints_and_loopback_only(app):
    server = LocalServer(0, app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    root = f"http://127.0.0.1:{server.server_port}"
    try:
        assert server.server_address[0] == "127.0.0.1"
        with urlopen(root + "/api/meta") as r:
            assert json.load(r)["read_only"] is True
        payload = json.dumps({"captions": [{"caption": "A recipe"}, {"caption": 123}]}).encode()
        req = Request(
            root + "/api/predict", data=payload, headers={"Content-Type": "application/json"}
        )
        with urlopen(req) as r:
            assert len(json.load(r)["rows"]) == 2
        with pytest.raises(HTTPError) as err:
            urlopen(Request(root + "/api/meta", headers={"Host": "evil.example"}))
        assert err.value.code == 403
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_summary_multiple_categories_excludes_rules_failures_and_pending():
    def row(status, category=None):
        return {"prediction": {"status": status, "category": category} if status else None}

    food = {"id": "food", "name": "Food", "score": 0.9}
    fashion = {"id": "fashion", "name": "Fashion", "score": 0.7}
    result = module.category_summary(
        [
            row("completed", food),
            row("completed", food),
            row("completed", fashion),
            row("gated", {"id": "unclear", "name": "Unclear", "score": None}),
            row("failed"),
            row(None),
        ]
    )
    assert result["completed"] == 3 and result["total"] == 6
    assert result["gated"] == result["failed"] == result["pending"] == 1
    assert [c["count"] for c in result["categories"]] == [2, 1]
    assert sum(c["percentage"] for c in result["categories"]) == pytest.approx(100)


def test_creator_view_does_not_invoke_live_runtime(app, monkeypatch):
    stored = {"status": "completed", "category": {"id": "fashion", "name": "Fashion", "score": 0.8}}
    monkeypatch.setattr(
        app.repository,
        "creator",
        lambda *a, **k: {
            "creator": {"name": "Fixture"},
            "rows": [{"caption": "fixture", "prediction_record": {"fixture": True}}],
        },
        raising=False,
    )
    monkeypatch.setattr(app.catalog, "stored", lambda p: stored)
    before = app.adapter.calls
    result = app.creator(str(uuid4()))
    assert result["origin"] == "stored_current_revision" and result["summary"]["completed"] == 1
    assert app.adapter.calls == before


def test_report_folder_symlink_is_refused(app, tmp_path, monkeypatch):
    other = tmp_path / "elsewhere"
    other.mkdir()
    link = tmp_path / "reports"
    link.symlink_to(other, target_is_directory=True)
    monkeypatch.setattr(module, "REPORT_ROOT", link)
    data = app.predict({"captions": [{"caption": "A cooking caption"}]})
    with pytest.raises(ValueError, match="symlink"):
        app.export({"view_id": data["view_id"]})
    assert not list(other.iterdir())


class LanguageFixture:
    def predict_batch(self, records):
        return [
            dict(
                status="completed",
                language_group="Hinglish",
                script="Latin",
                language_confidence=0.75,
                label_source="MODEL",
                iso_languages=["hi", "en"],
                iso_mapping_provisional=False,
                iso_mapping_warning="Product convention",
                needs_review=False,
                review_reason="",
                rule_name="",
                lang_text=r["caption"],
                script_shares={"Latin": 1.0},
                model_version="fixture-output03",
            )
            for r in records
        ]


def test_language_added_and_export_escaped(app):
    app.language = LanguageFixture()
    result = app.predict({"captions": [{"caption": "aaj <script> ka workout"}]})
    language = result["rows"][0]["language"]
    assert language["language_group"] == "Hinglish" and language["iso_languages"] == ["hi", "en"]
    assert app.metadata()["output03_enabled"] is True
    report = module.render_report(result)
    assert "Hinglish" in report and "Latin" in report and "Product convention" in report
    assert "<script>" not in report and "&lt;script&gt;" in report


def test_language_unavailable_keeps_ac(app):
    class Broken:
        def predict_batch(self, records):
            raise RuntimeError("worker unavailable")

    app.language = Broken()
    result = app.predict({"captions": [{"caption": "hello world"}]})
    assert result["rows"][0]["prediction"]["status"] == "completed"
    assert result["rows"][0]["language"]["status"] == "unavailable"


def test_commercial_added_exported_and_private_vectors_removed(app, monkeypatch):
    class Commercial:
        version = "fixture-rules-lr"
        preprocessing = json.loads(
            (ROOT / "experiments/output_01/configs/preprocessing_v1.json").read_text()
        )

        def predict_batch(self, records):
            assert records[0]["embedding"] == [1.0] + [0.0] * 383
            return [
                {
                    "status": "completed",
                    "commercial_intent": "Organic",
                    "confidence_band": "low",
                    "label_source": "MODEL",
                    "decision_reason": "raw_top_organic",
                    "needs_review": False,
                }
            ]

    app.commercial = Commercial()
    monkeypatch.setattr(
        app.repository,
        "creator",
        lambda *a, **k: {
            "creator": {"name": "Fixture"},
            "rows": [
                {
                    "post_id": "p1",
                    "caption": "Fixture caption",
                    "prediction_record": None,
                    "_embedding": [1.0] + [0.0] * 383,
                }
            ],
        },
        raising=False,
    )
    result = app.creator(str(uuid4()))
    assert "_embedding" not in result["rows"][0]
    assert result["rows"][0]["commercial"]["commercial_intent"] == "Organic"
    assert result["rows"][0]["prediction"] is None
    assert app.metadata()["output02_model_version"] == "fixture-rules-lr"
    assert "Output 02 · Commercial intent" in module.render_report(result)


def test_commercial_failure_does_not_erase_content_or_language(app):
    class Broken:
        preprocessing = json.loads(
            (ROOT / "experiments/output_01/configs/preprocessing_v1.json").read_text()
        )

        def predict_batch(self, records):
            raise RuntimeError("unavailable")

    app.commercial = Broken()
    app.language = LanguageFixture()
    row = app.predict({"captions": [{"caption": "A cooking guide"}]})["rows"][0]
    assert row["commercial"]["status"] == "unavailable"
    assert row["prediction"]["status"] == row["language"]["status"] == "completed"


def test_language_worker_rules(config_unused=None):
    # Bundle loading is tested separately in Output03; verify explicit no-config behavior here.
    from unittest.mock import patch

    from tools.output01_viewer.language import worker

    with patch("experiments.output_03.brandbridge_output03.inference.load_bundle") as load:
        load.return_value.predict_batch.side_effect = [
            [{"language_group": "Unclear", "language_confidence": None}],
            ValueError("invalid input"),
        ]
        result = worker("fixture", [{"post_id": "one"}, {"post_id": "two"}])
    assert result[0]["status"] == "completed" and result[0]["language_confidence"] is None
    assert result[1] == {"status": "failed", "error_code": "invalid_language_input"}


def test_viewer_mixes_use_independent_denominators_and_exports(app):
    data = app.predict({"captions": [{"caption": "one"}, {"caption": "two"}, {"caption": "three"}]})
    rows = data["rows"]
    rows[0]["language"] = {"status": "completed", "language_group": "Hinglish"}
    rows[1]["language"] = {"status": "completed", "language_group": "English"}
    rows[2]["language"] = {"status": "failed"}
    rows[0]["commercial"] = {"status": "completed", "commercial_intent": "Organic"}
    rows[1]["commercial"] = {"status": "pending"}
    rows[2]["commercial"] = {"status": "gated", "commercial_intent": "Organic"}
    language = module.component_mix(rows, "language", "language_group")
    commercial = module.component_mix(rows, "commercial", "commercial_intent")
    assert language["completed"] == 2
    assert [v["percentage"] for v in language["distribution"]] == [50, 50]
    assert commercial["completed"] == 1
    assert commercial["distribution"] == [{"name": "Organic", "count": 1, "percentage": 100}]
    assert commercial["statuses"] == {"completed": 1, "pending": 1, "gated": 1}
    report = module.render_report(data)
    assert "Language mix" in report and "Commercial mix" in report
    assert "50.00%" in report and "100.00%" in report
    assert "not a stored creator aggregate" in report
    rows[0]["language"]["language_group"] = "<unsafe>"
    assert "&lt;unsafe&gt;" in module.render_report(data)


def test_viewer_mix_empty_or_unavailable_is_not_a_negative():
    for rows in ([], [{}, {"language": {"status": "completed", "language_group": None}}]):
        result = module.component_mix(rows, "language", "language_group")
        assert result["completed"] == 0 and result["distribution"] == []
