"""Matching evaluation harness (Phase 9): eligibility-v4 + PairEngine on one split's labels.

    cd backend
    python -m scripts.evaluate_matching --split validation               # all variants, JSON only
    python -m scripts.evaluate_matching --split validation \\
        --learned ../.local/evidence/matching_v3/phase9/scoring-v2.yaml  # + E5b-brand and E5b
    python -m scripts.evaluate_matching --split test --final-test \\
        --learned ../.local/evidence/matching_v3/phase9/scoring-v2.yaml --learned-sha <sha256>

Validation labels are AI ratings: validation measures agreement with the AI rater; only test
(human labels) measures agreement with people. Results on train are "training fit".

The final test follows docs/matching/final_test_plan.md and nothing else: the variants are fixed
(E5, E5b-brand, E5b; E1-E3 for context), the candidate file must have the planned SHA-256, the
rubric labels are reported separately, and it runs once: a second run is refused while a final
test result (or a started marker) is in the output folder.

Writes the JSON report to .local/evidence/matching_v3/phase9/. --apply also writes one
experiment_runs row per variant: a local database only, a person typing the phrase in an
interactive terminal. Never writes match_scores. Uses DATABASE_URL (never printed).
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

PHRASE = "log evaluation runs"
ALL_VARIANTS = ("E1", "E2", "E3", "E4", "E5", "E5b-brand", "E5b", "E5c", "E5-no_budget_fit",
                "E5-raw_cosine", "E5-gate_off", "E5-no_intent_fit")
# docs/matching/final_test_plan.md: three variants decide, three baselines give context.
FINAL_VARIANTS = ("E1", "E2", "E3", "E5", "E5b-brand", "E5b")
FINAL_CANDIDATES = ("E5b-brand", "E5b")  # in order of preference
PRIMARY = "ndcg5_mutual"
PLAN = REPO_ROOT / "docs" / "matching" / "final_test_plan.md"
FINAL_MARKERS = ("evaluation_test_", "final_test_started_")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--split", required=True, choices=("train", "validation", "test"))
    p.add_argument("--variant", action="append", choices=ALL_VARIANTS,
                   help="repeatable; default every variant (not with --final-test)")
    p.add_argument("--learned", type=Path, help="scoring-v2.yaml for E5b-brand and E5b")
    p.add_argument("--learned-sha", help="the SHA-256 the learned file must have")
    p.add_argument("--final-test", action="store_true",
                   help="the single test run of docs/matching/final_test_plan.md")
    p.add_argument("--splits-file", type=Path, default=DEFAULT_SPLITS_FILE)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--apply", action="store_true", help="also log experiment_runs rows")
    return p


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def learned_config(base, path: Path):
    from app.core.matching.config import ScoringConfig

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return base.model_copy(update={"scoring": ScoringConfig.model_validate(data)})


def content_models_active(session) -> bool:
    from app.repositories.content_intelligence_repo import (
        CONTENT_TASKS,
        ContentIntelligenceRepository,
    )

    return set(ContentIntelligenceRepository(session).active_models()) == set(CONTENT_TASKS)


def final_test_refusal(args) -> str | None:
    """Why this final test may not run (None: it may)."""
    if args.split != "test":
        return "--final-test is for --split test"
    if args.variant:
        return "the final test runs the plan's variants only (no --variant)"
    if not args.learned or not args.learned_sha:
        return "the final test needs --learned and --learned-sha (the plan's candidate)"
    if not args.learned.is_file():
        return f"learned file not found: {args.learned}"
    if sha256(args.learned) != args.learned_sha:
        return "the learned file's SHA-256 is not the planned one"
    if not PLAN.is_file():
        return "docs/matching/final_test_plan.md is missing: the plan comes before the test"
    done = [p.name for p in args.out.glob("*.json") if p.name.startswith(FINAL_MARKERS)]
    if done:
        return f"the test split runs once; found {sorted(done)}"
    return None


def _variant_table(ev, cases, base, learned, wanted, active, note) -> dict[str, Any]:
    table: dict[str, Any] = {}
    results: dict[str, Any] = {}
    for variant in ev.variants(base, learned):
        if variant.name not in wanted:
            continue
        result = ev.evaluate(cases, variant, base)
        results[variant.name] = result
        table[variant.name] = {"description": variant.description, "note": note,
                               **result.summary}
    if "E5c" in wanted:
        table["E5c"] = ({"not_run": "content models active: E5c is E5 with content signals on"}
                        if active else {"not_run": "models not active"})
    for name in ("E5b-brand", "E5b"):
        if name in wanted and learned is None:
            table[name] = {"not_run": "no --learned scoring-v2.yaml given"}
    if "E5-no_intent_fit" in table and not active:
        table["E5-no_intent_fit"]["note_intent"] = (
            "no effect: the content models are not active, so content_fit is profile_sim "
            "alone and intent_fit is never used")
    return {"table": table, "results": results}


def decision(results: dict[str, Any]) -> dict[str, Any]:
    """The plan's rule: a learned variant is adopted only if its difference vs E5 on the primary
    metric has a 95 % CI above 0; if both qualify, E5b-brand; otherwise scoring-v1 stays."""
    from app.ml.evaluation import metrics as m

    hand = results["E5"].per_campaign
    out: dict[str, Any] = {"primary": PRIMARY, "differences_vs_E5": {}}
    qualified = []
    for name in FINAL_CANDIDATES:
        diffs = {key: m.paired_difference({c: v[key] for c, v in hand.items()},
                                          {c: v[key] for c, v in results[name].per_campaign.items()}
                                          ).as_dict()
                 for key in ("ndcg5_mutual", "ndcg5_brand", "ndcg5_creator", "mismatch5")}
        out["differences_vs_E5"][name] = diffs
        low = diffs[PRIMARY]["ci95"][0]
        if low is not None and low > 0:
            qualified.append(name)
    out["qualified"] = qualified
    out["outcome"] = qualified[0] if qualified else "keep scoring-v1 (hand weights)"
    out["rule"] = ("adopt a learned variant only if its difference vs E5 on mutual NDCG@5 has a "
                   "95 % CI above 0; if both qualify prefer E5b-brand; otherwise keep scoring-v1")
    return out


def run(args, deps: Deps) -> dict[str, Any]:
    from app.services import matching_evaluation as ev

    report: dict[str, Any] = {"split": args.split, "note": ev.SPLIT_NOTE[args.split],
                              "written": 0}
    if args.split == "test" and not args.final_test:
        report["refused"] = "the test split runs only with --final-test, after 'final test'"
        return report
    if args.final_test:
        why = final_test_refusal(args)
        if why:
            report["refused"] = why
            return report
    if args.learned and args.learned_sha and sha256(args.learned) != args.learned_sha:
        report["refused"] = "the learned file's SHA-256 is not the given one"
        return report
    wanted = list(FINAL_VARIANTS) if args.final_test else (args.variant or list(ALL_VARIANTS))
    held = held_out_creators(args.splits_file)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    with deps.session() as session:
        service = ev.MatchingEvaluationService(session)
        base = service.config
        try:
            labels, rows = service.checked_labels(args.split, held, allow_test=args.final_test)
        except ev.EvaluationRefused as error:
            report["refused"] = str(error)
            return report
        if args.final_test:
            write_json(args.out / f"final_test_started_{stamp}.json",
                       {"started": stamp, "plan_sha256": sha256(PLAN),
                        "learned_sha256": args.learned_sha})
        dataset = ev.dataset_version(labels)
        cases, skipped = service.load_cases(labels)
        learned = learned_config(base, args.learned) if args.learned else None
        active = content_models_active(session)
        report.update({
            "dataset_version": dataset, "labels": ev.label_summary(labels),
            "campaigns_used": len(cases), "skipped": skipped,
            "exclusions": ev.exclusion_report(cases),
            "follower_bands_of_labelled_pairs": ev.band_baseline(cases),
            "labels_per_campaign": ev.labels_per_campaign(cases),
            "random_order_expected": ev.random_baseline(cases),
            "config": {"combined_sha256": base.combined_sha256, "versions": base.versions,
                       "pool": "shared pool of discoverable creators (Phase 7)",
                       "learned_sha256": sha256(args.learned) if args.learned else None},
        })
        main_table = _variant_table(ev, cases, base, learned, wanted, active,
                                    ev.SPLIT_NOTE[args.split])
        report["variants"] = main_table["table"]
        if args.final_test:
            report["plan_sha256"] = sha256(PLAN)
            report["decision"] = decision(main_table["results"])
            rubric = ev.labels_for(rows, "test", sources=[ev.RUBRIC_SOURCE])
            rubric_cases, rubric_skipped = service.load_cases(rubric)
            report["rubric_separately"] = {
                "note": "pairs-v2-rubric (pair-rubric-v2), never mixed into the human labels",
                "labels": ev.label_summary(rubric), "skipped": rubric_skipped,
                "exclusions": ev.exclusion_report(rubric_cases),
                "variants": _variant_table(ev, rubric_cases, base, learned, wanted, active,
                                           "rubric labels, reported separately")["table"],
            }
        report["json"] = write_json(args.out / f"evaluation_{args.split}_{stamp}.json", report)
        if args.apply:
            if not confirm(deps, PHRASE, report):
                return report
            for name, summary in report["variants"].items():
                if "not_run" in summary:
                    continue
                service.log_run(
                    run_name=f"phase9-{args.split}-{name}-{stamp}", variant=name,
                    dataset=dataset, split=args.split,
                    metrics={k: v for k, v in summary.items() if k != "description"},
                    model_version="scoring-v2" if name.startswith("E5b") else None,
                    notes=f"{summary['description']}; {ev.SPLIT_NOTE[args.split]}")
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
