"""Future-only reproduction using archived pool data; NOT executed during archiving."""
from pathlib import Path
import argparse
import json
import sys
sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "payload/reproduction/source/backend"))
from app.ml.training.category_classification.config import ExperimentConfig
from app.ml.training.category_classification.runner import run_experiment

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, choices=["logistic_regression", "linear_svm"])
    parser.add_argument("--action", required=True, choices=["selected", "search"])
    parser.add_argument("--output-root", required=True, type=Path)
    args = parser.parse_args()
    output = args.output_root.expanduser().resolve()
    if output.is_relative_to(ROOT):
        parser.error("New runs must be outside the immutable archive")
    manifest = json.loads((ROOT / "archive_manifest.json").read_text())
    candidate = manifest["models"][args.model]
    values = json.loads((ROOT / candidate["original_config_path"]).read_text())
    values["dataset_dir"] = str(ROOT / manifest["shared"]["dataset_dir"])
    values["output_root"] = str(output)
    values["model_type"] = args.model
    if args.action == "selected":
        values["fixed"] = {k:v for k,v in candidate["selected_settings"].items() if k != "feature_mode"}
        values["feature_mode"] = candidate["selected_settings"]["feature_mode"]
        values["search"] = {}
        values["candidate_list"] = None
    config = ExperimentConfig.model_validate(values)
    run_experiment(config, tune=args.action == "search", command=[sys.executable, *sys.argv])
