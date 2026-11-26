"""Log the Phase 9 evaluation results to experiment_runs (no recomputation).

    cd backend
    python -m scripts.log_phase9_runs validation          # dry run: what would be written
    python -m scripts.log_phase9_runs validation --apply  # phrase 'log validation runs'
    python -m scripts.log_phase9_runs test --apply        # phrase 'log test runs'

* validation: one row per variant of the validation evaluation (agreement with the AI rater) and
  one per training run (all train labels / without the unsure ones).
* test: one row per variant of the final test (human labels), with the plan's SHA-256 and
  decision, and one per variant of its pairs-v2-rubric section (variant name + "-rubric").

The result files are NOT in git: they stay in ``.local/evidence/matching_v3/phase9/`` (``--dir``
for another folder). Every file is checked against its SHA-256 before anything else; a changed
or missing file is refused. Any database (the LOCAL COPY or Supabase): the target is printed
first; --apply needs an interactive terminal and the phrase, typed by a person. Uses
DATABASE_URL (never printed). Registering and activating the weights: scripts/match_ranker.py.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from scripts._matching_eval import REPO_ROOT, Deps, exit_code

DEFAULT_DIR = REPO_ROOT / ".local" / "evidence" / "matching_v3" / "phase9"
FILES = {
    "validation": ("evaluation_validation_20261125T184552Z.json",
                   "ff52f74acf9c23508a59234c5c11e1aa5ba0ded3f9408cbd606640f5e93c068f"),
    "training": ("training_20261125T184510Z.json",
                 "540684dcdcb155cfcc251efe980c6bfeaea2635a27dd057ada64c535b48afd06"),
    "test": ("final_test.json",
             "a5368f5ce8a4214a9b3166d36b02767d5294c22b979ee4145521fa07ec43e66d"),
}
NEEDS = {"validation": ("validation", "training"), "test": ("test",)}
PHRASES = {"validation": "log validation runs", "test": "log test runs"}
STAMPS = {"validation": "20261125T184552Z", "training": "20261125T184510Z",
          "test": "20261125T190147Z"}


class Refused(Exception):
    pass


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=sorted(PHRASES))
    p.add_argument("--dir", type=Path, default=DEFAULT_DIR, help="folder of the result files")
    p.add_argument("--apply", action="store_true")
    return p


def load(directory: Path, name: str) -> dict[str, Any]:
    file, sha = FILES[name]
    path = directory / file
    if not path.is_file():
        raise Refused(f"{file} not found in {directory} (the result files stay in .local/)")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise Refused(f"{file} is not the reported file (SHA-256 differs)")
    return json.loads(data)


def planned_rows(command: str, files: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """The experiment_runs rows to write (pure)."""
    rows: list[dict[str, Any]] = []

    def variants(report, table, split, stamp, suffix="", extra=None, note=None):
        for name, summary in table.items():
            if "not_run" in summary:
                continue
            metrics = {k: v for k, v in summary.items() if k != "description"}
            metrics.update(extra or {})
            rows.append({
                "run_name": f"phase9-{split}-{name}{suffix}-{stamp}", "variant": f"{name}{suffix}",
                "dataset": report["dataset_version"], "split": split, "metrics": metrics,
                "model_version": "scoring-v2" if name.startswith("E5b") else None,
                "notes": f"{summary['description']}; {note or report['note']}"})

    if command == "validation":
        r = files["validation"]
        variants(r, r["variants"], "validation", STAMPS["validation"])
        t = files["training"]
        for name, run in t["runs"].items():
            rows.append({
                "run_name": f"phase9-train-{name}-{STAMPS['training']}", "variant": f"E5b-{name}",
                "dataset": t["dataset_version"], "split": "validation",
                "metrics": {"validation": run["validation"], "chosen_l2": run["chosen_l2"],
                            "training_fit": run["training_fit"], "adopt": run["adopt"]},
                "model_version": "scoring-v2",
                "notes": "learned weights; validation = agreement with the AI rater, not people"})
    else:
        r = files["test"]
        extra = {"plan_sha256": r["plan_sha256"], "decision": r["decision"]}
        variants(r, r["variants"], "test", STAMPS["test"], extra=extra)
        rubric = r["rubric_separately"]
        variants(r, rubric["variants"], "test", STAMPS["test"], suffix="-rubric",
                 extra={"plan_sha256": r["plan_sha256"]}, note=rubric["note"])
    return rows


def run(args, deps: Deps) -> dict[str, Any]:
    host, port, path = deps.target()
    target = f"{host}:{port}{path}"
    deps.out(f"target: {target}")  # before anything is read or written
    report: dict[str, Any] = {"command": args.command, "target": target, "written": 0}
    try:
        files = {name: load(args.dir, name) for name in NEEDS[args.command]}
    except Refused as error:
        report["refused"] = str(error)
        return report
    rows = planned_rows(args.command, files)
    report["would_write"] = [row["run_name"] for row in rows]
    if not args.apply:
        report["dry_run"] = True
        return report
    if not deps.isatty():
        report["refused"] = "--apply needs an interactive terminal for the typed confirmation"
        return report
    if deps.input(f"Type '{PHRASES[args.command]}' to continue: ").strip() != PHRASES[args.command]:
        report["refused"] = "confirmation did not match; nothing written"
        return report
    from app.services.matching_evaluation import MatchingEvaluationService

    with deps.session() as session:
        service = MatchingEvaluationService(session)
        ids = [service.log_run(**row) for row in rows]
        service.commit()
    report.update({"written": len(ids), "ids": [str(i) for i in ids]})
    return report


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    deps = deps or Deps()
    result = run(parser().parse_args(argv), deps)
    deps.out(json.dumps(result, indent=2, default=str))
    return result


if __name__ == "__main__":
    sys.exit(exit_code(main()))
