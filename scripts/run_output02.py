"""Repository entry point for the isolated Output02 offline workflow."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments.output_02.brandbridge_output02.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
