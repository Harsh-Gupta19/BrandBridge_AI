"""Predict with a trusted local archived model; never load untrusted joblib files."""
from pathlib import Path
import argparse
import json
import sys
sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "payload/reproduction/source/backend"))
from app.ml.inference.category_classification import load_artifact, predict_captions

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, choices=["logistic_regression", "linear_svm"])
    parser.add_argument("--caption", required=True, action="append")
    args = parser.parse_args()
    manifest = json.loads((ROOT / "archive_manifest.json").read_text())
    artifact = load_artifact(ROOT / manifest["models"][args.model]["pipeline_path"])
    print(json.dumps(predict_captions(artifact, args.caption), indent=2, ensure_ascii=False))
