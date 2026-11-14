"""Run the standalone database-free category inspection console on loopback only."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    from app.ml.inference.category_console.web import create_app

    uvicorn.run(create_app(), host="127.0.0.1", port=args.port)
