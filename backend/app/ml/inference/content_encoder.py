"""The pinned E5 encoder for content clusters, built from the staged Output01 encoder folder.

A thin subclass of Mayank's E5SearchEncoder (app/ai/embeddings/search_encoder.py is unchanged):
the same model, chunking and mean pooling, but its ``revision`` comes from the folder's
encoder_reference.json instead of the folder name, and the weights are checked against the
SHA-256 recorded for the pinned revision before anything loads. ContentClusterService refuses any
encoder whose revision is not app.core.content_policy.ENCODER_REVISION.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from app.ai.embeddings.search_encoder import E5SearchEncoder, EncoderUnavailable
from app.core import content_policy as policy

# model.safetensors of intfloat/multilingual-e5-small @ fd1525a9 (also in content_policy.py's note
# and the frozen Output01 embedding_runtime.WEIGHTS_SHA256).
ENCODER_WEIGHTS_SHA256 = "1a55775f53449dac10a2bcbc312469fac40b96d53198c407081a831f81c98477"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class PinnedContentEncoder(E5SearchEncoder):
    def __init__(self, encoder_dir: Path, *, verify_weights: bool = True) -> None:
        encoder_dir = Path(encoder_dir)
        try:
            reference = json.loads((encoder_dir / "encoder_reference.json").read_text())
        except (OSError, ValueError) as exc:
            raise EncoderUnavailable("encoder_reference.json is missing or unreadable.") from exc
        if reference.get("model_id") != policy.ENCODER_NAME:
            raise EncoderUnavailable("The encoder folder holds a different model.")
        if reference.get("encoder_revision") != policy.ENCODER_REVISION:
            raise EncoderUnavailable("The encoder folder holds a different revision.")
        weights = encoder_dir / "model.safetensors"
        if verify_weights and (not weights.is_file() or _sha256(weights) != ENCODER_WEIGHTS_SHA256):
            raise EncoderUnavailable("model.safetensors does not match the pinned weights.")
        super().__init__(encoder_dir)
        self.revision = reference["encoder_revision"]

    @classmethod
    def from_env(cls) -> PinnedContentEncoder:
        folder = os.environ.get("OUTPUT01_ENCODER_DIR")
        if not folder:
            raise EncoderUnavailable("Set OUTPUT01_ENCODER_DIR to the staged encoder folder.")
        return cls(Path(folder))
