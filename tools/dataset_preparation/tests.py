"""Synthetic invariants; no live database, GUI or model inference."""

import copy
import importlib.util
import tempfile
import unittest
from pathlib import Path
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Session

from tools.caption_classifier import core, storage_tests
from tools.caption_classifier.datasets import Datasets

from . import logic


class PreparationTests(storage_tests.StorageTests):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from .models import Membership, Split

        cls.split_model, cls.membership_model = Split, Membership

    def setUp(self):
        super().setUp()
        from .service import Preparation

        self.datasets = Datasets(self.engine)
        self.prep = Preparation(self.engine)
        self.posts = [
            dict(
                post_id=f"p{i}",
                creator_id=f"c{i}",
                caption=f"Caption {i}",
                caption_sha256=core.caption_hash(f"Caption {i}"),
            )
            for i in range(18)
        ]
        self.ds = self.datasets.create(
            "Dataset_01", "Tester", {"posts": self.posts}, "json", {"selection": "synthetic"}
        )
        self.reviews = [
            dict(
                post_id=p["post_id"],
                caption_sha256=p["caption_sha256"],
                status="Saved",
                annotation_origin="human independent" if i % 2 else "AI-assisted",
                revision=1,
                reviewer="A",
                labels={
                    "Topic": ["Beauty & personal care"] if i % 3 else ["Fashion & accessories"],
                    "Purpose": ["Review/evaluation"] if i % 4 else ["Unable to determine"],
                },
            )
            for i, p in enumerate(self.posts)
        ]
        self.ref = self.datasets.freeze_reference(
            self.ds, "Reference_v1", "Tester", self.reviews, independent=False
        )["id"]

    def data(self):
        return self.prep.sources(self.ds, self.ref)

    def preview(self):
        return self.prep.preview(self.ds, self.ref)

    def test_reproducible_creator_separated_membership(self):
        data = self.data()
        one = logic.preview(data)
        two = logic.preview(copy.deepcopy(data))
        self.assertEqual(one, two)
        self.assertTrue(one["feasible"])
        self.assertEqual(set(one["membership"]), {p["post_id"] for p in self.posts})
        self.assertEqual(set(one["membership"].values()), set(logic.PARTITIONS))
        self.assertEqual(one["validation"]["creator_overlap"], 0)
        data["dataset"]["posts"].reverse()
        data["labels"].reverse()
        self.assertEqual(logic.preview(data)["membership"], one["membership"])

    def test_transitive_collaborative_and_duplicate_grouping(self):
        posts = copy.deepcopy(self.posts[:6])
        posts[0]["collaborative_creator_ids"] = ["c1"]
        posts[1]["caption"] = "Shared caption"
        posts[2]["caption"] = "Shared  caption"
        posts[2]["collaborative_creator_ids"] = ["c3"]
        grouping, diag = logic.groups(posts)
        group = next(ids for ids in grouping.values() if "p0" in ids)
        self.assertEqual(set(group), {"p0", "p1", "p2", "p3"})
        self.assertEqual(diag["normalized_duplicate_sets"], 1)
        posts[4]["caption"] = ""
        posts[5]["caption"] = " "
        grouping, _ = logic.groups(posts)
        self.assertEqual(len(grouping), 3)
        self.assertNotEqual(
            next(g for g, ids in grouping.items() if "p4" in ids),
            next(g for g, ids in grouping.items() if "p5" in ids),
        )

    def test_normalization_conservative(self):
        self.assertEqual(logic.normalized_caption(" cafe\u0301\n x "), "café x")
        self.assertNotEqual(logic.normalized_caption("A!"), logic.normalized_caption("a"))

    def test_allocator_keeps_transitive_components_indivisible(self):
        data = self.data()
        posts = data["dataset"]["posts"]
        posts[0]["collaborative_creator_ids"] = [posts[1]["creator_id"]]
        posts[1]["collaborative_creator_ids"] = [posts[2]["creator_id"]]
        proposed = logic.preview(data)
        self.assertEqual(len({proposed["membership"][p["post_id"]] for p in posts[:3]}), 1)
        bad = dict(proposed["membership"])
        bad[posts[0]["post_id"]] = next(
            x for x in logic.PARTITIONS if x != bad[posts[0]["post_id"]]
        )
        with self.assertRaisesRegex(ValueError, "overlap"):
            logic.validate_membership(data, bad, proposed["group_ids"])

    def test_shared_platform_identity_connects_different_captions(self):
        posts = copy.deepcopy(self.posts[:3])
        for p in posts[:2]:
            p.update(platform="INSTAGRAM", external_content_id="same-post")
        grouping, diagnostics = logic.groups(posts)
        self.assertEqual(len(grouping), 2)
        self.assertEqual(diagnostics["shared_platform_post_sets"], 1)

    def test_missing_creator_and_infeasible_overview(self):
        data = self.data()
        data["dataset"]["posts"][0].pop("creator_id")
        proposed = logic.preview(data)
        self.assertFalse(proposed["feasible"])
        self.assertIn("p0", proposed["warnings"][0])
        self.assertEqual(proposed["overview"]["captions"], 18)
        for p in data["dataset"]["posts"]:
            p["creator_id"] = "one"
        proposed = logic.preview(data)
        self.assertFalse(proposed["feasible"])
        self.assertIn("three nonempty", proposed["warnings"][0])
        with self.assertRaises(ValueError):
            self.prep.save(self.ds, self.ref, proposed, "Split", "Tester")

    def test_partial_unresolved_origins_and_rare_support(self):
        data = self.data()
        overall = logic.overview(data)
        self.assertEqual(overall["dimensions"]["Purpose"]["covered"], 13)
        self.assertEqual(overall["dimensions"]["Topic"]["origins"]["AI-assisted"], 9)
        self.assertEqual(
            overall["reference_exclusions"]["Purpose"]["excluded_reasons"]["dimension_unresolved"],
            5,
        )
        data["labels"] = [
            r for r in data["labels"] if r["dimension"] != "Topic" or r["post_id"] == "p0"
        ]
        proposed = logic.preview(data)
        self.assertTrue(proposed["warnings"])
        self.assertTrue(
            proposed["overview"]["dimensions"]["Topic"]["labels"]["Fashion & accessories"]["rare"]
        )

    def test_hash_mismatch(self):
        data = self.data()
        data["labels"][0]["caption_sha256"] = "wrong"
        with self.assertRaisesRegex(ValueError, "Reference caption hash"):
            logic.preview(data)
        data = self.data()
        data["dataset"]["posts"][0]["caption"] = "changed"
        with self.assertRaises(ValueError):
            logic.overview(data)

    def test_empty_reference_keeps_captions_and_masks_unavailable(self):
        empty = self.datasets.freeze_reference(self.ds, "Empty", "Tester", [], independent=True)[
            "id"
        ]
        proposed = self.prep.preview(self.ds, empty)
        self.assertTrue(proposed["feasible"])
        self.assertEqual(proposed["overview"]["dimensions"]["Topic"]["covered"], 0)
        self.assertEqual(len(proposed["membership"]), len(self.posts))
        receipt = self.prep.save(self.ds, empty, proposed, "Empty references split", "Tester")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "export"
            self.prep.export(receipt["id"], path)
            train = core.read_json(path / "training/train_supervised.json")
            self.assertTrue(
                all(
                    row["dimension_available"] == {"Topic": False, "Purpose": False}
                    for row in train["posts"]
                )
            )

    def test_reference_hash_corruption_rejected(self):
        from tools.caption_classifier.models import ReferenceLabel

        with Session(self.engine) as session, session.begin():
            row = session.scalar(
                sa.select(ReferenceLabel).where(ReferenceLabel.reference_id == UUID(self.ref))
            )
            row.provenance = [{"reviewer": "changed", "origin": "unknown"}]
        with self.assertRaisesRegex(ValueError, "reference hash mismatch"):
            self.data()

    def test_assisted_only_reference_survives_split_freeze_and_load(self):
        ref = self.datasets.freeze_reference(
            self.ds, "Assisted", "Tester", self.reviews, origin_mode="ai_assisted_human"
        )["id"]
        proposed = self.prep.preview(self.ds, ref)
        self.assertEqual(proposed["overview"]["dimensions"]["Topic"]["covered"], 9)
        exclusions = proposed["overview"]["reference_exclusions_by_post"]
        self.assertTrue(
            any(
                "not_ai_assisted_human_reviewed" in row["dimensions"].get("Topic", {})
                for row in exclusions
            )
        )
        receipt = self.prep.save(self.ds, ref, proposed, "Assisted split", "Tester")
        data, _ = self.prep.load(receipt["id"])
        self.assertEqual(data["reference"]["options"]["review_mode"], "ai_assisted_human")

    def test_version_idempotence_and_reexport(self):
        proposed = self.preview()
        one = self.prep.save(self.ds, self.ref, proposed, "Split_v1", "Tester")
        same = self.prep.save(self.ds, self.ref, proposed, "Split_v1", "Tester")
        self.assertEqual(one["id"], same["id"])
        self.assertTrue(same["reused"])
        two = self.prep.save(
            self.ds, self.ref, self.prep.preview(self.ds, self.ref, seed=7), "Split_v2", "Tester"
        )
        self.assertEqual(two["version"], 2)
        _, loaded = self.prep.load(one["id"])
        self.assertEqual(loaded["membership"], proposed["membership"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "export"
            self.prep.export(one["id"], path)
            self.assertTrue((path / "report.html").exists())
            allowed = {"post_id", "caption", "caption_sha256"}
            for partition in logic.PARTITIONS:
                source = core.read_json(path / "model_inputs" / f"{partition}.json")
                self.assertNotIn("reference_id", source)
                self.assertTrue(all(set(p) == allowed for p in source["posts"]))
                bundle = core.prepare(path / "model_inputs" / f"{partition}.json")
                self.assertEqual(bundle["source_split"]["partition"], partition)
                self.assertEqual(bundle["source_dataset_id"], self.ds)
            train = core.read_json(path / "training/train_supervised.json")
            for row in train["posts"]:
                self.assertEqual(
                    row["dimension_available"]["Purpose"], int(row["post_id"][1:]) % 4 != 0
                )
                if not row["dimension_available"]["Purpose"]:
                    self.assertIsNone(row["labels"]["Purpose"])
            with self.assertRaises(FileExistsError):
                self.prep.export(one["id"], path)

    def test_stale_preview_reference_and_identity_change(self):
        from tools.caption_classifier.models import DatasetItem, ReferenceSet

        proposed = self.preview()
        with Session(self.engine) as s, s.begin():
            r = s.get(ReferenceSet, UUID(self.ref))
            r.source_reviews = r.source_reviews + [{"note": "changed"}]
        with self.assertRaisesRegex(ValueError, "Stale preview"):
            self.prep.save(self.ds, self.ref, proposed, "Split", "Tester")
        proposed = self.preview()
        with Session(self.engine) as s, s.begin():
            row = s.scalar(sa.select(DatasetItem).where(DatasetItem.dataset_id == UUID(self.ds)))
            row.snapshot = dict(row.snapshot, creator_id="changed")
        with self.assertRaisesRegex(ValueError, "Stale preview"):
            self.prep.save(self.ds, self.ref, proposed, "Split", "Tester")

    def test_rollback(self):
        proposed = self.preview()

        def fail(*args):
            raise RuntimeError("forced write failure")

        sa.event.listen(self.membership_model, "before_insert", fail)
        try:
            with self.assertRaises(RuntimeError):
                self.prep.save(self.ds, self.ref, proposed, "Split", "Tester")
        finally:
            sa.event.remove(self.membership_model, "before_insert", fail)
        self.assertEqual(self.prep.list(self.ds), [])
        with Session(self.engine) as s:
            self.assertEqual(
                s.scalar(sa.select(sa.func.count()).select_from(self.membership_model)), 0
            )

    def test_saved_membership_tampering_rejected(self):
        receipt = self.prep.save(self.ds, self.ref, self.preview(), "Split", "Tester")
        with Session(self.engine) as s, s.begin():
            row = s.scalar(sa.select(self.membership_model))
            row.group_id = "wrong"
        with self.assertRaisesRegex(ValueError, "Grouping IDs"):
            self.prep.load(receipt["id"])

    def test_preview_tampering_rejected(self):
        proposed = self.preview()
        proposed["membership"]["p0"] = "train"
        proposed["settings"]["algorithm"] = "fake"
        with self.assertRaises(ValueError):
            self.prep.save(self.ds, self.ref, proposed, "Split", "Tester")

    def test_ratios_and_creator_leak_validation(self):
        data = self.data()
        for ratios in ((0.5, 0.5, 0), (0.7, 0.2, 0.2), (float("nan"), 0.2, 0.8)):
            with self.assertRaises(ValueError):
                logic.preview(data, ratios)
        proposed = self.preview()
        proposed["membership"].pop("p0")
        with self.assertRaises(ValueError):
            logic.validate_membership(data, proposed["membership"], proposed["group_ids"])

    def test_console_and_migration(self):
        from tools.brandbridge_console.registry import facilities

        facility = next(f for f in facilities() if f.id == "dataset_preparation")
        self.assertEqual(facility.section, "Datasets & evaluation")
        self.assertEqual(facility.entry_point, "tools.dataset_preparation")
        path = (
            Path(__file__).resolve().parents[2] / "backend/alembic/versions/0015_dataset_splits.py"
        )
        spec = importlib.util.spec_from_file_location("split_migration", path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        self.assertEqual(migration.down_revision, "0014_classification_datasets")
        from io import StringIO

        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        output = StringIO()
        context = MigrationContext.configure(
            dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output}
        )
        with Operations.context(context):
            migration.upgrade()
        self.assertIn("CREATE TABLE classification_splits", output.getvalue())
        self.assertIn("FOREIGN KEY(reference_id)", output.getvalue())

    def create_split_prediction(self, split_id, partition, limit=None):
        from uuid import uuid4

        from tools.caption_classifier.split_runs import SplitRuns
        from tools.caption_classifier.storage import store

        source = self.root / (str(uuid4()) + ".json")
        core.write_json(source, SplitRuns(self.engine).inputs(split_id, partition))
        original = self.bundle
        self.bundle = core.prepare(source, limit=limit)
        try:
            result = self.result()
            result["inference_run_id"] = str(uuid4())
            receipt = store(self.engine, self.bundle, result, "Tester")
            return receipt, self.bundle, result
        finally:
            self.bundle = original

    def test_saved_split_inference_whitelist_and_partition_evaluation(self):
        from tools.caption_classifier.split_runs import SplitRuns

        split = self.prep.save(self.ds, self.ref, self.preview(), "Split", "Tester")["id"]
        service = SplitRuns(self.engine)
        inputs = service.inputs(split, "development")
        self.assertTrue(
            all(set(p) == {"post_id", "caption", "caption_sha256"} for p in inputs["posts"])
        )
        self.assertNotIn("reference_id", inputs)
        receipt, _, _ = self.create_split_prediction(split, "development")
        self.assertEqual([r["id"] for r in service.runs(split, "development")], [receipt["run_id"]])
        self.assertEqual(service.runs(split, "test"), [])
        result = service.evaluate(
            split, "development", [receipt["run_id"]], ["Topic", "Purpose"], "Tester"
        )
        self.assertEqual(result["split"]["partition"], "development")
        self.assertEqual(result["split"]["captions"], len(inputs["posts"]))
        from tools.caption_classifier.split_runs import evaluation_report

        report = evaluation_report(result)
        self.assertIn("Micro F1", report)
        self.assertIn("Eligible references", report)
        expected = {p["post_id"] for p in inputs["posts"]}
        self.assertEqual({k[0] for k in result["common_keys"]["Topic"]}, expected)
        self.assertEqual(
            result["runs"][receipt["run_id"]]["metrics"]["Topic"]["captions"], len(expected)
        )
        with self.assertRaisesRegex(ValueError, "does not belong"):
            service.evaluate(split, "test", [receipt["run_id"]], ["Topic"], "Tester")

    def test_sample_evaluation_reports_missing_predictions(self):
        from tools.caption_classifier.split_runs import SplitRuns

        split = self.prep.save(self.ds, self.ref, self.preview(), "Split", "Tester")["id"]
        receipt, _, _ = self.create_split_prediction(split, "development", limit=1)
        result = SplitRuns(self.engine).evaluate(
            split, "development", [receipt["run_id"]], ["Topic"], "Tester"
        )
        self.assertEqual(len(result["common_keys"]["Topic"]), 1)
        self.assertEqual(
            result["missing_reference_matches_by_run"][receipt["run_id"]]["Topic"],
            result["split"]["eligible_reference_counts"]["Topic"] - 1,
        )

    def test_mislabelled_split_predictions_rejected_before_save(self):
        from tools.caption_classifier.split_runs import SplitRuns
        from tools.caption_classifier.storage import store

        split = self.prep.save(self.ds, self.ref, self.preview(), "Split", "Tester")["id"]
        _, bundle, result = self.create_split_prediction(split, "development")
        bundle = copy.deepcopy(bundle)
        bundle["source_split"]["partition"] = "test"
        bundle["bundle_hash"] = core.digest({k: v for k, v in bundle.items() if k != "bundle_hash"})
        result = copy.deepcopy(result)
        result["bundle_hash"] = bundle["bundle_hash"]
        with self.assertRaisesRegex(ValueError, "outside its declared partition"):
            store(self.engine, bundle, result, "Tester")
        for model, partition in [("unknown", "development"), ("mdeberta", "invalid")]:
            with self.assertRaises(ValueError):
                SplitRuns(self.engine).inputs(split, partition, model)


if __name__ == "__main__":
    unittest.main()
