"""The pinned e5 tokenizer (tokenizer.json of the staged encoder folder, SHA-256 checked).

Same files PinnedContentEncoder loads; only the tokenizer is read (no weights). The folder's
encoder_reference.json must name the pinned model and revision from app.core.content_policy.
"""

import hashlib
import json
import os
from pathlib import Path
from typing import Protocol

from app.core import content_policy as policy


class TextTokenizer(Protocol):
    def count(self, text: str) -> int: ...

    def head(self, text: str, n_tokens: int) -> str: ...


class TokenizerPinError(ValueError):
    pass


class PinnedTokenizer:
    """Token counts and head truncation without special tokens."""

    def __init__(self, encoder_dir: Path) -> None:
        from tokenizers import Tokenizer

        ref = json.loads((encoder_dir / "encoder_reference.json").read_text())
        if (
            ref.get("model_id") != policy.ENCODER_NAME
            or ref.get("encoder_revision") != policy.ENCODER_REVISION
        ):
            raise TokenizerPinError("encoder folder is not the pinned e5 revision")
        path = encoder_dir / "tokenizer.json"
        self.sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        if self.sha256 != ref["files"]["tokenizer.json"]["sha256"]:
            raise TokenizerPinError("tokenizer.json does not match encoder_reference.json")
        self._tok = Tokenizer.from_file(str(path))
        self._tok.no_truncation()
        self._tok.no_padding()

    @classmethod
    def from_env(cls) -> "PinnedTokenizer":
        folder = os.environ.get("OUTPUT01_ENCODER_DIR")
        if not folder:
            raise TokenizerPinError("Set OUTPUT01_ENCODER_DIR to the staged pinned encoder folder")
        return cls(Path(folder))

    def count(self, text: str) -> int:
        return len(self._tok.encode(text, add_special_tokens=False).ids)

    def head(self, text: str, n_tokens: int) -> str:
        """The longest prefix of `text` that is at most n_tokens tokens."""
        if n_tokens <= 0:
            return ""
        enc = self._tok.encode(text, add_special_tokens=False)
        if len(enc.ids) <= n_tokens:
            return text
        return text[: enc.offsets[n_tokens - 1][1]].rstrip()
