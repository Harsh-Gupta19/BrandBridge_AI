"""Score the returned F6 grading sheets (docs/rag/README.md §17).

    python -m scripts.score_grading <f6_grading.xlsx> [<more.xlsx> ...] [--items <jsonl>]

Graders may return the whole workbook or a copy with only their own sheet filled; every
grader sheet (Harsh, Mayank, Manjusha, Laxmi, Mohit) found in the files is read, the last
file winning for a grader that appears twice. Reports:
- fully-correct rate over items with two grades: both graders gave 2 (strict), and the
  mean-score version (mean of the per-item mean score, divided by 2);
- grounded rate (both graders "yes");
- per guideline (needs ``--items``, default <BB_DATA>/rag_eval/guideline_eval.jsonl);
- Cohen's kappa with quadratic weights for each grader pair that shares items;
- disagreements (scores differ, or grounded differs), with comments.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from typing import Any

from scripts.f6_grading_pack import GRADERS

CATEGORIES = (0, 1, 2)


def _score(value: Any) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        score = int(float(str(value).strip()))
    except ValueError:
        return None
    return score if score in CATEGORIES else None


def _grounded(value: Any) -> bool | None:
    text = str(value or "").strip().casefold()
    return {"yes": True, "y": True, "no": False, "n": False}.get(text)


def read_grades(paths: list[Path]) -> dict[str, dict[str, dict[str, Any]]]:
    """grader → item id → {correct, grounded, comment}; blank rows are skipped."""
    from openpyxl import load_workbook

    grades: dict[str, dict[str, dict[str, Any]]] = {}
    for path in paths:
        wb = load_workbook(path, read_only=True, data_only=True)
        for grader in GRADERS:
            if grader not in wb.sheetnames:
                continue
            rows = wb[grader].iter_rows(values_only=True)
            header = [str(h or "").strip() for h in next(rows, [])]
            col = {name: header.index(name) for name in header if name}
            sheet: dict[str, dict[str, Any]] = {}
            for row in rows:
                item_id = row[col["item_id"]] if row else None
                correct = _score(row[col["correct"]])
                if not item_id or correct is None:
                    continue
                sheet[str(item_id)] = {"correct": correct,
                                       "grounded": _grounded(row[col["grounded"]]),
                                       "comment": row[col["comment"]] or ""}
            if sheet or grader not in grades:
                grades[grader] = sheet
        wb.close()
    return grades


def quadratic_kappa(a: list[int], b: list[int], categories: tuple[int, ...] = CATEGORIES
                    ) -> float | None:
    """Cohen's kappa with quadratic weights; None when undefined (fewer than 2 items, or
    no expected disagreement, e.g. both graders always gave the same single score)."""
    if len(a) != len(b) or len(a) < 2:
        return None
    k = len(categories)
    index = {c: i for i, c in enumerate(categories)}
    observed = [[0.0] * k for _ in range(k)]
    for x, y in zip(a, b, strict=True):
        observed[index[x]][index[y]] += 1
    n = len(a)
    rows = [sum(r) for r in observed]
    cols = [sum(observed[i][j] for i in range(k)) for j in range(k)]
    num = den = 0.0
    for i in range(k):
        for j in range(k):
            w = (i - j) ** 2 / (k - 1) ** 2
            num += w * observed[i][j]
            den += w * rows[i] * cols[j] / n
    return None if den == 0 else round(1 - num / den, 3)


def summarise(grades: dict[str, dict[str, dict[str, Any]]],
              items: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    per_item: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for grader, sheet in grades.items():
        for item_id, grade in sheet.items():
            per_item[item_id].append((grader, grade))
    complete = {i: g for i, g in per_item.items() if len(g) >= 2}

    def rates(ids: list[str]) -> dict[str, Any]:
        n = len(ids)
        strict = sum(all(g["correct"] == 2 for _, g in complete[i]) for i in ids)
        mean = (sum(sum(g["correct"] for _, g in complete[i]) / len(complete[i]) for i in ids)
                / (2 * n)) if n else None
        grounded = sum(all(g["grounded"] is True for _, g in complete[i]) for i in ids)
        return {"items": n, "fully_correct_both_2": round(strict / n, 3) if n else None,
                "fully_correct_n": strict, "mean_score_rate": round(mean, 3) if n else None,
                "grounded_both_yes": round(grounded / n, 3) if n else None}

    summary: dict[str, Any] = {
        "graded_items": len(per_item), "items_with_two_grades": len(complete),
        "items_missing_a_grade": sorted(i for i, g in per_item.items() if len(g) < 2),
        "overall": rates(sorted(complete)),
    }
    if items:
        by_guideline: dict[str, list[str]] = defaultdict(list)
        for item_id in complete:
            gid = (items.get(item_id) or {}).get("guideline_id") or "?"
            by_guideline[gid].append(item_id)
        summary["per_guideline"] = {gid: rates(sorted(ids))
                                    for gid, ids in sorted(by_guideline.items())}

    kappas = {}
    for g1, g2 in combinations(sorted(grades), 2):
        shared = sorted(set(grades[g1]) & set(grades[g2]))
        if shared:
            kappas[f"{g1}-{g2}"] = {
                "items": len(shared),
                "kappa_quadratic": quadratic_kappa([grades[g1][i]["correct"] for i in shared],
                                                   [grades[g2][i]["correct"] for i in shared])}
    summary["kappa"] = kappas
    summary["disagreements"] = [
        {"item_id": i, "grades": {g: {"correct": x["correct"], "grounded": x["grounded"],
                                      "comment": x["comment"]} for g, x in gs}}
        for i, gs in sorted(complete.items())
        if len({x["correct"] for _, x in gs}) > 1 or len({x["grounded"] for _, x in gs}) > 1]
    return summary


# ---- "AI pre-graded (Claude), human-reviewed" sheets ---------------------------------
# Columns: AI correct / AI grounded (pre-filled; the reviewer changes them if they
# disagree), AI original ("2 / yes", not to be edited), changed?, the reviewer's reason.


def _column(header: list[str], prefix: str) -> int:
    for i, name in enumerate(header):
        if name.casefold().startswith(prefix.casefold()):
            return i
    raise ValueError(f"no column starting with {prefix!r}")


def read_reviewed(paths: list[Path]) -> dict[str, dict[str, dict[str, Any]]]:
    """reviewer → item id → {correct, grounded (final, columns I / J), original_correct,
    original_grounded (the AI original), changed, reason, question, system_answer}."""
    from openpyxl import load_workbook

    out: dict[str, dict[str, dict[str, Any]]] = {}
    for path in paths:
        wb = load_workbook(path, read_only=True, data_only=True)
        for grader in GRADERS:
            if grader not in wb.sheetnames:
                continue
            rows = wb[grader].iter_rows(values_only=True)
            header = [str(h or "").strip() for h in next(rows, [])]
            col = {"item_id": header.index("item_id"),
                   "question": header.index("question"),
                   "system_answer": header.index("system_answer"),
                   "correct": _column(header, "AI correct"),
                   "grounded": _column(header, "AI grounded"),
                   "original": _column(header, "AI original"),
                   "reason": _column(header, "your reason")}
            sheet = {}
            for row in rows:
                if not row or not row[col["item_id"]]:
                    continue
                original = str(row[col["original"]] or "")
                o_correct, _, o_grounded = original.partition("/")
                grade = {"correct": _score(row[col["correct"]]),
                         "grounded": _grounded(row[col["grounded"]]),
                         "original_correct": _score(o_correct),
                         "original_grounded": _grounded(o_grounded),
                         "reason": row[col["reason"]] or "",
                         "question": row[col["question"]],
                         "system_answer": row[col["system_answer"]]}
                grade["changed"] = (grade["correct"], grade["grounded"]) != (
                    grade["original_correct"], grade["original_grounded"])
                sheet[str(row[col["item_id"]])] = grade
            out[grader] = sheet
        wb.close()
    return out


def summarise_reviewed(grades: dict[str, dict[str, dict[str, Any]]],
                       items: dict[str, dict[str, Any]] | None = None,
                       sent: dict[str, dict[str, tuple[Any, Any]]] | None = None
                       ) -> dict[str, Any]:
    """Final grade per item = the LOWER of its reviewers' grades (grounded only when every
    reviewer says yes). ``sent``: grader → item → (question, system_answer) as sent, to
    check nothing was edited."""
    per_item: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for grader, sheet in grades.items():
        for item_id, grade in sheet.items():
            per_item[item_id].append((grader, grade))
    blanks = sorted(i for i, gs in per_item.items()
                    if any(g["correct"] is None or g["grounded"] is None for _, g in gs))
    final = {}
    for item_id, gs in per_item.items():
        scores = [g["correct"] for _, g in gs if g["correct"] is not None]
        grounded = [g["grounded"] for _, g in gs if g["grounded"] is not None]
        final[item_id] = {"correct": min(scores) if scores else None,
                          "grounded": all(grounded) if grounded else None,
                          "reviewers": [r for r, _ in gs]}
    graded = {i: f for i, f in final.items() if f["correct"] is not None}
    n = len(graded)

    def rates(ids: list[str]) -> dict[str, Any]:
        m = len(ids)
        full = sum(graded[i]["correct"] == 2 for i in ids)
        return {"items": m, "fully_correct_n": full,
                "fully_correct": round(full / m, 3) if m else None,
                "mean_score_rate": round(sum(graded[i]["correct"] for i in ids) / (2 * m), 3)
                if m else None,
                "grounded_n": sum(graded[i]["grounded"] is True for i in ids),
                "score_counts": {s: sum(graded[i]["correct"] == s for i in ids)
                                 for s in CATEGORIES}}

    changes = [{"item_id": i, "reviewer": r, "from": f"{g['original_correct']} / "
                f"{'yes' if g['original_grounded'] else 'no'}",
                "to": f"{g['correct']} / {'yes' if g['grounded'] else 'no'}",
                "reason": g["reason"]}
               for i, gs in sorted(per_item.items()) for r, g in gs if g["changed"]]
    edited = []
    for grader, sheet in (sent or {}).items():
        for item_id, (question, answer) in sheet.items():
            got = grades.get(grader, {}).get(item_id)
            if got is None or (got["question"], got["system_answer"]) != (question, answer):
                edited.append(f"{grader}:{item_id}")
    summary = {
        "items": len(per_item), "graded_items": n,
        "reviews": sum(len(gs) for gs in per_item.values()),
        "reviewers_per_item": sorted({len(gs) for gs in per_item.values()}),
        "blank_grades": blanks, "changes": changes, "edited_or_missing_rows": edited,
        "reviewers_differ": sorted(i for i, gs in per_item.items()
                                   if len({(g["correct"], g["grounded"]) for _, g in gs}) > 1),
        "overall": rates(sorted(graded)),
        "zeros_and_ones": {i: {"correct": f["correct"], "grounded": f["grounded"]}
                           for i, f in sorted(graded.items()) if f["correct"] < 2},
    }
    if items:
        by_guideline: dict[str, list[str]] = defaultdict(list)
        for item_id in graded:
            by_guideline[(items.get(item_id) or {}).get("guideline_id") or "?"].append(item_id)
        summary["per_guideline"] = {gid: rates(sorted(ids))
                                    for gid, ids in sorted(by_guideline.items())}
    return summary


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Score the F6 grading sheets.")
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--items", type=Path, help="guideline_eval.jsonl (per-guideline view)")
    parser.add_argument("--out", type=Path, help="write the summary as JSON")
    parser.add_argument("--mode", choices=("human", "ai-reviewed"), default="human",
                        help="ai-reviewed: AI pre-graded sheets reviewed by the team "
                             "(final grade = the AI correct / AI grounded columns)")
    parser.add_argument("--sent", type=Path,
                        help="the pack as sent (f6_grading.xlsx), to check rows weren't edited")
    args = parser.parse_args()
    items_path = args.items
    if items_path is None:
        from app.core.config import settings

        items_path = Path(settings.bb_data) / "rag_eval" / "guideline_eval.jsonl"
    items = ({r["id"]: r for r in (json.loads(x) for x in items_path.read_text(
        encoding="utf-8").splitlines() if x.strip())} if items_path.is_file() else None)
    if args.mode == "ai-reviewed":
        return _main_reviewed(args, items)
    summary = summarise(read_grades(args.files), items)
    overall = summary["overall"]
    print(f"items with two grades: {summary['items_with_two_grades']} "
          f"(missing a grade: {len(summary['items_missing_a_grade'])})")
    print(f"fully correct (both 2): {overall['fully_correct_n']}/{overall['items']} = "
          f"{overall['fully_correct_both_2']}   mean-score rate: {overall['mean_score_rate']}"
          f"   grounded (both yes): {overall['grounded_both_yes']}   target ≥ 0.70")
    for gid, r in (summary.get("per_guideline") or {}).items():
        print(f"  {gid:<26} {r['fully_correct_n']}/{r['items']}  mean {r['mean_score_rate']}")
    for pair, k in summary["kappa"].items():
        print(f"  kappa {pair:<20} n={k['items']:<3} {k['kappa_quadratic']}")
    print(f"disagreements: {len(summary['disagreements'])}")
    for d in summary["disagreements"]:
        print(f"  {d['item_id']}: " + "; ".join(
            f"{g} {x['correct']}/{'yes' if x['grounded'] else 'no'}"
            + (f" ({x['comment']})" if x["comment"] else "") for g, x in d["grades"].items()))
    if args.out:
        args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


def _main_reviewed(args: argparse.Namespace, items: dict[str, dict[str, Any]] | None) -> int:
    sent = None
    if args.sent:
        from openpyxl import load_workbook

        wb = load_workbook(args.sent, read_only=True)
        sent = {g: {str(r[0]): (r[1], r[3]) for r in wb[g].iter_rows(min_row=2, values_only=True)
                    if r and r[0]} for g in GRADERS if g in wb.sheetnames}
        wb.close()
    summary = summarise_reviewed(read_reviewed(args.files), items, sent)
    o = summary["overall"]
    print(f"items {summary['items']}  reviews {summary['reviews']}  reviewers per item "
          f"{summary['reviewers_per_item']}  blank {len(summary['blank_grades'])}  "
          f"edited/missing rows {len(summary['edited_or_missing_rows'])}")
    print(f"changes of the AI grade: {len(summary['changes'])} of {summary['reviews']}; "
          f"items where reviewers differ: {len(summary['reviewers_differ'])}")
    print(f"fully correct {o['fully_correct_n']}/{o['items']} = {o['fully_correct']}  mean "
          f"score {o['mean_score_rate']}  grounded {o['grounded_n']}/{o['items']}  "
          f"scores {o['score_counts']}  (target ≥ 0.70)")
    for gid, r in (summary.get("per_guideline") or {}).items():
        print(f"  {gid:<26} {r['fully_correct_n']}/{r['items']}  mean {r['mean_score_rate']}")
    for c in summary["changes"]:
        print(f"  change {c['item_id']} by {c['reviewer']}: {c['from']} → {c['to']} "
              f"({c['reason']})")
    if args.out:
        args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
