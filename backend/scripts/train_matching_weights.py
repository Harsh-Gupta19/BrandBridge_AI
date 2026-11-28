"""Learned weights (Phase 9): non-negative L2 logistic regression on TRAIN
(pairs-v4-ai-train), L2 strength tuned on VALIDATION (pairs-v4-ai-val), compared with the hand
weights (scoring-v1) on VALIDATION. Runs twice: with every train label and without the unsure
ones (sensitivity). Never touches eligibility-v4 (rule thresholds, R5) or the gate.

    cd backend
    python -m scripts.train_matching_weights            # JSON + scoring-v2.yaml (candidate)
    python -m scripts.train_matching_weights --apply    # + model_versions candidate row and
                                                        #   experiment_runs rows (typed phrase)

Validation numbers measure agreement with the AI rater, not with people. scoring-v2.yaml goes
to .local/evidence/matching_v3/phase9/ as a candidate only; it enters
app/core/matching/config/ only if adopted. Uses DATABASE_URL (never printed).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from scripts._matching_eval import (
    DEFAULT_OUT,
    DEFAULT_SPLITS_FILE,
    REPO_ROOT,
    Deps,
    confirm,
    exit_code,
    held_out_creators,
    write_json,
)

PHRASE = "add candidate weights"
HEADER = (
    "# Matching v3 · scoring-v2 CANDIDATE: learned weights (non-negative L2 logistic regression on\n"
    "# pairs-v4-ai-train, L2 tuned on pairs-v4-ai-val). Not adopted unless it beats scoring-v1 on\n"
    "# validation (agreement with the AI rater) and Harshit approves. Rules and gate unchanged.\n"
)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--grid", type=float, nargs="+", help="L2 strengths (default 1e-4 .. 1)")
    p.add_argument("--splits-file", type=Path, default=DEFAULT_SPLITS_FILE)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--apply", action="store_true",
                   help="also write the model_versions candidate and experiment_runs rows")
    return p


def scoring_yaml(config) -> bytes:
    data = config.scoring.model_dump(mode="json")
    return (HEADER + yaml.safe_dump(data, sort_keys=False, allow_unicode=True)).encode()


def _public(result: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in result.items() if k != "config"}


def run(args, deps: Deps) -> dict[str, Any]:
    from app.services import matching_evaluation as ev
    from app.services.matching_training import L2_GRID, train_and_tune

    report: dict[str, Any] = {"written": 0,
                              "note": "validation = agreement with the AI rater, not with people"}
    held = held_out_creators(args.splits_file)
    with deps.session() as session:
        service = ev.MatchingEvaluationService(session)
        base = service.config
        try:
            train_labels, _ = service.checked_labels("train", held)
            val_labels, _ = service.checked_labels("validation", held)
        except ev.EvaluationRefused as error:
            report["refused"] = str(error)
            return report
        dataset = ev.dataset_version(train_labels)
        train_cases, train_skipped = service.load_cases(train_labels)
        val_cases, val_skipped = service.load_cases(val_labels)
        grid = tuple(args.grid) if args.grid else L2_GRID
        runs = {
            "all_train_labels": train_and_tune(train_cases, val_cases, base, grid=grid,
                                               dataset=dataset),
            "without_unsure": train_and_tune(train_cases, val_cases, base, drop_unsure=True,
                                             grid=grid, dataset=dataset),
        }
        primary = runs["all_train_labels"]
        content = scoring_yaml(primary["config"])
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        args.out.mkdir(parents=True, exist_ok=True)
        yaml_path = args.out / "scoring-v2.yaml"
        yaml_path.write_bytes(content)
        sha = hashlib.sha256(content).hexdigest()
        report.update({
            "dataset_version": dataset,
            "labels": {"train": ev.label_summary(train_labels),
                       "validation": ev.label_summary(val_labels)},
            "skipped": {"train": train_skipped, "validation": val_skipped},
            "train_exclusions": ev.exclusion_report(train_cases),
            "validation_exclusions": ev.exclusion_report(val_cases),
            "runs": {name: _public(r) for name, r in runs.items()},
            "candidate": {"yaml": str(yaml_path), "sha256": sha, "from": "all_train_labels",
                          "adopt": primary["adopt"], "adopt_rule": primary["adopt_rule"]},
        })
        report["json"] = write_json(args.out / f"training_{stamp}.json", report)
        if args.apply:
            if not confirm(deps, PHRASE, report):
                return report
            relative = str(yaml_path.resolve().relative_to(REPO_ROOT))
            validation = primary["validation"]
            report["model_version_id"] = str(service.add_candidate(
                model_version=f"scoring-v2@{sha[:12]}", algorithm="nonneg_logreg_l2",
                feature_version=base.scoring.feature_version,
                trained_at=datetime.now(UTC), train_rows=primary["rows"]["brand"],
                metrics={"validation": validation, "adopt": primary["adopt"],
                         "chosen_l2": primary["chosen_l2"],
                         "deal_model_fit": primary["deal_model_fit"],
                         "sensitivity_without_unsure": {
                             "chosen_l2": runs["without_unsure"]["chosen_l2"],
                             "difference": runs["without_unsure"]["validation"][
                                 "difference_learned_minus_hand"]},
                         "dataset_version": dataset},
                artifact_path=relative, manifest_sha256=sha,
                validation_report_uri=str(Path(report["json"]).resolve().relative_to(REPO_ROOT))))
            for name, result in runs.items():
                service.log_run(
                    run_name=f"phase9-train-{name}-{stamp}", variant=f"E5b-{name}",
                    dataset=dataset, split="validation",
                    metrics={"validation": result["validation"], "chosen_l2": result["chosen_l2"],
                             "training_fit": result["training_fit"], "adopt": result["adopt"]},
                    model_version="scoring-v2",
                    notes=("learned weights; validation = agreement with the AI rater, "
                           "not with people"))
                report["written"] += 1
            report["written"] += 1
            service.commit()
    return report


def main(argv: list[str] | None = None, deps: Deps | None = None) -> dict[str, Any]:
    deps = deps or Deps()
    result = run(parser().parse_args(argv), deps)
    deps.out(json.dumps(result, indent=2, default=str))
    return result


if __name__ == "__main__":
    sys.exit(exit_code(main()))
