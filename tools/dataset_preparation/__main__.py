"""Console entry point; database and report work execute in a background worker."""

import argparse

from .gui import launch

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-root")
    args = parser.parse_args()
    launch(args.output_root)
