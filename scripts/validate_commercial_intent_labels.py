"""Validate private commercial-intent labeller exports without printing captions."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.commercial_intent_labelling.validation import validate_labels


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path)
    parser.add_argument(
        "--sheet",
        type=Path,
        default=ROOT / ".local/output_02/labelling/commercial_intent_labelling.csv",
    )
    args = parser.parse_args()
    result = validate_labels(args.sheet, args.labels)
    print(json.dumps(result, indent=2))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
