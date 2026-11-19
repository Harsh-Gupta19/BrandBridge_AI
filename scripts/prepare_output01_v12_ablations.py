"""Prepare a CPU-diagnostic-first ablation notebook; no automatic real fitting."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.output_01.annotation_v11.ablation_release import build_release

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--package", type=Path, required=True)
    p.add_argument("--output-root", type=Path, required=True)
    a = p.parse_args()
    print(json.dumps(build_release(a.package, a.output_root), indent=2))
