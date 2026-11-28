"""Windows-only harness shim for the Output02/03 subprocess runtimes (no app change).

``app.ml.inference.output02_03.AuxiliaryRuntime._read`` waits for the worker's reply with
``select.select`` on a pipe, which only accepts sockets on Windows (WinError 10038). Production
runs the worker on Linux. On Windows the harness swaps in a reader with the same contract: wait up
to 120 s for one line, TimeoutError if none, RuntimeError on EOF, else the parsed JSON. It reads
on a short-lived thread.

The runtime also starts its interpreter with a minimal environment (PATH=os.defpath and a few
thread/offline keys). On Windows a process without SYSTEMROOT cannot initialise sockets
(WinError 10106), so the worker exits during import. The harness adds SYSTEMROOT, and only that,
to that environment. Nothing else about the runtime changes.

Output01's asset check (``app.ml.inference.output01_ac_assets.checked_manifest``) compares
``str(p.relative_to(root))`` for every bundle file with the manifest's names, which use "/".
On Windows the nested files come out with a backslash (``models<backslash>epoch_005.pt``)
and the check fails with ``asset_file_set_mismatch`` (on Linux they match). The harness gives
that one module a Path whose ``relative_to`` returns the POSIX form; the checksums and every
other check are unchanged.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import types

TIMEOUT_S = 120


def _read_with_thread(self):  # same signature and behaviour as AuxiliaryRuntime._read
    box: dict[str, object] = {}

    def pump() -> None:
        try:
            box["line"] = self.process.stdout.readline()
        except Exception as exc:  # surfaced below, as the original would raise it
            box["error"] = exc

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    reader.join(TIMEOUT_S)
    if reader.is_alive():
        raise TimeoutError("Inference worker timed out")
    if "error" in box:
        raise box["error"]  # type: ignore[misc]
    line = box.get("line")
    if not line:
        raise RuntimeError("Inference worker exited")
    return json.loads(line)  # type: ignore[arg-type]


def _popen_with_systemroot(*args, **kwargs):
    env = kwargs.get("env")
    if env is not None and "SYSTEMROOT" not in env:
        kwargs["env"] = {**env, "SYSTEMROOT": os.environ["SYSTEMROOT"]}
    return subprocess.Popen(*args, **kwargs)


def _posix_relative_path_class() -> type:
    import pathlib

    class ManifestPath(pathlib.WindowsPath):
        def relative_to(self, *other, **kwargs):  # type: ignore[override]
            rel = pathlib.WindowsPath.relative_to(self, *other, **kwargs)
            return pathlib.PurePosixPath(rel.as_posix())

    return ManifestPath


def apply() -> bool:
    """Patch on Windows only. Returns True when patched."""
    if os.name != "nt":
        return False
    from app.ml.inference import output02_03

    output02_03.AuxiliaryRuntime._read = _read_with_thread
    # Only output02_03's view of subprocess changes; the real module is untouched.
    proxy = types.SimpleNamespace(**{k: getattr(subprocess, k) for k in dir(subprocess)
                                     if not k.startswith("__")})
    proxy.Popen = _popen_with_systemroot
    output02_03.subprocess = proxy

    from app.ml.inference import output01_ac_assets

    output01_ac_assets.Path = _posix_relative_path_class()
    return True
