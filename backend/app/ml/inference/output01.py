"""Optional portable Output01 runtime adapter; no DB, source selection or model staging.

The caller installs/extracts the allowlisted brandbridge_output01 package and
supplies verified explicit bundle/encoder directories. The base app can import
this adapter without ML dependencies. No route uses it automatically.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Generic, TypeVar

RowT = TypeVar("RowT")

if TYPE_CHECKING:
    from brandbridge_output01.inference_schema import Output01Row

    from ...schemas.output01_ac import CaptionPrediction


class Output01Adapter(Generic[RowT]):  # noqa: UP046 -- preserve Python3.11 portable compatibility.
    def __init__(self, runtime: Any):
        self._runtime = runtime

    @classmethod
    def load(
        cls, bundle_root: Path, encoder_root: Path, *, device: str = "cpu", batch_size: int = 64
    ) -> Output01Adapter[Output01Row]:
        try:
            from brandbridge_output01.inference_runtime import load_bundle
        except ImportError as exc:
            raise RuntimeError(
                "Install the prepared portable Output01 code package in this worker environment."
            ) from exc
        return cls(
            load_bundle(
                bundle_root, encoder_root=encoder_root, device=device, batch_size=batch_size
            )
        )

    @classmethod
    def load_ac(
        cls, bundle_root: Path, encoder_root: Path, *, device: str = "cpu", batch_size: int = 64
    ) -> Output01Adapter[CaptionPrediction]:
        from .output01_ac_runtime import load_ac_bundle

        return cls(load_ac_bundle(bundle_root, encoder_root, device=device, batch_size=batch_size))

    @classmethod
    def load_ac_from_env(cls) -> Output01Adapter[CaptionPrediction]:
        import os

        from .output01_ac_assets import Output01InitializationError

        bundle = os.environ.get("OUTPUT01_BUNDLE_DIR")
        encoder = os.environ.get("OUTPUT01_ENCODER_DIR")
        if not bundle or not encoder:
            raise Output01InitializationError(
                "assets_not_configured",
                "Set OUTPUT01_BUNDLE_DIR and OUTPUT01_ENCODER_DIR explicitly.",
            )
        return cls.load_ac(Path(bundle), Path(encoder))

    def predict_batch(self, records: list[dict[str, Any]]) -> list[RowT]:
        return self._runtime.predict_batch(records)
