"""Read-only summary behavior with metadata-only excluded fixtures."""

import csv
import json
from types import SimpleNamespace
from uuid import uuid4

from app.services import output02_03_audit as module


def test_excluded_metadata_never_loads_captions_and_empty_counts_are_explicit(
    monkeypatch, tmp_path
):
    excluded_id = uuid4()

    class Repo:
        def __init__(self, db):
            pass

        def identity_metadata(self):
            return [SimpleNamespace(id=excluded_id, creator_id=uuid4(), role="test")]

        def prediction_ids(self, output, model_version):
            return []

        def model(self, model_version):
            return SimpleNamespace(
                status="candidate", metrics_json={"validation_status": "not_human_reviewed"}
            )

        def source_rows(self, ids):
            assert not ids, "Excluded content must never be loaded"
            return []

    monkeypatch.setattr(module, "AuxiliaryRepository", Repo)
    result = module.audit(
        object(), SimpleNamespace(allowed=lambda item: False), tmp_path / "report"
    )
    assert result["passed"]
    assert result["source_scope_excluded_metadata_only"] == 1
    assert result["test_accessed"] is False
    for output in ("02", "03"):
        report = result["outputs"][output]
        assert report["coverage"] is None
        assert report["agreement"]["known_source"] == 0
        assert report["agreement"]["matches"] == 0
        assert report["agreement"]["agreement"] is None
        assert report["review_export"]["rows"] == 0
        with open(report["review_export"]["path"], newline="") as stream:
            assert list(csv.DictReader(stream)) == []
    saved = json.loads((tmp_path / "report/verification_and_summary.json").read_text())
    assert saved["accuracy_evaluation"] is False
    assert (tmp_path / "report/distribution_counts.csv").is_file()
