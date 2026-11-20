"""Run explicitly scoped Output04 discovery or portable vector-only assignment."""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]
from experiments.output_04.brandbridge_output04.config import load_config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--run-root", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    # Offline assets only; this task has no Hub/model download switch.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["NUMBA_CACHE_DIR"] = str(args.run_root.resolve() / "numba_cache")
    os.environ["HF_HOME"] = str(args.run_root.resolve() / "hf_cache")
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    from experiments.output_04.brandbridge_output04.workflow import run

    run(load_config(args.config), args.run_root, args.resume)


if __name__ == "__main__":
    main()
