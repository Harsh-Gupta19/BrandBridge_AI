"""Build the F6 human grading pack (docs/rag/README.md §17).

    python -m scripts.f6_grading_pack

Reads <BB_DATA>/rag_eval/guideline_eval.jsonl and results/f6_test_full.jsonl and writes
<BB_DATA>/rag_eval/grading/f6_grading.xlsx: an Instructions sheet and one sheet per grader.
Every test item expected ANSWERED gets exactly two graders, never the guideline's author,
with the load balanced (``assign_graders``). Blind: no run, model, fallback or status
columns. Scored with ``python -m scripts.score_grading``.
"""

from __future__ import annotations

import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

GRADERS = ("Harsh", "Mayank", "Manjusha", "Laxmi", "Mohit")
ALIASES = {"harshit": "Harsh"}
COLUMNS = ("item_id", "question", "expected_answer", "system_answer", "cited_text",
           "correct", "grounded", "comment")
CITED_CHARS = 300
SEED = 20261123

INSTRUCTIONS = [
    ("F6 grading: ask-your-documents answers", ""),
    ("", ""),
    ("What you grade", "Each row is a question about a brand guideline, the answer the team "
     "expected, the system's answer and the text of the passages it cited. You never grade "
     "a question about a guideline you wrote."),
    ("correct", "2 = fully correct: says what the expected answer says (other wording is "
     "fine), nothing important missing, nothing wrong added. 1 = partly correct: right but "
     "incomplete, or right with a minor wrong detail. 0 = wrong: wrong, missing the point, "
     "or says the documents don't cover it when they do."),
    ("grounded", "yes = everything the answer states is supported by the cited text shown "
     "in the row. no = the answer states something the cited text does not say (a number, a "
     "rule, a product detail), or it cites nothing."),
    ("Numbers (eval_rules.md rule 4)", "Numbers are compared by value: ₹ / Rs / INR, 1,299 "
     "and 1,29,900, 499.00 = 499, %, both ends of a range, lakh / crore / k, Devanagari "
     "digits; units are ignored. A number in the answer that no cited text contains is a "
     "hallucinated number: grounded = no."),
    ("Citations (rule 3)", "An answer may cite another passage of the same brand with the "
     "same text; that is still correct. Judge correctness against the expected answer and "
     "groundedness against the cited text only."),
    ("Quoted answers", "Some answers quote the document directly instead of rephrasing it. "
     "Grade them like any other answer."),
    ("comment", "Optional. Say why when you give 0 or 1, or grounded = no."),
    ("Do not", "Do not change item_id, question, expected_answer, system_answer or "
     "cited_text, add rows, or discuss items with the other grader before both are done."),
]


def grader_of(author: str | None) -> str | None:
    """The grader name for a guideline author ("Harshit Gupta" → "Harsh"), or None."""
    if not author:
        return None
    first = author.strip().split()[0].casefold() if author.strip() else ""
    if first in ALIASES:
        return ALIASES[first]
    return next((g for g in GRADERS if g.casefold() == first), None)


def assign_graders(items: list[dict[str, Any]], graders: tuple[str, ...] = GRADERS,
                   *, per_item: int = 2) -> dict[str, list[str]]:
    """item id → ``per_item`` graders, never the item's guideline author, load balanced
    (fewest items first; ties go to the pair seen least together, then a fixed order)."""
    load: Counter[str] = Counter({g: 0 for g in graders})
    pairs: Counter[frozenset[str]] = Counter()
    out: dict[str, list[str]] = {}
    for item in sorted(items, key=lambda i: i["id"]):
        author = grader_of(item.get("guideline_author"))
        eligible = [g for g in graders if g != author]
        if len(eligible) < per_item:
            raise ValueError(f"not enough graders for {item['id']}")
        chosen: list[str] = []
        for _ in range(per_item):
            chosen.append(min(
                (g for g in eligible if g not in chosen),
                key=lambda g: (load[g], sum(pairs[frozenset((g, c))] for c in chosen),
                               graders.index(g))))
        for g in chosen:
            load[g] += 1
        if per_item == 2:
            pairs[frozenset(chosen)] += 1
        out[item["id"]] = chosen
    # Repair: items of one author come together, so the greedy pass can leave that author
    # short. Move items from the busiest grader to the least busy one who may take them.
    authors = {i["id"]: grader_of(i.get("guideline_author")) for i in items}
    for _ in range(len(items) * per_item):
        busiest = max(graders, key=lambda g: (load[g], -graders.index(g)))
        idlest = min(graders, key=lambda g: (load[g], graders.index(g)))
        if load[busiest] - load[idlest] <= 1:
            break
        movable = next((i for i in sorted(out) if busiest in out[i] and idlest not in out[i]
                        and authors[i] != idlest), None)
        if movable is None:
            break
        out[movable] = [idlest if g == busiest else g for g in out[movable]]
        load[busiest] -= 1
        load[idlest] += 1
    return out


