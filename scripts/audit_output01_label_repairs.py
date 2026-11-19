"""Run the isolated, local label-repair candidate audit; no source mutations."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.output_01.label_repair.audit import audit


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output-root", type=Path, required=True)
    a = p.parse_args()
    out, summary = audit(a.output_root)
    print(json.dumps({"output": str(out), "summary": summary}, ensure_ascii=False))


if __name__ == "__main__":
    main()
