"""Policy, per-brand evidence, subject selection and AI format compatibility tests."""

import copy
import unittest
from unittest.mock import patch

from .labels import (
    BRAND_EVALUATIONS,
    DIMENSIONS,
    LEGACY_SCHEMA,
    NO_BRAND_OR_DISCLOSURE,
    NO_COMMERCIAL,
    UNKNOWN,
    check_payload,
)
from .subjects import SUBJECT_CATALOG, add_subject


class PolicyTests(unittest.TestCase):
    caption = "Love Moxie! BrandB disappoints. #ad"

    def entry(self, excerpt):
        start = self.caption.index(excerpt)
        return dict(start=start, end=start + len(excerpt), excerpt=excerpt)

    def payload(self):
        labels = {dimension: [UNKNOWN] for dimension in DIMENSIONS}
        labels["Disclosure"] = ["Brand praised", "Paid advertisement/partnership disclosed"]
        return dict(
            status="Saved",
            assessability="Sufficient to label",
            labels=labels,
            evidence={"Disclosure|Paid advertisement/partnership disclosed": [self.entry("#ad")]},
            notes="",
            brand_mentions=[
                dict(
                    brand="Moxie", evaluation="Brand praised", evidence=[self.entry("Love Moxie!")]
                )
            ],
        )

    def test_praise_paid_and_per_brand_evidence(self):
        result = check_payload(self.caption, self.payload())
        self.assertEqual(result["brand_mentions"][0]["brand"], "Moxie")
        self.assertEqual(
            result["evidence"]["Disclosure|Brand praised"], [self.entry("Love Moxie!")]
        )

    def test_praise_with_commercial_absence_or_unclear(self):
        value = self.payload()
        for absence in (NO_COMMERCIAL, "Unclear"):
            value["labels"]["Disclosure"] = ["Brand praised", absence]
            value["evidence"] = {}
            check_payload(self.caption, value)

    def test_invalid_disclosure_combinations(self):
        value = self.payload()
        for conflict in (NO_COMMERCIAL, "Unclear", NO_BRAND_OR_DISCLOSURE, UNKNOWN):
            changed = copy.deepcopy(value)
            changed["labels"]["Disclosure"].append(conflict)
            with self.assertRaises(ValueError):
                check_payload(self.caption, changed)

    def test_two_brands_have_separate_evaluations(self):
        value = self.payload()
        value["labels"]["Disclosure"].append("Brand criticized")
        value["brand_mentions"].append(
            dict(
                brand="BrandB",
                evaluation="Brand criticized",
                evidence=[self.entry("BrandB disappoints.")],
            )
        )
        result = check_payload(self.caption, value)
        self.assertEqual(len(result["brand_mentions"]), 2)
        duplicate = copy.deepcopy(value)
        duplicate["brand_mentions"].append(
            dict(brand="Moxie", evaluation="Brand criticized", evidence=[self.entry("Love Moxie!")])
        )
        with self.assertRaisesRegex(ValueError, "One evaluation per brand"):
            check_payload(self.caption, duplicate)

    def test_confirm_requires_brand_record_but_draft_and_ai_can_be_partial(self):
        value = self.payload()
        value["brand_mentions"] = []
        value["evidence"]["Disclosure|Brand praised"] = [self.entry("Love Moxie!")]
        with self.assertRaisesRegex(ValueError, "Add a brand name"):
            check_payload(self.caption, value)
        check_payload(self.caption, dict(value, status="Draft"))
        check_payload(self.caption, value, suggestion=True)

    def test_brand_names_and_evidence_cannot_be_invented(self):
        value = self.payload()
        value["brand_mentions"][0]["brand"] = "InventedBrand"
        with self.assertRaisesRegex(ValueError, "exactly as written"):
            check_payload(self.caption, value)
        value = self.payload()
        value["brand_mentions"][0]["evidence"] = [self.entry("#ad")]
        with self.assertRaisesRegex(ValueError, "include its exact name"):
            check_payload(self.caption, value)

    def test_combined_absence_and_unusable(self):
        value = self.payload()
        value["brand_mentions"] = []
        value["evidence"] = {}
        value["labels"]["Disclosure"] = [NO_BRAND_OR_DISCLOSURE]
        check_payload(self.caption, value)
        value["assessability"] = "Missing/unusable"
        value["labels"] = {dimension: [] for dimension in DIMENSIONS}
        check_payload("", value)
        value["brand_mentions"] = self.payload()["brand_mentions"]
        with self.assertRaises(ValueError):
            check_payload("", value)

    def test_legacy_policy_keeps_old_absence_meaning(self):
        value = self.payload()
        value.pop("brand_mentions")
        value["evidence"] = {}
        value["labels"]["Disclosure"] = ["No explicit disclosure observed"]
        check_payload(self.caption, value, schema=LEGACY_SCHEMA)
        with self.assertRaisesRegex(ValueError, "Unsupported label"):
            check_payload(self.caption, value)

    def test_other_ai_plural_keys_nested_quotes_and_semicolon_subjects(self):
        value = dict(
            labels={"topics": ["Beauty & personal care"], "subjects": ["makeup; skincare"]},
            evidence={
                "topics": {"Beauty & personal care": ["makeup"]},
                "subjects": {"makeup; skincare": ["makeup and skincare"]},
            },
        )
        result = check_payload("I discuss makeup and skincare", value, suggestion=True)
        self.assertEqual(result["labels"]["Subject"], ["makeup", "skincare"])
        self.assertEqual(result["labels"]["Language"], [])
        self.assertEqual(
            result["evidence"]["Subject|skincare"][0]["excerpt"], "makeup and skincare"
        )
        value["evidence"]["topics"]["Beauty & personal care"] = ["invented"]
        with self.assertRaisesRegex(ValueError, "does not match"):
            check_payload("I discuss makeup and skincare", value, suggestion=True)

    def test_subject_suggestions_are_not_restrictions(self):
        self.assertIn("Sunscreen", SUBJECT_CATALOG["Beauty & personal care"])
        self.assertIn("Recipe", SUBJECT_CATALOG["Food & beverages"])
        self.assertEqual(
            add_subject("Sunscreen; custom subject", "sunscreen"), "Sunscreen; custom subject"
        )
        self.assertEqual(add_subject("Sunscreen", "modak"), "Sunscreen; modak")

    def test_two_selected_topics_create_two_subject_dropdowns(self):
        from .editor import App

        class Variable:
            def __init__(self, value=""):
                self.value = value

            def get(self):
                return self.value

        class Widget:
            def __init__(self, *args, **kwargs):
                self.arguments = kwargs

            def pack(self, *args, **kwargs):
                pass

            def winfo_children(self):
                return []

        app = App.__new__(App)
        app.picker_topics, app.picker_choices, app.subject_picker = None, {}, Widget()
        app.vars = {
            "Topic": {
                "Beauty & personal care": Variable(True),
                "Food & beverages": Variable(True),
                UNKNOWN: Variable(False),
            }
        }
        with (
            patch("tkinter.ttk.Label", Widget),
            patch("tkinter.ttk.Frame", Widget),
            patch("tkinter.ttk.Combobox", Widget),
            patch("tkinter.ttk.Button", Widget),
            patch("tkinter.StringVar", Variable),
        ):
            app.refresh_subject_pickers()
        self.assertEqual(set(app.picker_choices), {"Beauty & personal care", "Food & beverages"})

    def test_brand_disclosure_toggle_preserves_compatible_labels(self):
        from .editor import App

        class Variable:
            def __init__(self, value=False):
                self.value = value

            def get(self):
                return self.value

            def set(self, value):
                self.value = value

        from .labels import DISCLOSURES

        app = App.__new__(App)
        app.policy_v2 = True
        app.vars = {"Disclosure": {label: Variable() for label in DISCLOSURES + [UNKNOWN]}}
        app.vars["Disclosure"][BRAND_EVALUATIONS[0]].set(True)
        app.vars["Disclosure"][NO_COMMERCIAL].set(True)
        app.changed = lambda: None
        app.toggle("Disclosure", NO_COMMERCIAL)
        self.assertTrue(app.vars["Disclosure"]["Brand praised"].get())
        app.vars["Disclosure"]["Paid advertisement/partnership disclosed"].set(True)
        app.toggle("Disclosure", "Paid advertisement/partnership disclosed")
        self.assertFalse(app.vars["Disclosure"][NO_COMMERCIAL].get())
        self.assertTrue(app.vars["Disclosure"]["Brand praised"].get())

    def test_editor_brand_add_collect_and_load(self):
        from types import SimpleNamespace

        from .editor import App

        class Widget:
            def __init__(self, value=""):
                self.value = value

            def get(self, *args):
                return self.value

            def set(self, value):
                self.value = value

            def configure(self, **kwargs):
                pass

            def delete(self, *args):
                pass

            def insert(self, *args):
                pass

            def edit_modified(self, *args):
                pass

        value = self.payload()
        app = App.__new__(App)
        app.current = dict(caption=self.caption, post_id="synthetic")
        app.policy_v2, app.brand_mentions, app.evidence = True, [], {}
        app.brand_name, app.brand_eval = Widget("Moxie"), Widget("Brand praised")
        app.brand_list, app.notice, app.target = Widget(), Widget(), Widget()
        app.changed = lambda: None
        app.vars = {
            dimension: {label: Widget(True) for label in labels}
            for dimension, labels in value["labels"].items()
            if dimension != "Subject"
        }
        for label in BRAND_EVALUATIONS + [UNKNOWN, NO_BRAND_OR_DISCLOSURE]:
            app.vars["Disclosure"].setdefault(label, Widget(False))
        app.add_brand()
        self.assertEqual(app.brand_mentions, [dict(brand="Moxie", evaluation="Brand praised")])
        app.evidence[app.target.get()] = [self.entry("Love Moxie!")]
        app.evidence["Disclosure|Paid advertisement/partnership disclosed"] = [self.entry("#ad")]
        app.subjectunknown, app.subjects = Widget(True), Widget("")
        app.subjectentry, app.notes = Widget(), Widget("")
        app.assess, app.reviewer, app.reviewstatus = (
            Widget("Sufficient to label"),
            Widget("Alice"),
            Widget("Saved"),
        )
        app.store = SimpleNamespace(was_exposed=lambda pid: False, suggestion=lambda pid: None)
        app.editor_origin, app.editor_suggestion_id = "human independent", None
        collected = app.collect()
        checked = check_payload(self.caption, collected)
        app.update_targets = lambda: None
        app.apply_fields(checked)
        recollected = app.collect()
        self.assertEqual(recollected["brand_mentions"], checked["brand_mentions"])
        self.assertEqual(
            recollected["evidence"]["Disclosure|Brand praised"], [self.entry("Love Moxie!")]
        )
