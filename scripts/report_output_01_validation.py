"""Thin canonical portable CLI for CPU Validation reports; no Test operation."""

import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "experiments/output_01/portable")
)
from brandbridge_output01.val_cli import main

if __name__ == "__main__":
    main()
