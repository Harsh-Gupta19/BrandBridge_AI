"""Thin entry point for implemented Output 01 stages only."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.output_01.step1.cli import main

if __name__ == "__main__":
    main()
