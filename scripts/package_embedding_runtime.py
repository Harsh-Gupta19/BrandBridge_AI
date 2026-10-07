"""Package only inference code for remote upload; no secrets or collected data."""

import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
backend = root / "backend"
output = backend / "embedding_outputs/portable/embedding_runtime.zip"
output.parent.mkdir(parents=True, exist_ok=True)
files = [
    "app/__init__.py",
    "app/ml/__init__.py",
    "app/ml/embedding_worker/__init__.py",
    "app/ml/embedding_worker/chunking.py",
]
for directory in ("embedding_models", "embedding_portable"):
    files.extend(
        str(path.relative_to(backend))
        for path in (backend / "app/ml" / directory).glob("*.py")
    )
with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
    for name in sorted(files):
        archive.write(backend / name, name)
print(output)
