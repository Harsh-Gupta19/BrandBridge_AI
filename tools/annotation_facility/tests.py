# ruff: noqa: E402
# Standalone tests add the backend import path before importing mappings.
"""Meaningful workflow tests; synthetic sources and isolated SQLite contract harness."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import sqlalchemy as sa
from app.database.base import Base
from app.models import CreatorContentItem, CreatorProfile, SocialAccount, User
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from .labels import DIMENSIONS, SCHEMA, UNKNOWN
from .models import TABLES, Suggestion, Task
from .policy_tests import PolicyTests  # noqa: F401 - Included in this unittest module's suite.
from .service import Service


@compiles(JSONB, "sqlite")
def json_sqlite(type_, compiler, **kwargs):
    return "JSON"


class FacilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = sa.create_engine("sqlite:///" + str(Path(self.temp.name) / "test.sqlite3"))

        @sa.event.listens_for(self.engine, "connect")
        def functions(connection, record):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.create_function("now", 0, lambda: "2026-10-07 00:00:00")

        tables = [
            m.__table__ for m in (User, CreatorProfile, SocialAccount, CreatorContentItem)
        ] + TABLES
        Base.metadata.create_all(self.engine, tables=tables)
        self.factory = sessionmaker(bind=self.engine, autoflush=False)
        self.service = Service(self.factory)
        self.creator, self.account = uuid4(), uuid4()
        self.ids = [uuid4() for _ in range(3)]
        with self.factory.begin() as session:
            user_id = uuid4()
            session.add(
                User(
                    id=user_id,
                    email="synthetic@example.invalid",
                    hashed_password="not-a-real-password",
                )
            )
            session.flush()
            session.add(
                CreatorProfile(
                    id=self.creator,
                    user_id=user_id,
                    display_name="Synthetic creator",
                    city="Delhi",
                    country_code="IN",
                    data_provenance="PUBLIC_OBSERVABLE",
                )
            )
            session.flush()
            session.add(
                SocialAccount(
                    id=self.account,
                    external_account_id="synthetic-test-account",
                    creator_id=self.creator,
                    handle="synthetic_creator",
                    platform="INSTAGRAM",
                    data_provenance="PUBLIC_OBSERVABLE",
                )
            )
            session.flush()
            for index, caption in enumerate(("Sunscreen works. #ad", "Travel trip", "")):
                session.add(
                    CreatorContentItem(
                        id=self.ids[index],
                        creator_id=self.creator,
                        social_account_id=self.account,
                        caption=caption,
                        media_type="POST",
                        data_provenance="PUBLIC_OBSERVABLE",
                        external_content_id=f"fake{index}",
                    )
                )
        self.filters = dict(task_type="caption classification", history="All", nonempty=True)

    def tearDown(self):
        self.engine.dispose()
        self.temp.cleanup()

    def task(self, ids=None, filters=None):
        filters = filters or self.filters
        posts = self.service.preview(filters)["posts"]
        if ids is not None:
            posts = [p for p in posts if p["post_id"] in {str(i) for i in ids}]
        return self.service.create_task("Synthetic round", "Alice", filters, posts)

    def payload(self, pid):
        with self.factory() as session:
            text = session.get(CreatorContentItem, pid).caption
        if not text:
            return dict(
                status="Saved",
                assessability="Missing/unusable",
                labels={d: [] for d in DIMENSIONS},
                evidence={},
                notes="",
            )
        return dict(
            status="Saved",
            assessability="Limited but partly labelable",
            labels={d: [UNKNOWN] for d in DIMENSIONS},
            evidence={},
            notes="Ambiguous synthetic text",
        )

    def suggestions(self, task):
        export = self.service.task_export(task)
        return dict(
            task_id=task,
            reviews=[
                dict(
                    self.payload(self.ids[0]),
                    post_id=str(self.ids[0]),
                    caption_sha256=export["posts"][0]["caption_hash"],
                )
            ],
        )

    def test_bulk_confirmation_requires_inspection_and_keeps_history(self):
        from .adapter import EditorStore
        from .bulk_review import BulkSession

        task = self.task([self.ids[0]])
        self.service.import_suggestions(task, self.suggestions(task), "Operator")
        pid = str(self.ids[0])
        bulk = BulkSession(EditorStore(self.service, task, "Alice"))
        saved, failed = bulk.confirm([pid])
        self.assertEqual(saved, [])
        self.assertIn(pid, failed)
        bulk.inspect(pid)
        self.assertEqual(self.service.review(task, pid, "Alice")["revision"], 0)
        saved, failed = bulk.confirm([pid])
        self.assertEqual(saved, [pid])
        self.assertEqual(failed, {})
        review = self.service.review(task, pid, "Alice")
        self.assertEqual(review["annotation_origin"], "AI-assisted")
        self.assertTrue(review["human_confirmed"])
        with self.assertRaises(ValueError):
            bulk.inspect(pid)

    def test_bulk_confirmation_rejects_concurrent_review(self):
        from .adapter import EditorStore
        from .bulk_review import BulkSession

        task = self.task([self.ids[0]])
        self.service.import_suggestions(task, self.suggestions(task), "Operator")
        pid = str(self.ids[0])
        bulk = BulkSession(EditorStore(self.service, task, "Alice"))
        bulk.inspect(pid)
        self.service.save(task, pid, "Alice", self.payload(self.ids[0]), 0)
        saved, failed = bulk.confirm([pid])
        self.assertEqual(saved, [])
        self.assertIn("Another window", failed[pid])
        self.assertEqual(self.service.review(task, pid, "Alice")["revision"], 1)

    def test_bulk_confirmation_rejects_changed_and_incomplete_suggestions(self):
        from .adapter import EditorStore
        from .bulk_review import BulkSession

        task = self.task([self.ids[0]])
        document = self.suggestions(task)
        self.service.import_suggestions(task, document, "Operator")
        pid = str(self.ids[0])
        bulk = BulkSession(EditorStore(self.service, task, "Alice"))
        bulk.inspect(pid)
        document["reviews"][0]["notes"] = "Revised suggestion"
        self.service.import_suggestions(task, document, "Operator")
        saved, failed = bulk.confirm([pid])
        self.assertEqual(saved, [])
        self.assertIn("changed", failed[pid])
        document["reviews"][0]["labels"] = {d: [] for d in DIMENSIONS}
        self.service.import_suggestions(task, document, "Operator")
        bulk.inspect(pid)
        saved, failed = bulk.confirm([pid])
        self.assertEqual(saved, [])
        self.assertIn(pid, failed)
        self.assertEqual(self.service.review(task, pid, "Alice")["revision"], 0)

    def test_classification_dataset_preserves_shared_creator_associations(self):
        from tools.caption_classifier.datasets import Datasets
        from tools.caption_classifier.models import Dataset, DatasetItem

        Base.metadata.create_all(self.engine, tables=[Dataset.__table__, DatasetItem.__table__])
        other_creator, other_account = uuid4(), uuid4()
        with self.factory.begin() as session:
            session.add(CreatorProfile(id=other_creator, display_name="Collaborator",
                                      data_provenance="PUBLIC_OBSERVABLE"))
            session.flush()
            session.add(SocialAccount(id=other_account, creator_id=other_creator,
                                      platform="INSTAGRAM", handle="collaborator",
                                      data_provenance="PUBLIC_OBSERVABLE"))
            session.flush()
            session.add(CreatorContentItem(creator_id=other_creator, social_account_id=other_account,
                external_content_id="fake0", caption="Different shared caption",
                media_type="POST", data_provenance="PUBLIC_OBSERVABLE"))
        datasets = Datasets(self.engine)
        selected = [p for p in self.service.preview(self.filters)["posts"]
                    if p["post_id"] == str(self.ids[0])]
        did = datasets.freeze_database_selection("Shared", "Alice", self.filters, selected)
        post = datasets.export(did)["posts"][0]
        self.assertEqual(set(post["collaborative_creator_ids"]),
                         {str(self.creator), str(other_creator)})

    def test_classification_annotation_source_can_find_reviews_across_tasks(self):
        from tools.caption_classifier.datasets import Datasets
        from tools.caption_classifier.models import Dataset, DatasetItem, ReferenceSet, ReferenceLabel

        Base.metadata.create_all(self.engine,tables=[model.__table__ for model in
            (Dataset,DatasetItem,ReferenceSet,ReferenceLabel)])
        source_task=self.task([self.ids[0]])
        reviewed_task=self.task([self.ids[0]])
        pid=str(self.ids[0])
        self.service.import_suggestions(reviewed_task,self.suggestions(reviewed_task),'Operator')
        self.service.mark_exposed(reviewed_task,pid,'Alice')
        payload=self.payload(self.ids[0])
        payload['labels']['Topic']=['Beauty & personal care']
        payload['labels']['Purpose']=['Information/explanation']
        caption=self.service.task_export(reviewed_task)['posts'][0]['caption']
        excerpt={'start':0,'end':len(caption),'excerpt':caption}
        payload['evidence']={'Topic|Beauty & personal care':[excerpt],
                             'Purpose|Information/explanation':[excerpt]}
        self.service.save(reviewed_task,pid,'Alice',payload,0)
        datasets=Datasets(self.engine)
        document=datasets.task_source(source_task)
        info={'task_id':source_task}
        did=datasets.create('Task captions','Alice',document,'annotation_task',info)
        scoped=datasets.coverage(did,origin_mode='ai_assisted_human',review_scope='selected_task')
        self.assertEqual(scoped['Topic']['excluded_reasons'],{'no_review':1})
        matching=datasets.coverage(did,origin_mode='ai_assisted_human',review_scope='all_matching_tasks')
        self.assertEqual(matching['Topic']['included'],1)
        selected=datasets.reviewed_selection(document,'annotation_task',info,'ai_assisted_human',
            review_scope='all_matching_tasks',require_both=True)
        self.assertEqual(selected['post_ids'],[pid])
        self.assertEqual(datasets.reviewed_selection(document,'annotation_task',info,
            'independent_human',review_scope='all_matching_tasks')['post_ids'],[])
        datasets.freeze_reference(did,'Across tasks','Alice',origin_mode='ai_assisted_human',
                                  review_scope='all_matching_tasks')
        ref=datasets.references(did)[0]
        self.assertEqual(ref['options']['review_scope'],'all_matching_tasks')
        self.assertEqual(ref['coverage']['Purpose']['included'],1)
        with self.assertRaises(ValueError):datasets.current_reviews(did,'invalid')
        payload['labels']['Purpose']=[UNKNOWN]
        payload['evidence'].pop('Purpose|Information/explanation')
        self.service.save(reviewed_task,pid,'Alice',payload,1)
        self.assertEqual(datasets.reviewed_selection(document,'annotation_task',info,
            'ai_assisted_human',require_both=True)['post_ids'],[])
        self.assertEqual(datasets.reviewed_selection(document,'annotation_task',info,
            'ai_assisted_human',require_both=False)['post_ids'],[pid])

    def test_filtering_and_history_scoped_by_type(self):
        filters = dict(
            self.filters,
            platform="INSTAGRAM",
            creator="synthetic",
            city="Delhi",
            country="IN",
            caption_contains="Sunscreen",
        )
        self.assertEqual(self.service.preview(filters)["total"], 1)
        task = self.task([self.ids[0]])
        self.assertEqual(
            self.service.preview(dict(self.filters, history="Not previously selected"))["total"], 1
        )
        prior = self.service.preview(dict(self.filters, history="Previously selected"))["posts"]
        self.assertEqual(prior[0]["history"][0]["task_id"], task)
        self.assertEqual(
            self.service.preview(
                dict(self.filters, task_type="other task", history="Not previously selected")
            )["total"],
            2,
        )
        self.assertEqual(
            self.service.preview(dict(self.filters, history="Selected but not completed"))["total"],
            1,
        )
        self.service.save(task, str(self.ids[0]), "Alice", self.payload(self.ids[0]), 0)
        self.assertEqual(
            self.service.preview(dict(self.filters, history="Previously completed"))["total"], 1
        )
        self.assertEqual(
            self.service.preview(dict(self.filters, history="Selected but not completed"))["total"],
            0,
        )

    def test_fixed_snapshot_survives_source_change_and_deletion(self):
        task = self.task([self.ids[0]])
        original = self.service.task_export(task)["posts"][0]["caption"]
        with self.factory.begin() as session:
            row = session.get(CreatorContentItem, self.ids[0])
            row.caption = "Changed"
        self.assertEqual(self.service.task_export(task)["posts"][0]["caption"], original)
        with self.factory.begin() as session:
            session.delete(session.get(CreatorContentItem, self.ids[0]))
        value = dict(
            status="Draft",
            assessability="",
            labels={d: [] for d in DIMENSIONS},
            evidence={},
            notes="Draft",
        )
        self.service.save(task, str(self.ids[0]), "Alice", value, 0)
        self.assertEqual(self.service.task_export(task)["posts"][0]["caption"], original)

    def test_changed_preview_rejected_atomically(self):
        selected = self.service.preview(self.filters)["posts"]
        with self.factory.begin() as session:
            session.get(CreatorContentItem, self.ids[0]).caption = "Changed"
        with self.assertRaisesRegex(ValueError, "changed"):
            self.service.create_task("Round", "Alice", self.filters, selected)
        with self.factory() as session:
            self.assertEqual(session.scalar(sa.select(sa.func.count()).select_from(Task)), 0)

    def test_fresh_selection_revalidated_at_creation(self):
        filters = dict(self.filters, history="Not previously selected")
        selected = self.service.preview(filters)["posts"]
        self.task([self.ids[0]])
        with self.assertRaisesRegex(ValueError, "eligibility"):
            self.service.create_task("Round", "Alice", filters, selected)

    def test_multiple_reviewers_and_revision_conflict(self):
        task = self.task([self.ids[0]])
        value = self.payload(self.ids[0])
        self.service.save(task, str(self.ids[0]), "Alice", value, 0)
        self.service.save(task, str(self.ids[0]), "Bob", value, 0)
        with self.assertRaisesRegex(ValueError, "Another window"):
            self.service.save(task, str(self.ids[0]), "ALICE", value, 0)
        self.service.save(task, str(self.ids[0]), "Alice", value, 1)
        export = self.service.export_reviews(task)
        self.assertEqual(len(export["reviews"]), 2)
        self.assertEqual(len(export["history"]), 3)

    def test_suggestions_do_not_confirm_and_exposure_is_per_reviewer(self):
        task = self.task([self.ids[0]])
        document = self.suggestions(task)
        self.assertEqual(self.service.import_suggestions(task, document, "Operator")["imported"], 1)
        self.assertEqual(self.service.import_suggestions(task, document, "Operator")["imported"], 0)
        self.assertEqual(
            self.service.review(task, str(self.ids[0]), "Alice")["status"], "Not reviewed"
        )
        self.service.mark_exposed(task, str(self.ids[0]), "Alice")
        result = self.service.save(task, str(self.ids[0]), "Alice", self.payload(self.ids[0]), 0)
        self.assertEqual(result["annotation_origin"], "AI-assisted")
        result = self.service.save(task, str(self.ids[0]), "Bob", self.payload(self.ids[0]), 0)
        self.assertEqual(result["annotation_origin"], "human independent")
        again = self.task([self.ids[0]])
        result = self.service.save(again, str(self.ids[0]), "Alice", self.payload(self.ids[0]), 0)
        self.assertEqual(result["annotation_origin"], "AI-assisted")

    def test_invalid_ai_batch_rolls_back(self):
        task = self.task([self.ids[0]])
        doc = self.suggestions(task)
        doc["reviews"].append(dict(doc["reviews"][0], post_id=str(self.ids[1])))
        with self.assertRaises(ValueError):
            self.service.import_suggestions(task, doc, "Operator")
        self.assertIsNone(self.service.suggestion(task, str(self.ids[0])))

    def test_wrong_task_hash_and_duplicate_ai_sources(self):
        task = self.task([self.ids[0]])
        doc = self.suggestions(task)
        for changed in (
            dict(doc, task_id=str(uuid4())),
            dict(doc, reviews=[dict(doc["reviews"][0], caption_sha256="wrong")]),
            dict(doc, reviews=doc["reviews"] * 2),
        ):
            with self.assertRaises(ValueError):
                self.service.import_suggestions(task, changed, "Operator")

    def test_bad_evidence_and_unknown_labels_rejected(self):
        task = self.task([self.ids[0]])
        value = self.payload(self.ids[0])
        value["labels"]["Topic"] = ["Beauty & personal care"]
        value["evidence"] = {
            "Topic|Beauty & personal care": [dict(start=0, end=9, excerpt="invented")]
        }
        with self.assertRaises(ValueError):
            self.service.save(task, str(self.ids[0]), "Alice", value, 0)
        value = self.payload(self.ids[0])
        value["labels"]["Language"] = ["Invalid language"]
        with self.assertRaises(ValueError):
            self.service.save(task, str(self.ids[0]), "Alice", value, 0)

    def test_partial_suggestion_import_draft_and_confirmation(self):
        from .adapter import EditorStore

        task = self.task([self.ids[0]])
        doc = self.suggestions(task)
        review = doc["reviews"][0]
        for key in ("status", "assessability", "notes"):
            review.pop(key, None)
        review["labels"] = {"Topic": ["Beauty & personal care"]}
        review["evidence"] = {
            "Topic|Beauty & personal care": [dict(start=0, end=9, excerpt="Sunscreen")]
        }
        self.assertEqual(self.service.import_suggestions(task, doc, "Operator")["imported"], 1)
        self.assertEqual(self.service.import_suggestions(task, doc, "Operator")["imported"], 0)
        suggestion = self.service.suggestion(task, str(self.ids[0]))
        self.assertEqual(suggestion["status"], "Needs another look")
        self.assertEqual(suggestion["assessability"], "")
        self.assertEqual(suggestion["labels"]["Purpose"], [])
        self.assertEqual(suggestion["labels"]["Disclosure"], [])
        self.assertEqual(suggestion["notes"], "")
        with self.factory() as session:
            stored = session.scalar(sa.select(Suggestion)).payload
            self.assertEqual(stored["status"], "Needs another look")
            self.assertEqual(set(stored["labels"]), set(DIMENSIONS))
        store = EditorStore(self.service, task, "Alice")
        store.mark_exposed(str(self.ids[0]))
        self.assertEqual(store.review(str(self.ids[0]))["status"], "Not reviewed")
        store.save(str(self.ids[0]), dict(suggestion, status="Draft"))
        value = dict(suggestion, status="Saved", assessability="Sufficient to label")
        with self.assertRaisesRegex(ValueError, "Choose Subject"):
            store.save(str(self.ids[0]), value)
        self.assertEqual(store.review(str(self.ids[0]))["status"], "Draft")
        for dimension in DIMENSIONS:
            if not value["labels"][dimension]:
                value["labels"][dimension] = [UNKNOWN]
        store.save(str(self.ids[0]), value)
        saved = store.review(str(self.ids[0]))
        self.assertEqual(saved["status"], "Saved")
        self.assertTrue(saved["human_confirmed"])
        self.assertEqual(saved["annotation_origin"], "AI-assisted")

    def test_empty_suggestion_and_legacy_missing_status(self):
        task = self.task([self.ids[0]])
        doc = self.suggestions(task)
        review = doc["reviews"][0]
        for key in ("status", "assessability", "labels", "evidence", "notes"):
            review.pop(key, None)
        self.service.import_suggestions(task, doc, "Operator")
        with self.factory.begin() as session:
            row = session.scalar(sa.select(Suggestion))
            row.payload = dict(review)  # Simulate a previously stored, unnormalized AI response.
        loaded = self.service.suggestion(task, str(self.ids[0]))
        self.assertEqual(loaded["status"], "Needs another look")
        self.assertEqual(loaded["labels"], {d: [] for d in DIMENSIONS})
        self.assertEqual(loaded["evidence"], {})
        self.assertEqual(
            self.service.review(task, str(self.ids[0]), "Alice")["status"], "Not reviewed"
        )

    def test_partial_import_still_rejects_invalid_labels_and_evidence(self):
        task = self.task([self.ids[0]])
        doc = self.suggestions(task)
        review = doc["reviews"][0]
        review["labels"] = {"Topic": ["Beauty & personal care"]}
        review["evidence"] = {}
        with self.assertRaisesRegex(ValueError, "Attach caption evidence"):
            self.service.import_suggestions(task, doc, "Operator")
        review["labels"] = {"Language": ["Invalid language"]}
        with self.assertRaisesRegex(ValueError, "Unsupported label"):
            self.service.import_suggestions(task, doc, "Operator")
        review["labels"] = {"Unexpected": []}
        with self.assertRaisesRegex(ValueError, "known dimensions"):
            self.service.import_suggestions(task, doc, "Operator")
        review["labels"] = {"Topic": ["Beauty & personal care"]}
        review["evidence"] = {
            "Topic|Beauty & personal care": [dict(start=0, end=9, excerpt="invented")]
        }
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.service.import_suggestions(task, doc, "Operator")
        self.assertIsNone(self.service.suggestion(task, str(self.ids[0])))

    def test_partial_suggestion_loads_actual_editor_fields(self):
        from .editor import App

        class Widget:
            def set(self, value):
                self.value = value

            def get(self):
                return getattr(self, "value", "")

            def configure(self, **kwargs):
                pass

            def delete(self, *args):
                pass

            def insert(self, *args):
                pass

            def edit_modified(self, *args):
                pass

        task = self.task([self.ids[0]])
        doc = self.suggestions(task)
        review = doc["reviews"][0]
        review.pop("status")
        review.pop("assessability")
        review["labels"] = {"Language": ["English"]}
        self.service.import_suggestions(task, doc, "Operator")
        app = App.__new__(App)
        app.current = self.service.task_export(task)["posts"][0]
        app.vars = {"Language": {"English": Widget()}, "Topic": {"Other": Widget()}}
        for name in (
            "assess",
            "subjectunknown",
            "subjects",
            "subjectentry",
            "notes",
            "reviewstatus",
        ):
            setattr(app, name, Widget())
        app.update_targets = lambda: None
        app.apply_fields(self.service.suggestion(task, str(self.ids[0])))
        self.assertEqual(app.assess.get(), "")
        self.assertTrue(app.vars["Language"]["English"].get())
        self.assertFalse(app.vars["Topic"]["Other"].get())
        self.assertEqual(app.subjects.get(), "")
        self.assertEqual(app.reviewstatus.get(), "Needs another look")
        self.assertEqual(app.evidence, {})
        self.assertIn(
            "Partial suggestions are allowed", self.service.task_export(task)["instructions"]
        )

    def test_draft_is_not_completion_and_manual_adapter_has_no_ai(self):
        from .adapter import EditorStore

        task = self.task([self.ids[0]])
        store = EditorStore(self.service, task, "Alice")
        self.assertIsNone(store.suggestion(str(self.ids[0])))
        self.assertEqual(store.posts()[0]["status"], "Not reviewed")
        value = self.payload(self.ids[0]) | {"status": "Draft"}
        store.review(str(self.ids[0]))
        store.save(str(self.ids[0]), value)
        self.assertEqual(
            self.service.preview(dict(self.filters, history="Previously completed"))["total"], 0
        )
        directory = store.export(Path(self.temp.name) / "exports")
        independent = json.loads((directory / "confirmed_independent.json").read_text())
        self.assertEqual(independent["reviews"], [])

    def test_empty_caption_can_be_saved_unusable(self):
        task = self.task([self.ids[2]], dict(self.filters, nonempty=False))
        result = self.service.save(task, str(self.ids[2]), "Alice", self.payload(self.ids[2]), 0)
        self.assertTrue(result["human_confirmed"])

    def test_schema_snapshot_and_new_ai_version_preserved(self):
        task = self.task([self.ids[0]])
        self.assertEqual(self.service.task_export(task)["label_schema"], SCHEMA)
        doc = self.suggestions(task)
        self.service.import_suggestions(task, doc, "Operator")
        doc["reviews"][0]["notes"] = "Revised suggestion"
        self.service.import_suggestions(task, doc, "Operator")
        self.assertEqual(
            self.service.suggestion(task, str(self.ids[0]))["notes"], "Revised suggestion"
        )
        self.assertEqual(len(self.service.export_reviews(task)["suggestions"]), 2)

    def test_manual_and_assisted_editor_loading(self):
        from .adapter import EditorStore
        from .editor import App

        class Widget:
            def configure(self, **kwargs):
                pass

            def delete(self, *args):
                pass

            def insert(self, *args):
                pass

            def tag_remove(self, *args):
                pass

        task = self.task([self.ids[0]])
        store = EditorStore(self.service, task, "Alice")
        app = App.__new__(App)
        app.store, app.rows, app.filtered = store, store.posts(), [str(self.ids[0])]
        app.auto_suggestions = False
        for name in ("title", "meta", "caption", "sourcebanner", "notice"):
            setattr(app, name, Widget())
        app.apply_fields = lambda value: setattr(app, "loaded_payload", value)
        app.load(str(self.ids[0]))
        self.assertEqual(app.loaded_payload["status"], "Not reviewed")
        self.service.import_suggestions(task, self.suggestions(task), "Operator")
        app.load(str(self.ids[0]))
        self.assertFalse(store.was_exposed(str(self.ids[0])))
        app.auto_suggestions = True
        app.load(str(self.ids[0]))
        self.assertTrue(store.was_exposed(str(self.ids[0])))
        self.assertEqual(
            self.service.review(task, str(self.ids[0]), "Alice")["status"], "Not reviewed"
        )

    def test_legacy_reviews_and_revised_policy_copy(self):
        from .labels import LEGACY_SCHEMA

        task = self.task([self.ids[0]])
        with self.factory.begin() as session:
            session.get(Task, UUID(task)).label_schema = LEGACY_SCHEMA
        value = self.payload(self.ids[0])
        value["labels"]["Disclosure"] = ["No explicit disclosure observed"]
        saved = self.service.save(task, str(self.ids[0]), "Alice", value, 0)
        self.assertEqual(saved["schema_version"], "1.0")
        doc = self.suggestions(task)
        doc["reviews"][0]["labels"]["Disclosure"] = ["No explicit disclosure observed"]
        self.service.import_suggestions(task, doc, "Operator")
        self.assertEqual(
            self.service.suggestion(task, str(self.ids[0]))["labels"]["Disclosure"],
            ["No explicit disclosure observed"],
        )
        original = self.service.task_export(task)
        with self.factory.begin() as session:
            session.get(CreatorContentItem, self.ids[0]).caption = "Changed source caption"
        copied = self.service.revised_policy_copy(task, "New policy round", "Alice")
        exported = self.service.task_export(copied)
        self.assertEqual(exported["label_schema"]["version"], "2.0")
        self.assertEqual(exported["posts"][0]["caption"], original["posts"][0]["caption"])
        self.assertEqual(
            self.service.review(copied, str(self.ids[0]), "Alice")["status"], "Not reviewed"
        )
        self.assertEqual(self.service.review(task, str(self.ids[0]), "Alice"), saved)
        self.assertIn("VERSION 1.0", original["label_guide"])
        self.assertIn("POLICY 2.0", exported["label_guide"])
        self.assertIn("brand_mentions", exported["response_template"]["reviews"][0])
        self.assertNotIn("brand_mentions", original["response_template"]["reviews"][0])
        wrong_policy = dict(doc, task_id=copied, policy_version="1.0")
        with self.assertRaisesRegex(ValueError, "policy_version"):
            self.service.import_suggestions(copied, wrong_policy, "Operator")

    def test_brand_records_round_trip_in_database_and_export(self):
        with self.factory.begin() as session:
            session.get(
                CreatorContentItem, self.ids[0]
            ).caption = "Love Moxie! BrandB disappoints. #ad"
        task = self.task([self.ids[0]])
        value = PolicyTests().payload()
        exported = self.service.task_export(task)
        doc = dict(
            task_id=task,
            policy_version="2.0",
            reviews=[
                dict(
                    value,
                    post_id=str(self.ids[0]),
                    caption_sha256=exported["posts"][0]["caption_sha256"],
                )
            ],
        )
        self.service.import_suggestions(task, doc, "Operator")
        suggestion = self.service.suggestion(task, str(self.ids[0]))
        self.service.mark_exposed(task, str(self.ids[0]), "Alice")
        saved = self.service.save(
            task, str(self.ids[0]), "Alice", dict(suggestion, status="Saved"), 0
        )
        self.assertEqual(saved["brand_mentions"], value["brand_mentions"])
        self.assertEqual(saved["schema_version"], "2.0")
        self.assertEqual(saved["annotation_origin"], "AI-assisted")
        self.assertEqual(
            self.service.export_reviews(task)["reviews"][0]["brand_mentions"],
            value["brand_mentions"],
        )


if __name__ == "__main__":
    unittest.main()
