"""Repository launcher for Output03; no source/model side effects on import."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]
from experiments.output_03.brandbridge_output03.cli import main

if __name__ == "__main__":
    main()
