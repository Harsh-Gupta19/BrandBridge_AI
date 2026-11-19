"""Thin portable inference entry point; no application or database imports."""

import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "experiments/output_01/portable")
)
from brandbridge_output01.inference_cli import main

if __name__ == "__main__":
    main()
