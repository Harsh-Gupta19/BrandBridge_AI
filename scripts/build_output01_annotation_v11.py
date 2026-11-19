"""Build an isolated v1.1 dataset after the explicit database completion check."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.output_01.annotation_v11.build import build

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--verification", type=Path, required=True)
    p.add_argument("--output-root", type=Path, required=True)
    a = p.parse_args()
    out, summary = build(a.verification, a.output_root)
    print(
        json.dumps(
            {
                "snapshot": str(out),
                "database_completion": summary["database_completion"],
                "eligibility": summary["eligibility"],
            },
            indent=2,
        )
    )
