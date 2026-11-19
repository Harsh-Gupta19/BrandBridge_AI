"""Run the versioned policy-aware CLI; never dispatch to historical training."""

import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "experiments/output_01/portable_v11")
)
from brandbridge_output01_v11.head_cli import main

if __name__ == "__main__":
    main()