def cited_text(citations: list[dict[str, Any]]) -> str:
    parts = []
    for n, c in enumerate(citations, start=1):
        body = " ".join((c.get("text") or "").split())
        if len(body) > CITED_CHARS:
            body = body[: CITED_CHARS - 1].rsplit(" ", 1)[0] + "…"
        parts.append(f"[{n}] {c.get('section_title') or c.get('title') or ''}: {body}")
    return "\n".join(parts) if parts else "(no citations)"


def build_workbook(items: list[dict[str, Any]], results: dict[str, dict[str, Any]],
                   assignments: dict[str, list[str]], path: Path) -> dict[str, int]:
    """Write the pack; returns items per grader."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    info = wb.active
    info.title = "Instructions"
    for row in INSTRUCTIONS:
        info.append(list(row))
    info["A1"].font = Font(bold=True, size=13)
    info.column_dimensions["A"].width = 30
    info.column_dimensions["B"].width = 110
    for row in info.iter_rows(min_row=3):
        row[0].font = Font(bold=True)
        row[1].alignment = Alignment(wrap_text=True, vertical="top")

    by_grader: dict[str, list[dict[str, Any]]] = {g: [] for g in GRADERS}
    for item in items:
        for g in assignments[item["id"]]:
            by_grader[g].append(item)
    widths = {"A": 22, "B": 45, "C": 45, "D": 55, "E": 70, "F": 10, "G": 10, "H": 40}
    for grader in GRADERS:
        ws = wb.create_sheet(grader)
        ws.append(list(COLUMNS))
        for cell in ws[1]:
            cell.font = Font(bold=True)
        rows = sorted(by_grader[grader], key=lambda i: i["id"])
        random.Random(f"{SEED}-{grader}").shuffle(rows)  # not grouped by guideline
        for item in rows:
            r = results.get(item["id"], {})
            ws.append([item["id"], item["question"], item["expected_answer"],
                       r.get("answer", "(no answer)"), cited_text(r.get("citations") or []),
                       None, None, None])
        last = max(ws.max_row, 2)
        correct = DataValidation(type="list", formula1='"2,1,0"', allow_blank=True)
        grounded = DataValidation(type="list", formula1='"yes,no"', allow_blank=True)
        ws.add_data_validation(correct)
        ws.add_data_validation(grounded)
        correct.add(f"F2:F{last}")
        grounded.add(f"G2:G{last}")
        for col, width in widths.items():
            ws.column_dimensions[col].width = width
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "B2"
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return {g: len(v) for g, v in by_grader.items()}


def main() -> int:
    import argparse

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Build the F6 grading pack.")
    parser.add_argument("--results", default="f6_test_full.jsonl",
                        help="full-run results file in BB_DATA/rag_eval/results")
    args = parser.parse_args()
    from app.core.config import settings

    base = Path(settings.bb_data) / "rag_eval"
    items = [json.loads(x) for x in (base / "guideline_eval.jsonl").read_text(
        encoding="utf-8").splitlines() if x.strip()]
    items = [i for i in items if i["split"] == "test" and i["kind"] == "ANSWERED"]
    results = {r["id"]: r for r in (json.loads(x) for x in (
        base / "results" / args.results).read_text(encoding="utf-8").splitlines()
        if x.strip())}
    missing = [i["id"] for i in items if i["id"] not in results]
    if missing:
        print(f"no full-run result for {len(missing)} items: {missing[:5]}…")
        return 1
    assignments = assign_graders(items)
    path = base / "grading" / "f6_grading.xlsx"
    per_grader = build_workbook(items, results, assignments, path)
    print(f"items={len(items)} graders per item=2 results={args.results} path={path}")
    for grader, n in per_grader.items():
        print(f"  {grader:<10} {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
