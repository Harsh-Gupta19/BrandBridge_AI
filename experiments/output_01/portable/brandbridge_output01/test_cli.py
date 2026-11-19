"""Separate final-evaluation CLI: policy freeze, explicit staging, explicit scoring."""

import argparse
import json
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    freeze = sub.add_parser("freeze-test-policy")
    for n in (
        "selected-bundle",
        "training-package",
        "source-spec",
        "local-root",
        "output-root",
    ):
        freeze.add_argument("--" + n, type=Path, required=True)
    stage = sub.add_parser("stage-internal-test")
    for n in (
        "policy",
        "test-source",
        "quarantine-source",
        "local-root",
        "output-root",
    ):
        stage.add_argument("--" + n, type=Path, required=True)
    stage.add_argument("--allow-test-staging", action="store_true")
    evaluate = sub.add_parser("evaluate-test")
    for n in (
        "policy",
        "selected-bundle",
        "training-package",
        "internal-test-package",
        "encoder-root",
        "local-root",
        "output-root",
    ):
        evaluate.add_argument("--" + n, type=Path, required=True)
    evaluate.add_argument("--execute-final-evaluation", action="store_true")
    evaluate.add_argument("--resume", action="store_true")
    evaluate.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    a = parser.parse_args(argv)
    if a.command == "freeze-test-policy":
        from .test_contract import freeze_policy

        result = freeze_policy(
            a.selected_bundle,
            a.training_package,
            a.source_spec,
            a.local_root,
            a.output_root,
        )
    elif a.command == "stage-internal-test":
        from .test_contract import stage_test

        result = stage_test(
            a.policy,
            a.test_source,
            a.quarantine_source,
            a.local_root,
            a.output_root,
            allow_staging=a.allow_test_staging,
        )
    else:
        from .test_evaluation import evaluate_test

        result = evaluate_test(
            a.policy,
            a.selected_bundle,
            a.training_package,
            a.internal_test_package,
            a.encoder_root,
            a.local_root,
            a.output_root,
            execute=a.execute_final_evaluation,
            resume=a.resume,
            device=a.device,
        )
    print(
        json.dumps(
            {
                "command": a.command,
                "directory": str(result),
                "external_unseen_accessed": False,
                "test_scored": a.command == "evaluate-test",
            }
        )
    )


if __name__ == "__main__":
    main()
