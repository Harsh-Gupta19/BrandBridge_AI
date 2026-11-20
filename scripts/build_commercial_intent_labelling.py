"""Build the private commercial-intent labelling sheet; metadata selection precedes captions."""

import argparse
import json
import os
import sys
from contextlib import ExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]
from tools.commercial_intent_labelling.builder import build
from tools.commercial_intent_labelling.source import phase3, training


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workbook", type=Path, required=True)
    p.add_argument("--holder", type=Path, required=True)
    p.add_argument(
        "--supplement-phase3",
        action="store_true",
        help="Explicitly authorised read-only Phase3 supplement; URL from OUTPUT01_DEV_DATABASE_URL",
    )
    args = p.parse_args()
    snapshot = ROOT / ".local/output_01/step2/snapshot_20261118T131611050618Z"
    with ExitStack() as stack:
        sources = [stack.enter_context(training(args.holder))]
        if args.supplement_phase3:
            url = os.environ.get("OUTPUT01_DEV_DATABASE_URL")
            if not url:
                raise ValueError(
                    "Explicit OUTPUT01_DEV_DATABASE_URL required; no app DB fallback"
                )
            sources.append(stack.enter_context(phase3(url)))
        result = build(
            args.workbook,
            snapshot / "membership.csv",
            snapshot / "creator_component_assignments.csv",
            ROOT / ".local/output_01/phase3/exclusion_policy.json",
            sources,
        )
    print(
        json.dumps(
            {
                k: result[k]
                for k in (
                    "status",
                    "row_count",
                    "group_sizes_before_exclusions",
                    "group_sizes_after_exclusions",
                    "pool_exclusions_primary",
                    "population_exclusions_primary",
                    "random_eligible_population_size",
                    "output_csv_sha256",
                )
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
