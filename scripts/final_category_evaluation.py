"""Separate safe preparation, explicit frozen PREDICT, REPORT and DECISION actions."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.ml.evaluation.protected_category.common import directory, json_verified


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "status",
            "inventory",
            "audit",
            "sample",
            "annotation-page",
            "adjudication",
            "validate-annotations",
            "draft",
            "bind-protocol",
            "protocol-check",
            "freeze",
            "validate",
            "predict",
            "report",
            "decision",
        ],
    )
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument(
        "--explicit-predict",
        action="store_true",
        help="Only after valid frozen protocol/data review",
    )
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    try:
        if args.action == "status":
            from app.ml.evaluation.protected_category.audit import references

            register, used, _groups = references(Path(config["register"]))
            from collections import Counter

            result = {
                "dataset_fingerprints_verified": register["dataset"],
                "caption_partitions": dict(Counter(r["split"] for r in used)),
                "reserved_caption_assignment": "Separate test_only creator role in source metadata, not a prepared caption Test split; do not consume before role decision",
                "campaign_or_pair_labels_used": False,
                "formal_inference_executed": False,
            }
            target = directory(Path(config["output_root"]), "status")
            json_verified(target / "status.json", result)
            result["output"] = str(target)
        elif args.action == "inventory":
            from app.ml.evaluation.protected_category.source import export
            from app.repositories.category_dataset_repo import read_frozen_pool

            target = directory(Path(config["output_root"]), "source")
            result = export(config["source"], target, pool_reader=read_frozen_pool)
            result["output"] = str(target)
        elif args.action == "audit":
            from app.ml.evaluation.protected_category.audit import audit

            target = directory(Path(config["output_root"]), "overlap")
            result = audit(config, target)
            result["output"] = str(target)
        elif args.action == "sample":
            from app.ml.evaluation.protected_category.preparation import sample

            target = directory(Path(config["output_root"]), "sampling")
            result = sample(config, target)
            result["output"] = str(target)
        elif args.action == "annotation-page":
            from app.ml.evaluation.protected_category.annotation_page import build_page

            target = directory(Path(config["output_root"]), "single_reviewer_page")
            result = build_page(Path(config["sampling_package"]), target)
        elif args.action == "adjudication":
            from app.ml.evaluation.protected_category.preparation import (
                adjudication_review,
            )

            target = directory(Path(config["output_root"]), "adjudication_review")
            result = adjudication_review(config, target)
        elif args.action == "validate-annotations":
            from app.ml.evaluation.protected_category.preparation import (
                validate_annotations,
            )
            from app.ml.inference.category_review.core import definitions

            policy = json.loads(Path(config["protocol"]).read_text()).get(
                "annotation_policy_version"
            )
            if not policy:
                raise ValueError("Choose annotation_policy_version before annotation")
            protocol = json.loads(Path(config["protocol"]).read_text())
            if (
                protocol.get("annotation_review_mode", "independent_two_reviewers")
                == "single_reviewer"
            ):
                from app.ml.evaluation.protected_category.preparation import (
                    validate_single_annotations,
                )

                labels = validate_single_annotations(
                    Path(config["sampling_package"]),
                    Path(config["single_reviewer_csv"]),
                    policy,
                    definitions(config.get("scenario_paths")),
                )
            else:
                labels = validate_annotations(
                    Path(config["sampling_package"]),
                    [Path(p) for p in config["reviewers"]],
                    Path(config["adjudication"]),
                    policy,
                    definitions(config.get("scenario_paths")),
                )
            result = {
                "valid": True,
                "reviewed": len(labels),
                "primary_included": sum(r["primary_included"] for r in labels),
                "inference_executed": False,
            }
        elif args.action == "draft":
            from app.ml.evaluation.protected_category.protocol import draft

            target = directory(Path(config["output_root"]), "protocol_proposal")
            result = draft(config, target)
        elif args.action == "bind-protocol":
            from app.ml.evaluation.protected_category.protocol import bind_protocol

            target = directory(Path(config["output_root"]), "bound_protocol_draft")
            result = bind_protocol(config, target)
        elif args.action == "protocol-check":
            from app.ml.evaluation.protected_category.protocol import readiness

            result = readiness(json.loads(Path(config["protocol"]).read_text()))
        elif args.action == "freeze":
            from app.ml.evaluation.protected_category.protocol import freeze

            target = directory(Path(config["output_root"]), "frozen_evaluation")
            result = freeze(config, target)
        elif args.action == "validate":
            from app.ml.evaluation.protected_category.execution import validate

            result = validate(config)
        elif args.action == "predict":
            from app.ml.evaluation.protected_category.execution import predict

            result = predict(config, explicit_predict=args.explicit_predict)
        elif args.action == "report":
            from app.ml.evaluation.protected_category.reporting import report

            target = directory(Path(config["output_root"]), "formal_report")
            result = report(
                Path(config["evaluation_package"]),
                config["evaluation_manifest_sha256"],
                Path(config["prediction_run"]),
                target,
            )
        else:
            from app.ml.evaluation.protected_category.selection import decision

            target = directory(Path(config["output_root"]), "decision")
            result = decision(
                Path(config["report_dir"]),
                target,
                owner=config.get("decision_owner"),
                accept_candidate=config.get("accept_candidate"),
                restrictions=config.get("restrictions"),
                fallback=config.get("fallback_candidate"),
            )
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0
    except (ValueError, KeyError, OSError) as error:
        print("Protected evaluation: " + str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
