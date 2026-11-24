"""F6 evaluation tooling on fixtures only (no model, no network): the --eval importer
(sample guideline → dev, evaluation-only brands, splits), the metrics, the grading pack and
the grading score script."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models.brand_profile import BrandProfile
from app.models.document import Document
from app.models.user import User
from scripts.eval_guidelines import metrics
from scripts.f6_grading_pack import GRADERS, assign_graders, build_workbook, grader_of
from scripts.import_guidelines import EVAL_MARKER, counts, eval_items, import_export
from scripts.score_grading import quadratic_kappa, read_grades, summarise
from tests.unit.test_knowledge_service import FakeEncoder, _aurum, db  # noqa: F401

AUTHORS = ["Harshit Gupta", "Mayank R", "Manjusha Deore", "Laxmi K"]


def _guideline(n: int, brand: str, *, sample: bool = False, questions: int = 3) -> dict:
    return {
        "id": f"g{n}", "author_name": "Sample" if sample else AUTHORS[n % len(AUTHORS)],
        "brand_name": brand, "title": f"Guideline {n}", "sample": sample,
        "text": f"# Guideline {n}\n\n## Disclosure\nUse #ad on every paid post {n}.\n\n"
                f"## Timing\nShow the pack in the first {n + 2} seconds.",
        "questions": [{"question": f"G{n} question {k}?", "answer": None if k == questions
                       else f"Answer {k}", "not_covered": k == questions}
                      for k in range(1, questions + 1)],
    }


def _export() -> dict:
    guidelines = [_guideline(1, "Aurum Foods"), _guideline(2, "  aurum foods "),
                  _guideline(3, "Brand Nobody Has"),
                  _guideline(9, "Kaarigar Home", sample=True, questions=2)]
    rag = [{"id": f"oos-{k}", "question_kind": "OUT_OF_SCOPE", "document_ref": None,
            "question": f"Off-topic {k}?", "expected_answer": None, "author_name": "Mohit"}
           for k in range(17)]
    rag += [{"id": "dev-a", "question_kind": "ANSWERABLE", "document_ref": "g9",
             "question": "Sample answerable?", "expected_answer": "Yes",
             "author_name": "Mayank R"},
            {"id": "dev-nc", "question_kind": "NOT_COVERED", "document_ref": "g9",
             "question": "Sample not covered?", "expected_answer": None,
             "author_name": "Mayank R"},
            {"id": "leak", "question_kind": "ANSWERABLE", "document_ref": "g1",
             "question": "Refers to a test guideline?", "expected_answer": "x"},
            {"id": "sample-q", "question_kind": "ANSWERABLE", "document_ref": "g9",
             "question": "Sample record", "expected_answer": "x", "sample": True}]
    return {"guidelines": guidelines, "rag_questions": rag}


# ---- importer --eval -----------------------------------------------------------------


def test_eval_import_creates_eval_brands_imports_the_sample_and_writes_splits(db, tmp_path):  # noqa: F811
    aurum = _aurum(db)
    out = tmp_path / "rag_eval" / "guideline_questions.json"
    report = import_export(db, _export(), uploads_dir=tmp_path / "uploads", out_path=out,
                           encoder=FakeEncoder(), evaluation=True)

    assert report.unmatched == [] and report.samples_skipped == 0
    created = {b["brand_name"]: b for b in report.eval_brands}
    assert set(created) == {"Brand Nobody Has", "Kaarigar Home"}
    for name in created:
        brand = db.execute(select(BrandProfile).where(BrandProfile.brand_name == name)
                           ).scalar_one()
        assert brand.description.startswith(EVAL_MARKER)
        user = db.get(User, brand.user_id)
        assert user.email.endswith("@eval.local") and user.is_active is False
    # Two guidelines of the same (existing) brand share it; nothing else is created.
    assert db.execute(select(BrandProfile)).scalars().all().__len__() == 3
    docs = db.execute(select(Document)).scalars().all()
    assert len(docs) == 4 and {d.document_type for d in docs} == {"GUIDELINE"}
    assert report.imported["g9"]["split"] == "dev"
    assert report.imported["g9"]["author"] == "sample"
    assert report.imported["g1"]["brand_profile_id"] == str(aurum.id)

    brands_file = json.loads((out.parent / "eval_brands.json").read_text(encoding="utf-8"))
    assert {b["brand_name"] for b in brands_file["brands"]} == set(created)
    rows = [json.loads(x) for x in (out.parent / "guideline_eval.jsonl").read_text(
        encoding="utf-8").splitlines()]
    assert rows == report.items
    c = counts(rows)["split/kind"]
    # test: 3 guidelines x 3 questions (1 NOT_COVERED each) + 9 of 17 OUT_OF_SCOPE
    assert c == {"test/ANSWERED": 6, "test/NOT_COVERED": 3, "test/OUT_OF_SCOPE": 9,
                 "dev/ANSWERED": 2, "dev/NOT_COVERED": 2, "dev/OUT_OF_SCOPE": 8}
    assert report.unassigned == ["leak"]  # never added to the frozen test set
    assert all(r["guideline_author"] == "sample" for r in rows if r["guideline_id"] == "g9")
    assert {r["question_author"] for r in rows if r["id"].startswith("dev-")} == {"Mayank R"}

    again = import_export(db, _export(), uploads_dir=tmp_path / "uploads", out_path=out,
                          encoder=FakeEncoder(), evaluation=True)
    assert again.created == 0 and again.reused == 4
    assert {b["created"] for b in again.eval_brands} == {False}  # found by name + marker
    assert again.items == report.items  # same ids, splits and OUT_OF_SCOPE brands


def test_default_import_still_skips_samples_and_never_creates_brands(db, tmp_path):  # noqa: F811
    _aurum(db)
    report = import_export(db, _export(), uploads_dir=tmp_path / "u",
                           out_path=tmp_path / "q.json", encoder=FakeEncoder())
    assert report.samples_skipped == 1
    assert report.unmatched == ["g3: Brand Nobody Has"]
    assert report.eval_brands == [] and report.items == []
    assert not (tmp_path / "guideline_eval.jsonl").exists()


def test_out_of_scope_split_is_sha_ordered_every_other_one_with_seeded_brands():
    imported = {"g1": {"split": "test", "document_id": "d1", "brand_profile_id": "b1",
                       "title": "t", "author": "A"},
                "g2": {"split": "test", "document_id": "d2", "brand_profile_id": "b2",
                       "title": "t", "author": "B"}}
    rag = [{"id": f"oos-{k}", "question_kind": "OUT_OF_SCOPE", "question": "q"}
           for k in range(17)]
    items, _ = eval_items([], rag, imported)
    test = [i for i in items if i["split"] == "test"]
    assert len(test) == 9 and len(items) == 17
    shuffled, _ = eval_items([], list(reversed(rag)), imported)
    assert [(i["id"], i["split"], i["brand_profile_id"]) for i in shuffled] == \
        [(i["id"], i["split"], i["brand_profile_id"]) for i in items]  # input order irrelevant
    assert {i["brand_profile_id"] for i in items} <= {"b1", "b2"}


# ---- metrics --------------------------------------------------------------------------


def _row(id_, kind, status, *, invented=(), valid=True, gold=None, fallback="none",
         category=None, retrieve=100.0, llm=1000.0, gid="g1"):
    return {"id": id_, "kind": kind, "status": status, "status_ok": kind == status,
            "invented_numbers": list(invented), "citations_valid": valid, "gold_cited": gold,
            "fallback": fallback, "error_category": category, "llm_calls": 1,
            "expected_numbers_in_answer": None, "language_ok": None,
            "latency_ms": {"retrieve": retrieve, "llm": llm, "total": retrieve + llm + 5},
            "guideline_id": gid, "guideline_title": "G", "guideline_author": "A"}


def test_metrics_follow_the_frozen_definitions():
    rows = [_row("a1", "ANSWERED", "ANSWERED", gold=True, retrieve=5000),  # first: excluded
            _row("a2", "ANSWERED", "NOT_COVERED", gold=False),
            _row("a3", "ANSWERED", "ANSWERED", gold=True, invented=["12"]),
            _row("n1", "NOT_COVERED", "NOT_COVERED"),
            _row("n2", "NOT_COVERED", "ANSWERED", valid=False, fallback="extractive",
                 category="timeout"),
            _row("o1", "OUT_OF_SCOPE", "OUT_OF_SCOPE", gid=None, llm=0),
            _row("o2", "OUT_OF_SCOPE", "NOT_COVERED", gid=None, llm=0)]
    m = metrics(rows, llm_calls=4)
    assert m["out_of_scope_recall"] == {"ok": 1, "n": 2, "rate": 0.5}
    assert m["not_covered_precision"] == {"ok": 1, "n": 3, "rate": 0.333}
    assert m["not_covered_recall"] == {"ok": 1, "n": 2, "rate": 0.5}
    assert m["hallucinated_numbers"] == 1 and m["hallucinated_number_items"] == ["a3"]
    assert m["citation_validity"] == {"ok": 6, "n": 7, "rate": 0.857}
    assert m["gold_document_cited"] == {"ok": 2, "n": 3, "rate": 0.667}
    assert m["fallback_rate_by_reason"] == {"timeout": {"n": 1, "rate": 0.143}}
    assert m["e2e_ms_p95"] < 5000  # the first (cold) item is excluded
    assert m["llm_calls"] == 4
    assert m["per_guideline"]["g1"]["items"] == 5


# ---- grading pack and score ------------------------------------------------------------


def _items(n: int) -> list[dict]:
    return [{"id": f"g{k % 4}#q{k}", "question": f"Q{k}?", "expected_answer": f"E{k}",
             "guideline_id": f"g{k % 4}", "guideline_author": AUTHORS[k % 4], "kind": "ANSWERED"}
            for k in range(n)]


def test_grader_aliases():
    assert grader_of("Harshit Gupta") == "Harsh" and grader_of("harsh") == "Harsh"
    assert grader_of("Manjusha Deore") == "Manjusha" and grader_of("sample") is None


def test_every_item_gets_two_graders_never_its_author_load_balanced():
    items = _items(57)
    assignments = assign_graders(items)
    assert set(assignments) == {i["id"] for i in items}
    load = dict.fromkeys(GRADERS, 0)
    for item in items:
        chosen = assignments[item["id"]]
        assert len(chosen) == 2 and len(set(chosen)) == 2
        assert grader_of(item["guideline_author"]) not in chosen
        for g in chosen:
            load[g] += 1
    assert sum(load.values()) == 114 and max(load.values()) - min(load.values()) <= 1


def _results(items):
    return {i["id"]: {"answer": f"System says {i['id']}", "status": "ANSWERED",
                      "fallback": "extractive", "citations": [
                          {"section_title": "Disclosure", "text": "Use #ad " * 80}]}
            for i in items}


def test_grading_pack_is_blind_with_dropdowns(tmp_path):
    from openpyxl import load_workbook

    items = _items(12)
    path = tmp_path / "grading" / "f6_grading.xlsx"
    per_grader = build_workbook(items, _results(items), assign_graders(items), path)
    assert sum(per_grader.values()) == 24
    wb = load_workbook(path)
    assert wb.sheetnames == ["Instructions", *GRADERS]
    assert "fully correct" in " ".join(str(c.value) for c in wb["Instructions"]["B"])
    for grader in GRADERS:
        ws = wb[grader]
        header = [c.value for c in ws[1]]
        assert header == ["item_id", "question", "expected_answer", "system_answer",
                          "cited_text", "correct", "grounded", "comment"]
        flat = " ".join(str(c.value) for row in ws.iter_rows() for c in row).lower()
        assert "extractive" not in flat and "fallback" not in flat and "gemini" not in flat
        assert ws.max_row - 1 == per_grader[grader]
        formulas = {dv.formula1 for dv in ws.data_validations.dataValidation}
        assert formulas == {'"2,1,0"', '"yes,no"'}
        if ws.max_row > 1:
            assert len(ws.cell(2, 5).value) < 400  # cited text is shortened


def test_score_grading_reads_returned_sheets(tmp_path):
    from openpyxl import load_workbook

    items = _items(10)
    path = tmp_path / "f6_grading.xlsx"
    assignments = assign_graders(items)
    build_workbook(items, _results(items), assignments, path)
    wb = load_workbook(path)
    first_item = sorted(assignments)[0]
    for grader in GRADERS:
        ws = wb[grader]
        for row in range(2, ws.max_row + 1):
            item_id = ws.cell(row, 1).value
            disagree = item_id == first_item and grader == assignments[first_item][1]
            ws.cell(row, 6).value = 1 if disagree else 2
            ws.cell(row, 7).value = "yes"
            ws.cell(row, 8).value = "missed the hashtag" if disagree else None
    wb.save(path)

    grades = read_grades([path])
    summary = summarise(grades, {i["id"]: i for i in items})
    assert summary["items_with_two_grades"] == 10
    assert summary["overall"]["fully_correct_n"] == 9
    assert summary["overall"]["fully_correct_both_2"] == 0.9
    assert summary["overall"]["mean_score_rate"] == pytest.approx(0.975)
    assert [d["item_id"] for d in summary["disagreements"]] == [first_item]
    assert "missed the hashtag" in json.dumps(summary["disagreements"])
    assert set(summary["per_guideline"]) == {"g0", "g1", "g2", "g3"}


def test_quadratic_kappa():
    assert quadratic_kappa([0, 1, 2, 2], [0, 1, 2, 2]) == 1.0
    assert quadratic_kappa([2, 2], [2, 2]) is None  # no expected disagreement
    assert quadratic_kappa([2], [1]) is None
    # Known value: a 0/2 swap is penalised more than a 1-step difference.
    near = quadratic_kappa([0, 1, 2, 2, 1], [0, 2, 2, 1, 1])
    far = quadratic_kappa([0, 1, 2, 2, 1], [2, 1, 0, 2, 1])
    assert near is not None and far is not None and near > far
    assert quadratic_kappa([0, 0, 2, 2], [2, 2, 0, 0]) == -1.0


def test_grading_rows_from_other_files_are_merged(tmp_path):
    from openpyxl import Workbook

    path = tmp_path / "mayank.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Mayank"
    ws.append(["item_id", "question", "expected_answer", "system_answer", "cited_text",
               "correct", "grounded", "comment"])
    ws.append(["x#q1", "q", "e", "s", "c", "2", "Yes", None])
    ws.append(["x#q2", "q", "e", "s", "c", None, None, None])  # not graded yet
    wb.save(path)
    grades = read_grades([Path(path)])
    assert grades == {"Mayank": {"x#q1": {"correct": 2, "grounded": True, "comment": ""}}}


def test_score_item_checks_scope_numbers_and_gold_document():
    from types import SimpleNamespace

    from scripts.eval_guidelines import score_item

    item = {"id": "g1#q1", "split": "test", "kind": "ANSWERED", "question": "How long?",
            "expected_answer": "Show it for 3 seconds.", "document_id": "d1",
            "brand_profile_id": "b1", "guideline_id": "g1", "guideline_title": "G",
            "guideline_author": "A"}
    result = SimpleNamespace(
        status="ANSWERED", answer="Show the pack for 3 seconds, then 15 more [c1].",
        route=None, fallback="none", error_category=None, violations=[], language="en",
        cache_hit=False, llm_attempts=1, latency_ms={"retrieve": 90, "llm": 900},
        citations=[{"chunk_id": "k1", "document_id": "d1"},
                   {"chunk_id": "k2", "document_id": "d9"}])
    cited = {"k1": ("b1", "Show the pack in the first 3 seconds."),
             "k2": ("b2", "Another brand's text.")}
    row = score_item(item, result, cited, 1000.0)
    assert row["status_ok"] and row["gold_cited"]
    assert row["citations_valid"] is False  # k2 belongs to another brand
    assert row["invented_numbers"] == ["15"]
    assert row["expected_numbers_in_answer"] is True and row["language_ok"] is True
    assert row["citations"][0]["text"].startswith("Show the pack")


def test_source_listing_lines_are_left_out_of_the_judged_count():
    from types import SimpleNamespace

    from scripts.eval_guidelines import metrics, score_item

    item = {"id": "g1#q2", "split": "test", "kind": "ANSWERED", "question": "What to show?",
            "expected_answer": "The pack", "document_id": "d1", "brand_profile_id": "b1",
            "guideline_id": "g1", "guideline_title": "G", "guideline_author": "A"}
    citations = [{"chunk_id": "k1", "document_id": "d1", "title": "Guideline",
                  "section_title": "Step 2 timing", "page_from": 1},
                 {"chunk_id": "k2", "document_id": "d1", "title": "Guideline",
                  "section_title": None, "page_from": 3}]
    cited = {"k1": ("b1", "Show the pack early."), "k2": ("b1", "Use #ad.")}

    def answer(text, fallback="search_only"):
        return SimpleNamespace(
            status="ANSWERED", answer=text, route=None, fallback=fallback,
            error_category=None, violations=[], language="en", cache_hit=False,
            llm_attempts=0, latency_ms={"retrieve": 50}, citations=citations)

    listing = "• Guideline — Step 2 timing p1\n• Guideline — excerpt p3"
    row = score_item(item, answer(listing), cited, 60.0)
    assert row["invented_numbers_as_written"] == ["1", "2", "3"]  # rule 4 as written
    assert row["invented_numbers"] == []  # judged (clarification of 23 Nov 2026)
    m = metrics([row, row])
    assert (m["hallucinated_numbers"], m["hallucinated_numbers_as_written"]) == (0, 6)

    # A claim is still counted, even in a bullet with a dash.
    claim = score_item(item, answer("• Guideline — show it for 5 seconds", "none"), cited, 60.0)
    assert claim["invented_numbers"] == ["5"]


def test_document_ref_may_be_the_brand_and_title_label():
    guidelines = [{"id": "s1", "brand_name": "Kaarigar Home", "title": "Guidelines v3",
                   "sample": True, "questions": []},
                  {"id": "t1", "brand_name": "Aurum", "title": "Rules", "questions": []}]
    imported = {"s1": {"split": "dev", "document_id": "d1", "brand_profile_id": "b1",
                       "title": "Guidelines v3", "author": "sample"},
                "t1": {"split": "test", "document_id": "d2", "brand_profile_id": "b2",
                       "title": "Rules", "author": "A"}}
    rag = [{"id": "a", "question_kind": "ANSWERABLE", "question": "q", "expected_answer": "x",
            "document_ref": "Kaarigar Home · Guidelines v3 (sample)"},
           {"id": "b", "question_kind": "NOT_COVERED", "question": "q",
            "document_ref": "kaarigar home ·  guidelines v3"},
           {"id": "c", "question_kind": "ANSWERABLE", "question": "q",
            "document_ref": "Aurum · Rules"},
           {"id": "d", "question_kind": "ANSWERABLE", "question": "q", "document_ref": "s1"}]
    items, unassigned = eval_items(guidelines, rag, imported)
    assert [(i["id"], i["split"], i["guideline_id"]) for i in items] == [
        ("a", "dev", "s1"), ("b", "dev", "s1"), ("d", "dev", "s1")]
    assert unassigned == ["c"]  # refers to a test guideline: never added


def test_model_answered_metrics_leave_out_fallbacks_and_router_answers():
    rows = [_row("a1", "ANSWERED", "ANSWERED", gold=True),
            _row("a2", "ANSWERED", "ANSWERED", gold=True, llm=900),
            _row("n1", "NOT_COVERED", "ANSWERED", fallback="extractive", category="timeout"),
            _row("n2", "NOT_COVERED", "NOT_COVERED"),
            _row("o1", "OUT_OF_SCOPE", "OUT_OF_SCOPE", gid=None, llm=0)]
    rows[4]["llm_calls"] = 0  # answered by the router, not the model
    m = metrics(rows)["model_answered"]
    assert m["items"] == 3
    assert m["status_accuracy"] == {"ok": 3, "n": 3, "rate": 1.0}
    assert m["not_covered_recall"] == {"ok": 1, "n": 1, "rate": 1.0}
    assert m["e2e_ms_p95"] is not None


def test_health_probe_verdict():
    from scripts.f6_health_probe import verdict

    ok = {"fallback": "none", "error_category": None, "llm_calls": 1, "llm_ms": 1800.0}
    assert verdict([ok] * 6, calls=6)[0] is True
    assert verdict([ok] * 5, calls=6)[0] is False  # all six must be asked
    slow = {**ok, "llm_ms": 3000.0}
    assert verdict([ok] * 5 + [slow], calls=6) == (
        False, "slowest model call 3000 ms (limit 3000 ms)")
    fell = {**ok, "fallback": "extractive", "error_category": "timeout"}
    healthy, reason = verdict([ok] * 5 + [fell], calls=6)
    assert not healthy and "timeout" in reason


def test_full_cited_text_pack_and_one_file_per_grader(tmp_path):
    from openpyxl import load_workbook

    from scripts.f6_grading_pack import split_per_grader

    items = _items(10)
    results = _results(items)
    long_text = "Disclosure: " + " ".join(f"word{k}" for k in range(400))  # > 2,000 chars
    for r in results.values():
        r["citations"][0]["text"] = long_text
    path = tmp_path / "f6_grading.xlsx"
    per_grader = build_workbook(items, results, assign_graders(items), path,
                                full_cited_text=True)
    wb = load_workbook(path)
    for grader in GRADERS:
        ws = wb[grader]
        if ws.max_row < 2:
            continue
        assert long_text in ws.cell(2, 5).value  # not truncated
        assert ws.cell(2, 5).alignment.wrap_text
        assert ws.row_dimensions[2].height > 100 and ws.column_dimensions["E"].width == 100
    sent = split_per_grader(path, tmp_path / "to_send")
    for grader, file in sent.items():
        one = load_workbook(file)
        assert one.sheetnames == ["Instructions", grader]
        assert one[grader].max_row - 1 == per_grader[grader]
        formulas = {dv.formula1 for dv in one[grader].data_validations.dataValidation}
        assert formulas == {'"2,1,0"', '"yes,no"'}


def test_ai_reviewed_mode_takes_the_lower_grade_and_counts_changes(tmp_path):
    from openpyxl import Workbook

    from scripts.score_grading import read_reviewed, summarise_reviewed

    header = ["item_id", "question", "expected_answer", "system_answer", "cited_text",
              "correct", "grounded", "comment", "AI correct (Claude) — change if you disagree",
              "AI grounded (Claude) — change if you disagree", "AI comment (Claude)",
              "AI original (do not edit)", "changed?", "your reason if you changed it"]

    def sheet(name, rows):
        wb = Workbook()
        wb.active.title = "Instructions"
        ws = wb.create_sheet(name)
        ws.append(header)
        for item_id, final, original, reason in rows:
            c, g = final
            ws.append([item_id, f"Q {item_id}", "E", f"A {item_id}", "C", None, None, None,
                       str(c), g, None, original, "yes" if reason else "no", reason])
        path = tmp_path / f"f6_grading_{name}.xlsx"
        wb.save(path)
        return path

    files = [sheet("Harsh", [("a", (2, "yes"), "2 / yes", None),
                             ("b", (1, "yes"), "2 / yes", "misses the 3-day limit")]),
             sheet("Laxmi", [("a", (2, "yes"), "2 / yes", None),
                             ("b", (2, "yes"), "2 / yes", None)])]
    grades = read_reviewed(files)
    sent = {"Harsh": {"a": ("Q a", "A a"), "b": ("Q b", "A b")},
            "Laxmi": {"a": ("Q a", "A a"), "b": ("Q b", "A b")}}
    s = summarise_reviewed(grades, sent=sent)
    assert (s["items"], s["reviews"], s["reviewers_per_item"]) == (2, 4, [2])
    assert [c["item_id"] for c in s["changes"]] == ["b"] and s["reviewers_differ"] == ["b"]
    assert s["overall"]["fully_correct_n"] == 1  # "b" takes the lower grade (1)
    assert s["overall"]["mean_score_rate"] == 0.75 and s["edited_or_missing_rows"] == []
    sent["Laxmi"]["b"] = ("Q b", "a different answer")
    assert summarise_reviewed(grades, sent=sent)["edited_or_missing_rows"] == ["Laxmi:b"]
